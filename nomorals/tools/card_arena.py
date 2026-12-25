"""Card arena organ (Wave-1 shoob parity, Devon-native).

``card_arena`` — Devon's own anime character card game: search the
character catalog, inspect a card, open packs, keep a collection,
trade instances with other players and read a profile, in plain
words ("find the card for Luffy", "open a pack for Anu", "show my
card collection", "trade my card with Stephanie").

This is capability parity, not account wrapping: no shoob.gg (or any
third-party game) account is read, mirrored or impersonated. The
catalog rung is AniList's public character index — the same source
the anime organ already uses — and every catalog row names that
rung, its canonical URL and when it was retrieved. Collections,
coins and trades are Devon's own state, kept in a local JSON store
(``NM_CARD_ARENA_STORE``, default ``~/.nomorals/card_arena.json``)
written atomically under a lock, so a pack opening or a trade is
all-or-nothing. A catalog rung that is down is named as down; no
card is ever invented to fill a pack.
"""

from __future__ import annotations

import contextlib
import html
import json
import os
import random
import re
import secrets
import threading
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

__all__ = ["register", "card_arena", "card_arena_query",
           "format_card_arena_query", "search_cards", "card_detail",
           "open_pack", "collection", "trade", "profile"]

_ANILIST = "https://graphql.anilist.co"
_UA = "nomorals-devon-card-arena/1.0"
_TIMEOUT = 15
_LOCK = threading.RLock()

#: Devon-native economy. Coins are play currency inside Devon only;
#: they are not convertible to or from any outside game's currency.
STARTING_COINS = 500
PACK_COST = 100
PACK_SIZE = 3
#: Tier by AniList favourites (Devon-native scale, 4 is rarest):
#: (minimum favourites, tier, rarity name, coin value).
_TIERS = (
    (20000, 4, "legendary", 1000),
    (5000, 3, "epic", 400),
    (1000, 2, "rare", 150),
    (0, 1, "common", 40),
)
#: Pack draw weights by tier — a pack is mostly commons with a real
#: tail, never a guaranteed legendary dressed as luck.
_TIER_WEIGHTS = {1: 70, 2: 22, 3: 7, 4: 1}

_CHARACTER_FIELDS = (
    "id name { full native } image { large } favourites "
    "description(asHtml: false) "
    "media(perPage: 1, sort: POPULARITY_DESC) "
    "{ nodes { title { romaji english } siteUrl } }"
)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _err(kind: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": message}


def _coerce_int(value: Any, name: str) -> int | dict[str, Any]:
    if isinstance(value, bool):
        return _err("bad_input", f"{name} must be an integer, got {value!r}")
    try:
        return int(value)
    except (TypeError, ValueError):
        return _err("bad_input", f"{name} must be an integer, got {value!r}")


def _player_name(player: Any) -> str | dict[str, Any]:
    """Display name: whitespace collapsed, case preserved for display.
    Identity is the casefolded key (see _player_key), so 'anu',
    'Anu' and ' ANU ' are one player, never three squattable ones."""
    name = " ".join(str(player or "").split())
    if not name:
        return _err("bad_input", "player is required — whose arena is this?")
    if len(name) > 64 or any(ord(c) < 32 for c in name):
        return _err("bad_input", "player name must be 1-64 printable characters")
    return name


def _player_key(display: str) -> str:
    return display.casefold()


def _tier(favourites: int) -> tuple[int, str, int]:
    for floor, tier, rarity, value in _TIERS:
        if favourites >= floor:
            return tier, rarity, value
    return 1, "common", 40  # pragma: no cover - floor 0 always matches


def _https_url(url: Any) -> str | None:
    """Only plain https URLs with a host and no credentials ride a
    card; anything else is dropped, never passed through verbatim."""
    text = str(url or "").strip()
    if not text or any(ord(c) <= 32 for c in text):
        return None
    parsed = urllib.parse.urlparse(text)
    if parsed.scheme != "https" or not parsed.hostname:
        return None
    if parsed.username or parsed.password:
        return None
    return text


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _clean_description(raw: Any) -> tuple[str | None, bool]:
    """AniList descriptions arrive as HTML even with asHtml:false on
    some rows; strip tags/entities and label truncation honestly."""
    text = html.unescape(re.sub(r"<[^>]+>", " ", str(raw or "")))
    text = " ".join(text.split())
    if not text:
        return None, False
    if len(text) > 600:
        return text[:600].rstrip() + " … [truncated]", True
    return text, False


def _card_row(character: dict[str, Any]) -> dict[str, Any] | None:
    cid = character.get("id")
    name_obj = _as_dict(character.get("name"))
    name = name_obj.get("full")
    if not isinstance(cid, int) or isinstance(cid, bool) or cid <= 0 \
            or not name:
        return None
    favourites = character.get("favourites")
    favourites = favourites if isinstance(favourites, int) \
        and not isinstance(favourites, bool) and favourites >= 0 else 0
    tier, rarity, value = _tier(favourites)
    # A malformed media node drops that row's series, never the
    # whole search: filter to dict nodes, tolerate any shape.
    nodes = _as_dict(character.get("media")).get("nodes")
    media = next((n for n in nodes if isinstance(n, dict)), {}) \
        if isinstance(nodes, list) else {}
    title = _as_dict(media.get("title"))
    description, truncated = _clean_description(
        character.get("description"))
    return {
        "card_id": f"anilist:{cid}",
        "character_id": cid,
        "name": str(name),
        "native_name": name_obj.get("native"),
        "series": title.get("english") or title.get("romaji"),
        "image_url": _https_url(_as_dict(character.get("image")).get("large")),
        "favourites": favourites,
        "tier": tier,
        "rarity": rarity,
        "value_coins": value,
        "description": description,
        "description_truncated": truncated,
        "source": "AniList",
        "source_url": f"https://anilist.co/character/{cid}",
        "retrieved_at": _now(),
    }


def _graphql(query: str, variables: dict[str, Any],
             fetcher: Any = None) -> Any:
    """One AniList GraphQL POST. ``fetcher(query, variables)`` is
    injectable so tests run on fixtures with no network."""
    if fetcher is not None:
        return fetcher(query, variables)
    body = json.dumps({"query": query, "variables": variables}).encode()
    request = urllib.request.Request(
        _ANILIST, data=body,
        headers={"Content-Type": "application/json", "User-Agent": _UA})
    with urllib.request.urlopen(request, timeout=_TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _characters(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    if payload.get("errors"):
        raise ValueError(f"AniList refused: {payload['errors']}"[:300])
    page = ((payload.get("data") or {}).get("Page") or {})
    rows = page.get("characters") or []
    if not rows and (payload.get("data") or {}).get("Character"):
        rows = [payload["data"]["Character"]]
    return [row for row in (_card_row(c) for c in rows
                            if isinstance(c, dict)) if row]


def search_cards(query: str = "", limit: int = 8,
                 fetcher: Any = None) -> dict[str, Any]:
    text = str(query or "").strip()
    if not text:
        return _err("bad_input", "query is required — which character?")
    limit = _coerce_int(limit, "limit")
    if isinstance(limit, dict):
        return limit
    limit = max(1, min(limit, 25))
    gql = (f"query ($search: String, $perPage: Int) "
           f"{{ Page(perPage: $perPage) {{ characters(search: $search, "
           f"sort: FAVOURITES_DESC) {{ {_CHARACTER_FIELDS} }} }} }}")
    try:
        cards = _characters(_graphql(
            gql, {"search": text, "perPage": limit}, fetcher))
    except Exception as exc:  # noqa: BLE001 - rung failure is named
        return _err("rung_failed", f"AniList catalog rung failed: {exc}"[:400])
    if not cards:
        return _err("not_found", f"no AniList character matches {text!r}")
    return {"ok": True, "action": "search", "query": text,
            "cards": cards[:limit],
            "text": "\n".join(
                f"{c['name']} ({c['series'] or 'series unknown'}) — "
                f"tier {c['tier']} {c['rarity']}, {c['value_coins']} coins "
                f"[{c['card_id']}]" for c in cards[:limit])}


def card_detail(ref: str = "", fetcher: Any = None) -> dict[str, Any]:
    text = str(ref or "").strip()
    ident = text.removeprefix("anilist:")
    if not ident.isdigit():
        return _err("bad_input",
                    "ref must be a card id from search, e.g. anilist:40")
    gql = (f"query ($id: Int) {{ Character(id: $id) "
           f"{{ {_CHARACTER_FIELDS} }} }}")
    try:
        cards = _characters(_graphql(gql, {"id": int(ident)}, fetcher))
    except Exception as exc:  # noqa: BLE001 - rung failure is named
        return _err("rung_failed", f"AniList catalog rung failed: {exc}"[:400])
    if not cards:
        return _err("not_found", f"no AniList character with id {ident}")
    card = cards[0]
    if card["character_id"] != int(ident):
        return _err("rung_failed",
                    f"AniList returned character {card['character_id']} "
                    f"for requested id {ident} — refusing the mismatch")
    return {"ok": True, "action": "card", "card": card,
            "text": (f"{card['name']} ({card['series'] or 'series unknown'})"
                     f" — tier {card['tier']} {card['rarity']}, "
                     f"{card['value_coins']} coins, "
                     f"{card['favourites']} AniList favourites")}


def _store_path(store_path: str = "") -> Path:
    if store_path:
        return Path(store_path)
    env = os.environ.get("NM_CARD_ARENA_STORE", "").strip()
    if env:
        return Path(env)
    return Path.home() / ".nomorals" / "card_arena.json"


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_store(data: Any, path: Path) -> dict[str, Any]:
    """Deep-validate the store: a player record missing 'cards' or a
    trade missing its parties is malformed here, named, instead of
    a KeyError deep inside collection/profile/trade. Player keys
    are rekeyed to their casefold identity; two records colliding
    under one identity are refused, never silently merged."""
    def bad(what: str) -> ValueError:
        return ValueError(f"card arena store at {path} is malformed: {what}")

    if not isinstance(data, dict) \
            or not isinstance(data.get("players"), dict) \
            or not isinstance(data.get("trades"), dict):
        raise bad("top level must hold players/trades objects")
    players: dict[str, Any] = {}
    for key, record in data["players"].items():
        if not isinstance(key, str) or not isinstance(record, dict):
            raise bad(f"player {key!r} record is not an object")
        for field in ("coins", "packs_opened", "trades_completed"):
            if not _is_int(record.get(field)) or record[field] < 0:
                raise bad(f"player {key!r} {field} is not a count")
        if not isinstance(record.get("cards"), list):
            raise bad(f"player {key!r} cards is not a list")
        for card in record["cards"]:
            if not isinstance(card, dict) \
                    or not isinstance(card.get("instance_id"), str) \
                    or not isinstance(card.get("name"), str) \
                    or not _is_int(card.get("value_coins")) \
                    or not _is_int(card.get("tier")):
                raise bad(f"player {key!r} holds a malformed card")
        display = record.get("name")
        record["name"] = display if isinstance(display, str) \
            and display.strip() else key
        ident = _player_key(" ".join(str(key).split()))
        if ident in players:
            raise bad(f"players collide under identity {ident!r}")
        players[ident] = record
    for tid, offer in data["trades"].items():
        if not isinstance(offer, dict) \
                or offer.get("status") not in {
                    "open", "completed", "cancelled", "void"} \
                or not all(isinstance(offer.get(f), str) for f in (
                    "from", "to", "give_instance", "want_instance")):
            raise bad(f"trade {tid!r} is malformed")
    return {"players": players, "trades": data["trades"]}


def _load_store(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"players": {}, "trades": {}}
    return _validate_store(
        json.loads(path.read_text(encoding="utf-8")), path)


@contextlib.contextmanager
def _store_lock(path: Path):
    """Thread lock + cross-process file lock: two Devon processes
    sharing one store serialize load-modify-save instead of losing
    each other's packs/trades to a last-writer-wins replace."""
    with _LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = path.with_suffix(path.suffix + ".lock")
        handle = lock_path.open("a+")
        try:
            try:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            except ImportError:  # non-POSIX: thread lock only, named
                pass
            yield
        finally:
            handle.close()


def _save_store(path: Path, store: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Unique tmp per writer: a shared .tmp lets two processes
    # interleave writes into one torn file before the replace.
    tmp = path.with_name(
        f"{path.name}.{os.getpid()}.{uuid.uuid4().hex[:12]}.tmp")
    try:
        tmp.write_text(json.dumps(store, indent=1, sort_keys=True),
                       encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _player_record(store: dict[str, Any], name: str) -> dict[str, Any]:
    record = store["players"].get(_player_key(name))
    if record is None:
        record = {"name": name, "coins": STARTING_COINS, "cards": [],
                  "packs_opened": 0, "trades_completed": 0,
                  "joined_at": _now()}
        store["players"][_player_key(name)] = record
    return record


def _lookup_player(store: dict[str, Any],
                   name: str) -> dict[str, Any] | None:
    return store["players"].get(_player_key(name))


def _pool(fetcher: Any) -> list[dict[str, Any]]:
    """The pack pool: AniList's most-favourited characters. A pack
    draws from real catalog rows or not at all."""
    gql = (f"query ($perPage: Int) {{ Page(perPage: $perPage) "
           f"{{ characters(sort: FAVOURITES_DESC) "
           f"{{ {_CHARACTER_FIELDS} }} }} }}")
    return _characters(_graphql(gql, {"perPage": 50}, fetcher))


def open_pack(player: str = "", fetcher: Any = None,
              store_path: str = "",
              _seed_for_tests: int | None = None) -> dict[str, Any]:
    """The draw seed is server-side only (secrets): a caller-chosen
    deterministic seed plus the known pool/weights is an offline
    pack-farming exploit. ``_seed_for_tests`` is an in-process test
    hook, deliberately absent from the tool schema and endpoint."""
    name = _player_name(player)
    if isinstance(name, dict):
        return name
    try:
        pool = _pool(fetcher)
    except Exception as exc:  # noqa: BLE001 - rung failure is named
        return _err("rung_failed",
                    f"AniList catalog rung failed, pack not opened "
                    f"and no coins taken: {exc}"[:400])
    if len(pool) < PACK_SIZE:
        return _err("rung_failed",
                    f"AniList pool returned {len(pool)} cards, "
                    f"a pack needs {PACK_SIZE} — no coins taken")
    path = _store_path(store_path)
    with _store_lock(path):
        try:
            store = _load_store(path)
        except Exception as exc:  # noqa: BLE001 - store failure is named
            return _err("rung_failed", f"card arena store unreadable: {exc}")
        record = _player_record(store, name)
        name = record["name"]
        if record["coins"] < PACK_COST:
            return _err("refused",
                        f"{name} has {record['coins']} coins, "
                        f"a pack costs {PACK_COST}")
        rng = random.Random(
            f"{_seed_for_tests}:{_player_key(name)}:"
            f"{record['packs_opened']}"
            if _seed_for_tests is not None
            else secrets.token_bytes(32))
        drawn: list[dict[str, Any]] = []
        remaining = list(pool)
        for _ in range(PACK_SIZE):
            weights = [_TIER_WEIGHTS[c["tier"]] for c in remaining]
            pick = rng.choices(remaining, weights=weights, k=1)[0]
            remaining.remove(pick)
            drawn.append(pick)
        record["coins"] -= PACK_COST
        record["packs_opened"] += 1
        instances = []
        for card in drawn:
            instance = {**card, "instance_id": uuid.uuid4().hex[:16],
                        "owner": name, "obtained_at": _now(),
                        "obtained_via": "pack"}
            record["cards"].append(instance)
            instances.append(instance)
        _save_store(path, store)
    return {"ok": True, "action": "pack", "player": name,
            "cost_coins": PACK_COST, "coins_left": record["coins"],
            "cards": instances,
            "text": (f"{name} opened a pack (-{PACK_COST} coins, "
                     f"{record['coins']} left):\n" + "\n".join(
                         f"  {c['name']} — tier {c['tier']} {c['rarity']} "
                         f"[{c['instance_id']}]" for c in instances))}


def collection(player: str = "", limit: int = 25,
               store_path: str = "") -> dict[str, Any]:
    name = _player_name(player)
    if isinstance(name, dict):
        return name
    limit = _coerce_int(limit, "limit")
    if isinstance(limit, dict):
        return limit
    limit = max(1, min(limit, 100))
    with _store_lock(_store_path(store_path)):
        try:
            store = _load_store(_store_path(store_path))
        except Exception as exc:  # noqa: BLE001 - store failure is named
            return _err("rung_failed", f"card arena store unreadable: {exc}")
        record = _lookup_player(store, name)
    if record is None:
        return {"ok": True, "action": "collection", "player": name,
                "cards": [], "total": 0, "value_coins": 0,
                "text": f"{name} has no arena cards yet — open a pack"}
    name = record["name"]
    cards = sorted(record["cards"],
                   key=lambda c: (-c["value_coins"], c["name"]))
    return {"ok": True, "action": "collection", "player": name,
            "cards": cards[:limit], "total": len(cards),
            "value_coins": sum(c["value_coins"] for c in cards),
            "text": (f"{name}'s collection: {len(cards)} cards, "
                     f"{sum(c['value_coins'] for c in cards)} coins of "
                     f"card value\n" + "\n".join(
                         f"  {c['name']} — tier {c['tier']} {c['rarity']} "
                         f"[{c['instance_id']}]" for c in cards[:limit]))}


def profile(player: str = "", store_path: str = "") -> dict[str, Any]:
    name = _player_name(player)
    if isinstance(name, dict):
        return name
    with _store_lock(_store_path(store_path)):
        try:
            store = _load_store(_store_path(store_path))
        except Exception as exc:  # noqa: BLE001 - store failure is named
            return _err("rung_failed", f"card arena store unreadable: {exc}")
        record = _lookup_player(store, name)
        open_trades = [t for t in store["trades"].values()
                       if t["status"] == "open"
                       and _player_key(name) in (
                           _player_key(t["from"]), _player_key(t["to"]))]
    if record is None:
        return {"ok": True, "action": "profile", "player": name,
                "joined": False,
                "text": (f"{name} has not entered the card arena yet — "
                         f"first pack comes with {STARTING_COINS} "
                         f"starting coins")}
    name = record["name"]
    cards = record["cards"]
    rarest = max(cards, key=lambda c: (c["tier"], c["value_coins"]),
                 default=None)
    return {"ok": True, "action": "profile", "player": name,
            "joined": True, "coins": record["coins"],
            "cards": len(cards),
            "collection_value_coins":
                sum(c["value_coins"] for c in cards),
            "packs_opened": record["packs_opened"],
            "trades_completed": record["trades_completed"],
            "open_trades": len(open_trades),
            "rarest": rarest, "joined_at": record["joined_at"],
            "text": (f"{name}: {record['coins']} coins, {len(cards)} "
                     f"cards ({sum(c['value_coins'] for c in cards)} "
                     f"coins of value), {record['packs_opened']} packs, "
                     f"{record['trades_completed']} trades")}


def _find_instance(record: dict[str, Any],
                   instance_id: str) -> dict[str, Any] | None:
    for card in record["cards"]:
        if card["instance_id"] == instance_id:
            return card
    return None


def trade(player: str = "", sub: str = "list", partner: str = "",
          give: str = "", want: str = "", trade_id: str = "",
          store_path: str = "") -> dict[str, Any]:
    """Offer / accept / cancel / list instance trades. Both sides'
    ownership is re-verified at accept time under the store lock,
    so a card traded away or an offer accepted twice cannot move
    twice."""
    name = _player_name(player)
    if isinstance(name, dict):
        return name
    sub = str(sub or "list").strip().lower()
    if sub not in {"offer", "accept", "cancel", "list"}:
        return _err("bad_input",
                    "trade sub must be offer|accept|cancel|list")
    path = _store_path(store_path)
    with _store_lock(path):
        try:
            store = _load_store(path)
        except Exception as exc:  # noqa: BLE001 - store failure is named
            return _err("rung_failed", f"card arena store unreadable: {exc}")
        if sub == "list":
            rows = [t for t in store["trades"].values()
                    if t["status"] == "open"
                    and _player_key(name) in (
                        _player_key(t["from"]), _player_key(t["to"]))]
            return {"ok": True, "action": "trade", "sub": "list",
                    "player": name, "trades": rows,
                    "text": (f"{name} has {len(rows)} open trade(s)" if rows
                             else f"{name} has no open trades")}
        if sub == "offer":
            other = _player_name(partner)
            if isinstance(other, dict):
                return _err("bad_input", "partner is required for an offer")
            if _player_key(other) == _player_key(name):
                return _err("bad_input", "cannot trade with yourself")
            mine = _player_record(store, name)
            name = mine["name"]
            theirs = _lookup_player(store, other)
            if theirs is None:
                return _err("not_found",
                            f"{other} has not entered the card arena")
            give_card = _find_instance(mine, str(give or "").strip())
            want_card = _find_instance(theirs, str(want or "").strip())
            if give_card is None:
                return _err("refused",
                            f"{name} does not own instance {give!r}")
            if want_card is None:
                return _err("refused",
                            f"{other} does not own instance {want!r}")
            other = theirs["name"]
            for existing in store["trades"].values():
                if existing["status"] == "open" \
                        and _player_key(existing["from"]) == _player_key(name) \
                        and _player_key(existing["to"]) == _player_key(other) \
                        and existing["give_instance"] == give_card["instance_id"] \
                        and existing["want_instance"] == want_card["instance_id"]:
                    return _err(
                        "refused",
                        f"identical open offer already exists "
                        f"[trade {existing.get('trade_id', '?')}] — "
                        f"duplicate offers are not stacked")
            tid = uuid.uuid4().hex[:16]
            offer = {"trade_id": tid, "from": name, "to": other,
                     "give_instance": give_card["instance_id"],
                     "give_name": give_card["name"],
                     "want_instance": want_card["instance_id"],
                     "want_name": want_card["name"],
                     "status": "open", "created_at": _now()}
            store["trades"][tid] = offer
            _save_store(path, store)
            return {"ok": True, "action": "trade", "sub": "offer",
                    "trade": offer,
                    "text": (f"{name} offers {give_card['name']} to "
                             f"{other} for {want_card['name']} "
                             f"[trade {tid}]")}
        offer = store["trades"].get(str(trade_id or "").strip())
        if offer is None:
            return _err("not_found", f"no trade {trade_id!r}")
        if offer["status"] != "open":
            return _err("refused",
                        f"trade {trade_id} is {offer['status']}, not open")
        if sub == "cancel":
            if _player_key(name) not in (
                    _player_key(offer["from"]), _player_key(offer["to"])):
                return _err("refused",
                            "only a party to the trade can cancel it")
            offer["status"] = "cancelled"
            _save_store(path, store)
            return {"ok": True, "action": "trade", "sub": "cancel",
                    "trade": offer, "text": f"trade {trade_id} cancelled"}
        # accept: only the partner the offer was made to
        if _player_key(name) != _player_key(offer["to"]):
            return _err("refused",
                        f"trade {trade_id} was offered to {offer['to']}, "
                        f"only they can accept it")
        sender = _lookup_player(store, offer["from"])
        receiver = _lookup_player(store, offer["to"])
        if sender is None or receiver is None:
            offer["status"] = "void"
            _save_store(path, store)
            return _err("refused",
                        "a party to this trade no longer exists — "
                        "trade voided, nothing moved")
        give_card = _find_instance(sender, offer["give_instance"])
        want_card = _find_instance(receiver, offer["want_instance"])
        if give_card is None or want_card is None:
            offer["status"] = "void"
            _save_store(path, store)
            return _err("refused",
                        "a card in this trade changed hands already — "
                        "trade voided, nothing moved")
        sender["cards"].remove(give_card)
        receiver["cards"].remove(want_card)
        give_card = {**give_card, "owner": offer["to"],
                     "obtained_via": "trade", "obtained_at": _now()}
        want_card = {**want_card, "owner": offer["from"],
                     "obtained_via": "trade", "obtained_at": _now()}
        receiver["cards"].append(give_card)
        sender["cards"].append(want_card)
        sender["trades_completed"] += 1
        receiver["trades_completed"] += 1
        offer["status"] = "completed"
        offer["completed_at"] = _now()
        _save_store(path, store)
        return {"ok": True, "action": "trade", "sub": "accept",
                "trade": offer,
                "text": (f"trade complete: {offer['to']} got "
                         f"{give_card['name']}, {offer['from']} got "
                         f"{want_card['name']}")}


def card_arena(action: str = "search", query: str = "", ref: str = "",
               player: str = "", partner: str = "", sub: str = "list",
               give: str = "", want: str = "", trade_id: str = "",
               limit: int = 8,
               fetcher: Any = None, store_path: str = "") -> dict[str, Any]:
    act = str(action or "search").strip().lower()
    if act == "search":
        return search_cards(query=query, limit=limit, fetcher=fetcher)
    if act == "card":
        return card_detail(ref=ref, fetcher=fetcher)
    if act == "pack":
        return open_pack(player=player, fetcher=fetcher,
                         store_path=store_path)
    if act == "collection":
        return collection(player=player, limit=limit,
                          store_path=store_path)
    if act == "profile":
        return profile(player=player, store_path=store_path)
    if act == "trade":
        return trade(player=player, sub=sub, partner=partner, give=give,
                     want=want, trade_id=trade_id, store_path=store_path)
    return _err("bad_input",
                "action must be search|card|pack|collection|trade|profile")

# --- Wave-113 query composition ------------------------------------
# Last uncomposed endpoint, composed like waves 83-112: paged
# search/collection/trades/tiers, no-network status/home/tiers,
# validation before any network or store touch, rung error kinds
# preserved (bad_input/not_found/refused) vs upstream, AniList
# provenance on every card, plain-words rendering for TG/WA parity.
# Pack/trade stay exactly the organ's atomic store operations; the
# query layer adds no second economy and no caller seed.

CARD_ARENA_QUERY_ACTIONS = (
    "search", "card", "pack", "collection", "trades", "trade",
    "profile", "tiers", "status", "home")
_SOURCE = ("AniList public character index (catalog); collections, "
           "coins and trades are Devon's own local store")


def _qerr(message, kind="bad_input"):
    return {"ok": False, "error": message, "error_kind": kind}


def _qint(name, value):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be an integer, got {value!r}")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be an integer") from None


def _qpage(rows, limit, offset, total=None):
    page = rows[offset:offset + limit]
    known = len(rows) if total is None else total
    return page, {"count": len(page), "total": known,
                  "has_more": offset + len(page) < known,
                  "limit": limit, "offset": offset}


class _CardArenaService:
    """Default adapter over this module's own rungs (injectable)."""

    def __init__(self, fetcher=None, store_path=""):
        self.fetcher = fetcher
        self.store_path = store_path

    def search(self, query, limit):
        return search_cards(query=query, limit=limit,
                            fetcher=self.fetcher)

    def card(self, ref):
        return card_detail(ref=ref, fetcher=self.fetcher)

    def pack(self, player):
        return open_pack(player=player, fetcher=self.fetcher,
                         store_path=self.store_path)

    def collection(self, player, limit):
        return collection(player=player, limit=limit,
                          store_path=self.store_path)

    def profile(self, player):
        return profile(player=player, store_path=self.store_path)

    def trade(self, player, sub, partner, give, want, trade_id):
        return trade(player=player, sub=sub, partner=partner,
                     give=give, want=want, trade_id=trade_id,
                     store_path=self.store_path)


def _unwrap(out, action):
    if not out.get("ok"):
        kind = str(out.get("error_kind") or "upstream")
        if kind == "rung_failed":
            kind = "upstream"
        return _qerr(str(out.get("error") or "card arena rung "
                         "failed"), kind=kind)
    result = {k: v for k, v in out.items()
              if k not in ("ok", "action")}
    return {"ok": True, "action": action, **result}


def card_arena_query(action="status", *, query="", ref="", player="",
                     partner="", sub="list", give="", want="",
                     trade_id="", limit=8, offset=0, service=None,
                     fetcher=None, store_path=""):
    """Compose the card arena organ. ``service`` injectable."""
    action = str(action or "").strip().lower()
    if action not in CARD_ARENA_QUERY_ACTIONS:
        return _qerr(f"unknown action {action!r} — one of "
                     f"{', '.join(CARD_ARENA_QUERY_ACTIONS)}")
    try:
        limit = _qint("limit", limit)
        offset = _qint("offset", offset)
    except ValueError as exc:
        return _qerr(str(exc))
    if not 1 <= limit <= 100 or offset < 0:
        return _qerr("limit must be 1..100 and offset >= 0")
    if action in ("status", "home"):
        return {"ok": True, "action": action,
                "actions": list(CARD_ARENA_QUERY_ACTIONS),
                "starting_coins": STARTING_COINS,
                "pack_cost_coins": PACK_COST, "pack_size": PACK_SIZE,
                "source": _SOURCE}
    if action == "tiers":
        rows = [{"tier": tier, "rarity": rarity,
                 "min_favourites": floor, "value_coins": value,
                 "pack_weight": _TIER_WEIGHTS[tier]}
                for floor, tier, rarity, value in _TIERS]
        page, meta = _qpage(rows, limit, offset)
        return {"ok": True, "action": action, "tiers": page,
                "source": _SOURCE, **meta}
    # Validation before any network or store touch.
    query = str(query or "").strip()
    ref = str(ref or "").strip()
    sub = str(sub or "list").strip().lower()
    if action == "search" and not query:
        return _qerr("query is required — which character?")
    if action == "card" and not ref.removeprefix("anilist:").isdigit():
        return _qerr("ref must be a card id from search, "
                     "e.g. anilist:40")
    if action in ("pack", "collection", "trades", "trade",
                  "profile"):
        name = _player_name(player)
        if isinstance(name, dict):
            return _qerr(name["error"])
        player = name
    if action == "trade":
        if sub not in {"offer", "accept", "cancel", "list"}:
            return _qerr("trade sub must be offer|accept|cancel|list")
        if sub == "offer" and not (str(partner or "").strip()
                                   and str(give or "").strip()
                                   and str(want or "").strip()):
            return _qerr("partner, give and want instance ids are "
                         "required for an offer")
        if sub in ("accept", "cancel") \
                and not str(trade_id or "").strip():
            return _qerr("trade_id is required to accept/cancel")

    svc = service if service is not None else _CardArenaService(
        fetcher=fetcher, store_path=store_path)
    if action == "search":
        fetch = min(offset + limit + 1, 25)  # rung cap; probe row
        out = _unwrap(svc.search(query, fetch), action)
        if not out["ok"]:
            return out
        rows = out.pop("cards", [])
        page, meta = _qpage(rows, limit, offset)
        return {**out, "cards": page, **meta,
                "total_is_floor": meta["has_more"]}
    if action == "card":
        return _unwrap(svc.card(ref), action)
    if action == "pack":
        return _unwrap(svc.pack(player), action)
    if action == "collection":
        out = _unwrap(svc.collection(player, 100), action)
        if not out["ok"]:
            return out
        rows = out.pop("cards", [])
        total = out.pop("total", len(rows))
        page, meta = _qpage(rows, limit, offset, total=total)
        return {**out, "cards": page, **meta,
                "total_is_floor": total > len(rows)}
    if action == "profile":
        return _unwrap(svc.profile(player), action)
    if action == "trades":
        out = _unwrap(svc.trade(player, "list", "", "", "", ""),
                      action)
        if not out["ok"]:
            return out
        rows = out.pop("trades", [])
        page, meta = _qpage(rows, limit, offset)
        return {**out, "trades": page, **meta}
    return _unwrap(svc.trade(player, sub, partner, give, want,
                             trade_id), action)


def format_card_arena_query(out):
    """Plain-words rendering, same on TG and WA."""
    if not out.get("ok"):
        return str(out.get("error") or "that didn't work")
    action = out.get("action")
    if action in ("search", "collection", "pack"):
        if out.get("text") and action != "collection":
            return str(out["text"])
        lines = [f"{out.get('count', 0)} of {out.get('total', 0)} "
                 f"card(s)"]
        lines += [f"  {c.get('name')} — tier {c.get('tier')} "
                  f"{c.get('rarity')} "
                  f"[{c.get('instance_id') or c.get('card_id')}]"
                  for c in out.get("cards", [])]
        return "\n".join(lines)
    if action == "tiers":
        return "\n".join(
            f"tier {t['tier']} {t['rarity']}: "
            f"{t['min_favourites']}+ favourites, "
            f"{t['value_coins']} coins"
            for t in out.get("tiers", []))
    if action == "trades":
        rows = out.get("trades", [])
        if not rows:
            return f"{out.get('player')} has no open trades"
        return "\n".join(
            f"  {t.get('give_name')} for {t.get('want_name')} "
            f"[trade {t.get('trade_id')}]" for t in rows)
    if out.get("text"):
        return str(out["text"])
    return (f"Card arena: {', '.join(out.get('actions', []))} — "
            f"{out.get('source', '')}")


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "card_arena",
        description=(
            "Devon's native anime character card game (shoob-class "
            "capability, no third-party account wrapped). Plain "
            "words: 'find the card for Luffy', 'open a pack for "
            "Anu', 'show my card collection', 'trade my card with "
            "Stephanie', 'my card arena profile'. Actions: search "
            "(query), card (ref from search), pack (player — "
            f"{PACK_SIZE} cards for {PACK_COST} arena coins, "
            f"{STARTING_COINS} starting coins), collection "
            "(player), trade (player, sub=offer|accept|cancel|list, "
            "partner, give/want instance ids, trade_id), profile "
            "(player). Catalog rows come from AniList with "
            "provenance on every card; collections/coins/trades "
            "are Devon's own store."
        ),
        capability=Capability.SOCIAL_PLAY,
        action_capabilities={
            "search": Capability.NET_OUT,
            "card": Capability.NET_OUT,
            "collection": Capability.DB_READ,
            "profile": Capability.DB_READ,
            "pack": Capability.SOCIAL_PLAY,
            "trade": Capability.SOCIAL_PLAY,
        },
        needs_brain=False,
        annotations={"idempotent": False, "open_world": True},
        metadata={"graph": {
            "inputs": ["text.query", "game.player", "game.card-instance"],
            "outputs": ["game.card", "game.collection",
                        "game.profile", "game.trade"],
            "cost": ["arena-coins", "network"],
            "latency": ["network", "local"],
            "idempotency": "false",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — search|card|pack|collection|trade|profile",
            "query": "str — character name for search",
            "ref": "str — card id from search, e.g. anilist:40",
            "player": "str — whose arena (pack/collection/trade/profile)",
            "partner": "str — trade partner (trade offer)",
            "sub": "str — trade sub-action offer|accept|cancel|list",
            "give": "str — instance id offered (trade offer)",
            "want": "str — instance id wanted (trade offer)",
            "trade_id": "str — trade id (trade accept/cancel)",
            "limit": "int — max results (search cap 25, collection cap 100)",
        },
        examples=["find the card for Luffy",
                  "open a pack for Anu",
                  "show my card collection",
                  "my card arena profile"],
    )
    def card_arena_tool(action: str = "search", query: str = "",
                        ref: str = "", player: str = "",
                        partner: str = "", sub: str = "list",
                        give: str = "", want: str = "",
                        trade_id: str = "",
                        limit: int = 8) -> dict[str, Any]:
        return card_arena(action=action, query=query, ref=ref,
                          player=player, partner=partner, sub=sub,
                          give=give, want=want, trade_id=trade_id,
                          limit=limit)
