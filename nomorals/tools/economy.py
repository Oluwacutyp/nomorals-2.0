"""The ``economy`` tool: the brain's own hands on the economy.

This is how Devon reaches the shop, the wallet, quests, gems and
group sparks from plain language — "buy me a hint scroll",
"claim my quest", "check my gems", "pay Ada 50 sparks" become
real settlements on the existing organs, not a command menu.
Actions: balance | shop | buy | use | quests | claim | pay |
gems | convert | wallet | welcome | referral | directory |
motw | addbot. The growth actions delegate to the pure organ
(:mod:`nomorals.community.group_growth`) over the surface's
economy state; persistence of referral records and minting
invite links are surface/adapter duties reached defensively
when the surface offers them.

The tool is only a surface: every action is backed by the
existing methods — :class:`GameEconomy` for coins/shop/gems,
:class:`GroupEconomy` for sparks/quests/pay, :class:`GemExchange`
for the gem leg, :class:`TokenEconomy` nowhere (tokens have their
own /tokens surface). The refusal-before-spending discipline is
the same as the chat handlers': a balance or validity check runs
BEFORE anything moves, a refusal moves nothing, and a spend
whose follow-through fails is refunded.

Devon plays as herself (C-4): ``player`` names the actor. An
empty ``player`` — or ``player="devon"`` — resolves to Devon's
own identity (:func:`devon_player`, key ``devon:devon``), a real
persisted profile in the player store with her own coins, gems
and items, plus a ``devon`` member wallet in any group economy
she belongs to. She earns from her own play and spends on her
own purchases through exactly the same methods a user does.
Passing a ``platform:sender`` key (or a bare sender id) plays as
that member instead; the games tool's ``_player`` helper stays
the authority for game seats — this module only resolves the
economy actor.
"""
from __future__ import annotations

from typing import Any

from ..core.policy import Capability

__all__ = [
    "DEVON_PLAYER_KEY", "DEVON_MEMBER_ID",
    "devon_player", "resolve_economy_player",
    "devon_wallet", "devon_earn", "devon_spend",
    "devon_group_wallet", "register",
    "ECONOMY_QUERY_ACTIONS", "economy_is_write", "economy_query",
    "format_economy_query",
]

#: Devon's own game identity: a persisted player profile, not a
#: special case. Her coins/gems/items live in the player store
#: under this key, exactly like any member's.
DEVON_PLAYER_KEY = "devon:devon"
#: Devon's member id inside a group economy ledger.
DEVON_MEMBER_ID = "devon"


def devon_player() -> Any:
    """Devon as a game player: the brain's own seat."""
    from ..games.players import Player
    return Player(key=DEVON_PLAYER_KEY, platform="devon",
                  name="Devon", is_ai=True)


def resolve_economy_player(player: str, *, name: str = "") -> Any:
    """Resolve the economy actor for a tool call.

    ``""`` or ``"devon"`` → Devon herself (the brain's own
    wallet — C-4). ``"platform:sender"`` → that member's game
    profile. A bare id → the same sender on the ``spine``
    platform (the games tool's convention).
    """
    raw = (player or "").strip()
    if not raw or raw.lower() == "devon":
        return devon_player()
    from ..games.players import Player
    if ":" in raw:
        platform, sender = raw.split(":", 1)
        return Player.from_sender(platform, sender,
                                  name or sender)
    return Player.from_sender("spine", raw, name or raw)


def devon_wallet(store: Any, db: Any) -> dict[str, Any]:
    """Devon's game wallet: coins, game gems, owned items.

    ``store`` is a :class:`PlayerStore`, ``db`` the games
    Database. The wallet persists because the profile does —
    nothing here is session-scoped.
    """
    from ..games.economy import GameEconomy, gem_balance
    player = devon_player()
    prof = store.get_for(player)
    return {"player": DEVON_PLAYER_KEY,
            "coins": GameEconomy(store).balance(player),
            "gems": gem_balance(db, DEVON_PLAYER_KEY),
            "items": dict(prof.items or {}),
            "wins": prof.wins, "games_played": prof.games_played}


def devon_earn(store: Any, db: Any, amount: int,
               reason: str = "") -> int:
    """Credit Devon's wallet (her own play paying her). Returns
    the new coin balance. Non-positive amounts are a no-op."""
    from ..games.economy import record_ledger
    amount = max(0, int(amount))
    if not amount:
        return devon_wallet(store, db)["coins"]
    new_balance = store.add_coins(
        devon_player(), amount, reason or "devon:earn")
    record_ledger(db, DEVON_PLAYER_KEY, "source", amount,
                  f"devon:{reason or 'earn'}")
    return new_balance


def devon_spend(store: Any, amount: int, reason: str = ""
                ) -> int | None:
    """Spend from Devon's wallet. Returns the new balance, or
    None when she cannot afford it — refusal-before-spending:
    nothing moves on a refusal."""
    amount = int(amount)
    if amount <= 0:
        return devon_wallet(store, getattr(store, "db", None))["coins"] \
            if getattr(store, "db", None) is not None else None
    return store.spend_coins(devon_player(), amount,
                             reason or "devon:spend")


def devon_group_wallet(surface: Any, group_id: str) -> dict[str, Any]:
    """Devon's wallet inside one group economy: sparks, bank,
    estate gems. Zeroes when she is not a member there."""
    econ = surface.economy
    estate = surface.estate_summary(group_id, DEVON_MEMBER_ID)
    return {"group": group_id,
            "sparks": econ.balance(group_id, DEVON_MEMBER_ID),
            "bank": econ.bank_balance(group_id, DEVON_MEMBER_ID),
            "estate_gems": int(estate.get("gems") or 0)}


def _surface(context: Any) -> Any:
    from ..social.chat.group_surface import default_surface
    settings = getattr(context, "settings", None)
    ws_dir = getattr(settings, "workspace_dir", ".") or "."
    return default_surface(ws_dir)


def _game(context: Any, registry: Any) -> tuple[Any, Any, Any] | None:
    """(GameEconomy, PlayerStore, db) or None when no game db."""
    db = getattr(context, "db", None)
    if db is None:
        return None
    try:
        from .games import _engine as _games_engine
        eng = _games_engine(registry)
        return eng.economy, eng.store, db
    except Exception:  # noqa: BLE001 - no engine, no game actions
        return None


def _find_group(surface: Any, group: str) -> str | None:
    """Resolve a group name/key to its key, or None. Mirrors the
    group_heist tool: substring match on title/key, ambiguous
    matches refuse rather than guess."""
    from ..social.chat.group_surface import GroupSurface  # noqa: F401
    want = (group or "").strip().lower()
    if not want:
        return None
    keys = [k for k in surface.store.data.keys()
            if not surface.is_channel(k)]
    exact = [k for k in keys if k.lower() == want]
    if len(exact) == 1:
        return exact[0]
    matches = []
    for k in keys:
        title = str(surface.store.group(k).get("title") or "")
        if want in k.lower() or (title and want in title.lower()):
            matches.append(k)
    if len(matches) == 1:
        return matches[0]
    return None


def _growth_settings(surface: Any, group_key: str) -> dict[str, Any]:
    """A group's merged growth settings, read defensively: the
    raw stored ``settings["growth"]`` first (the surface's merged
    view carries it once the coordinator adds "growth" to its
    defaults table), then the merged view."""
    from ..community.group_growth import merge_growth_settings

    raw = None
    try:
        entry = surface.store.data.get(group_key) or {}
        raw = (entry.get("settings") or {}).get("growth")
    except Exception:  # noqa: BLE001 - settings are best-effort
        raw = None
    if raw is None:
        try:
            raw = surface.store.peek_settings(group_key).get("growth")
        except Exception:  # noqa: BLE001
            raw = None
    return merge_growth_settings(raw)


def _member_id(actor: Any) -> str:
    return DEVON_MEMBER_ID if actor.key == DEVON_PLAYER_KEY \
        else actor.key.split(":", 1)[-1]


def _find_member(surface: Any, group_key: str, target: str) -> str | None:
    """Resolve a pay target (member id, @username, or display
    name) to a member id inside ``group_key``, or None."""
    want = (target or "").strip().lstrip("@").lower()
    if not want:
        return None
    members = surface.members(group_key)
    if want in members:
        return want
    for uid, rec in members.items():
        if str(rec.get("username") or "").lower() == want:
            return uid
        if str(rec.get("name") or "").lower() == want:
            return uid
    return None


def register(registry: Any) -> None:
    """Attach the ``economy`` tool."""

    @registry.register(
        "economy",
        description=(
            "The game + group economy, shop, quests and gems. "
            "Actions: balance (coins, gems, sparks, quests), shop "
            "(what the game shop sells), buy (buy a shop item — "
            "refuses before spending when unaffordable), use "
            "(spend an owned item), quests (group quests, or "
            "achievement progress when no group is given), claim "
            "(claim a finished group quest), pay (send group "
            "sparks to a member — refuses before spending when "
            "unaffordable), gems (both gem purses, distinctly "
            "labelled), convert (game gems ⇄ estate gems), wallet "
            "(Devon's own wallet), welcome (the welcome quest "
            "chain in a group; quest=<step> claims it), referral "
            "(your referral code + standing in a group), "
            "directory (public groups; item=<query> searches), "
            "motw (member of the week in a group), addbot "
            "(add-Devon-to-a-group links; item=<preset> "
            "minimal|recommended|full). player= names the actor: empty "
            "or 'devon' acts as Devon herself; 'platform:sender' "
            "acts as that member. group= names the group for "
            "group actions."
        ),
        capability="social.play",
    )
    def economy(
        action: str,
        *,
        player: str = "",
        name: str = "",
        group: str = "",
        item: str = "",
        amount: int = 0,
        target: str = "",
        quest: str = "",
        direction: str = "",
        bot: str = "",
    ) -> dict[str, Any]:
        """Run an economy action and return the result."""
        action = (action or "").strip().lower()
        # Host sender binding + per-call context: never the
        # register-time captured context (stale shared copy),
        # never a caller-claimed player when a verified turn is
        # live. Empty player = Devon only for the owner in a
        # private audience; a group member's empty claim binds
        # to that member, not to Devon's wallet.
        context = registry.context
        _host = registry.host_identity()
        if _host is not None and action not in (
                "directory", "addbot", "motw"):
            if not str(player or "").strip():
                player = ("devon" if (_host.get("owner_identity")
                                      and _host.get(
                                          "private_audience"))
                          else _host.get("actor", ""))
            player, _err, _host = registry.bind_host_identity(
                player, allow_devon=True)
            if _err is not None:
                return _err
            if action == "wallet" and player != "devon":
                return {"ok": False,
                        "error": "host_sender_mismatch",
                        "message": "Devon's wallet is owner-"
                        "private — refused, nothing executed"}
        actor = resolve_economy_player(player, name=name)
        surface = _surface(context)
        game = _game(context, registry)

        if action == "wallet":
            if game is None:
                return {"ok": False,
                        "error": "no game database on this registry."}
            _econ, store, db = game
            out = devon_wallet(store, db)
            groups = []
            for grp in surface.groups_for_member(DEVON_MEMBER_ID):
                if grp.get("kind") == "channel":
                    continue
                groups.append(devon_group_wallet(
                    surface, str(grp.get("key"))))
            out["groups"] = groups
            out["note"] = (f"Devon's wallet: 🪙 {out['coins']} · "
                           f"{out['gems']} game 💎 · "
                           f"{len(out['items'])} item kinds")
            return {"ok": True, **out}

        if action == "balance":
            out: dict[str, Any] = {"player": actor.key}
            if game is None:
                return {"ok": False,
                        "error": "no game database on this registry."}
            gecon, store, db = game
            from ..games.economy import gem_balance
            out["coins"] = gecon.balance(actor)
            out["gems"] = gem_balance(db, actor.key)
            out["items"] = dict(store.get_for(actor).items or {})
            if group:
                key = _find_group(surface, group)
                if key is None:
                    return {"ok": False,
                            "error": f"no group matching {group!r}."}
                member = actor.key.split(":", 1)[-1] \
                    if actor.key != DEVON_PLAYER_KEY else DEVON_MEMBER_ID
                econ = surface.economy
                prog = econ.quest_progress(key, member)
                out["group"] = key
                out["sparks"] = econ.balance(key, member)
                out["bank"] = econ.bank_balance(key, member)
                out["estate_gems"] = surface.estate_summary(
                    key, member).get("gems", 0)
                out["quests_ready"] = sum(
                    1 for q in prog.values()
                    if q.get("complete") and not q.get("claimed"))
                out["quests_total"] = len(prog)
            out["note"] = (f"{actor.key}: 🪙 {out['coins']} · "
                           f"{out['gems']} game 💎"
                           + (f" · {out.get('sparks', 0)} sparks "
                              f"in {out.get('group', '')}"
                              if group and "sparks" in out else ""))
            return {"ok": True, **out}

        if action == "shop":
            if game is None:
                return {"ok": False,
                        "error": "no game database on this registry."}
            gecon, _store, _db = game
            return {"ok": True,
                    "note": gecon.catalog_text("any", actor),
                    "items": [i.to_dict() for i in gecon.catalog("any")]}

        if action == "buy":
            if game is None:
                return {"ok": False,
                        "error": "no game database on this registry."}
            gecon, store, _db = game
            slug = (item or "").strip().lower()
            if not slug:
                return {"ok": False, "error": "buy needs item=<slug>."}
            # Refusal BEFORE spending: the price is checked
            # against the balance first, so an unaffordable buy
            # never touches the wallet (purchase() re-checks
            # atomically and refunds a failed gear grant). The
            # price map covers the whole shop, not just the
            # "any"-game slice — a game-specific item (keycard,
            # blueprint, ...) is just as buyable.
            from ..games.economy import DEFAULT_SHOP
            prices = {i.slug: i.cost for i in DEFAULT_SHOP}
            from ..games.gear import GEAR_CATALOG
            prices.update({slug: d.cost
                           for slug, d in GEAR_CATALOG.items()})
            price = prices.get(slug)
            if price is not None:
                # The charge is the dynamic price, not list — the
                # refusal must quote/check what purchase() will
                # actually take, or an affordable buy is refused
                # (and an unaffordable one waved through to fail).
                price = gecon._price(price)
            if price is not None and gecon.balance(actor) < price:
                return {"ok": False,
                        "error": (f"{slug} costs 🪙 {price} — "
                                  f"{actor.key} has "
                                  f"🪙 {gecon.balance(actor)}. "
                                  f"Nothing was spent."),
                        "balance": gecon.balance(actor)}
            ok, msg = gecon.purchase(actor, slug)
            return {"ok": ok,
                    "note": msg,
                    "balance": gecon.balance(actor),
                    **({} if ok else {"error": msg})}

        if action == "use":
            if game is None:
                return {"ok": False,
                        "error": "no game database on this registry."}
            gecon, _store, _db = game
            slug = (item or "").strip().lower()
            if not slug:
                return {"ok": False, "error": "use needs item=<slug>."}
            if not gecon.consume(actor, slug):
                return {"ok": False,
                        "error": f"{actor.key} owns no {slug} to use."}
            return {"ok": True,
                    "note": f"used one {slug}.",
                    "remaining": gecon.count(actor, slug)}

        if action == "quests":
            if group:
                key = _find_group(surface, group)
                if key is None:
                    return {"ok": False,
                            "error": f"no group matching {group!r}."}
                member = DEVON_MEMBER_ID \
                    if actor.key == DEVON_PLAYER_KEY \
                    else actor.key.split(":", 1)[-1]
                prog = surface.economy.quest_progress(key, member)
                lines = []
                for qid, q in prog.items():
                    mark = ("✅ claimed" if q.get("claimed") else
                            "🎁 ready to claim" if q.get("complete") else
                            f"{q.get('have')}/{q.get('need')}")
                    lines.append(f"`{qid}` — {q.get('name')}: {mark} "
                                 f"(+{q.get('reward')} sparks)")
                return {"ok": True, "group": key,
                        "quests": prog,
                        "note": "\n".join(lines) or "no quests here."}
            if game is None:
                return {"ok": False,
                        "error": "no game database on this registry."}
            _gecon, _store, db = game
            from ..games.achievements import render_progress
            return {"ok": True,
                    "note": render_progress(db, actor.key,
                                            actor.name)}

        if action == "claim":
            if not group or not quest:
                return {"ok": False,
                        "error": "claim needs group=<group> quest=<id>."}
            key = _find_group(surface, group)
            if key is None:
                return {"ok": False,
                        "error": f"no group matching {group!r}."}
            member = DEVON_MEMBER_ID \
                if actor.key == DEVON_PLAYER_KEY \
                else actor.key.split(":", 1)[-1]
            entry = surface.economy.claim_quest(
                key, member, quest.strip().lower())
            if entry is None:
                return {"ok": False,
                        "error": ("that quest isn't claimable — either "
                                  "not finished yet, or already claimed "
                                  "this period.")}
            return {"ok": True,
                    "note": (f"claimed {quest}: +{entry.amount} sparks "
                             f"(balance "
                             f"{surface.economy.balance(key, member)})."),
                    "amount": entry.amount,
                    "balance": surface.economy.balance(key, member)}

        if action == "pay":
            if not group or not target:
                return {"ok": False,
                        "error": "pay needs group=<group> target=<member>."}
            key = _find_group(surface, group)
            if key is None:
                return {"ok": False,
                        "error": f"no group matching {group!r}."}
            member = DEVON_MEMBER_ID \
                if actor.key == DEVON_PLAYER_KEY \
                else actor.key.split(":", 1)[-1]
            recipient = _find_member(surface, key, target)
            if recipient is None:
                return {"ok": False,
                        "error": f"no member matching {target!r} here."}
            if isinstance(amount, bool) or not isinstance(amount, int):
                return {"ok": False,
                        "error": "amount has to be a whole number."}
            amt = amount
            if amt <= 0:
                return {"ok": False,
                        "error": "amount has to be positive."}
            if recipient == member:
                return {"ok": False,
                        "error": "you can't pay yourself."}
            # Refusal BEFORE spending: surface.pay re-checks,
            # but the tool states the balance first so a refusal
            # is specific and nothing moves on it.
            if surface.economy.balance(key, member) < amt:
                return {"ok": False,
                        "error": (f"{member} has "
                                  f"{surface.economy.balance(key, member)} "
                                  f"sparks — not {amt}. Nothing moved."),
                        "balance": surface.economy.balance(key, member)}
            out = surface.pay(key, member, recipient, amt)
            if not out.get("ok"):
                return {"ok": False,
                        "error": (f"payment refused ({out.get('reason')}) "
                                  f"— nothing moved."),
                        "balance": surface.economy.balance(key, member)}
            return {"ok": True,
                    "note": (f"paid {amt} sparks to {recipient} "
                             f"(fee {out.get('fee', 0)}, net "
                             f"{out.get('net', amt)})."),
                    "fee": out.get("fee", 0), "net": out.get("net", amt),
                    "balance": out.get("balance")}

        if action == "gems":
            if game is None:
                return {"ok": False,
                        "error": "no game database on this registry."}
            _gecon, _store, db = game
            if not group:
                from ..games.economy import gem_balance
                return {"ok": True,
                        "game_gems": gem_balance(db, actor.key),
                        "note": (f"{actor.key} holds "
                                 f"{gem_balance(db, actor.key)} game 💎. "
                                 f"Pass group=<group> for the estate 💎 "
                                 f"purse and the conversion quote.")}
            key = _find_group(surface, group)
            if key is None:
                return {"ok": False,
                        "error": f"no group matching {group!r}."}
            member = DEVON_MEMBER_ID \
                if actor.key == DEVON_PLAYER_KEY \
                else actor.key.split(":", 1)[-1]
            from ..community.group_exchange import GemExchange, render_gem_purses
            gx = GemExchange(db, surface.estate)
            cfg = surface.exchange_cfg(key)
            return {"ok": True, "group": key,
                    "quote": gx.quote(key, member, actor.key, cfg),
                    "note": render_gem_purses(
                        db, surface.estate, key, member, actor.key)}

        if action == "convert":
            if game is None:
                return {"ok": False,
                        "error": "no game database on this registry."}
            if not group:
                return {"ok": False,
                        "error": "convert needs group=<group>."}
            key = _find_group(surface, group)
            if key is None:
                return {"ok": False,
                        "error": f"no group matching {group!r}."}
            member = DEVON_MEMBER_ID \
                if actor.key == DEVON_PLAYER_KEY \
                else actor.key.split(":", 1)[-1]
            _gecon, _store, db = game
            from ..community.group_exchange import GemExchange
            gx = GemExchange(db, surface.estate)
            cfg = surface.exchange_cfg(key)
            if isinstance(amount, bool) or not isinstance(amount, int):
                return {"ok": False,
                        "error": "amount has to be a whole number."}
            amt = amount
            want = (direction or "").strip().lower()
            if want in ("game_to_estate", "game", "forward"):
                out = gx.convert_game_to_estate(
                    key, member, actor.key, amt, cfg)
            elif want in ("estate_to_game", "estate", "reverse"):
                out = gx.convert_estate_to_game(
                    key, member, actor.key, amt, cfg)
            else:
                return {"ok": False,
                        "error": ("direction has to be game_to_estate "
                                  "or estate_to_game.")}
            if not out.get("ok"):
                return {"ok": False, "error": out.get("error", "refused."),
                        **{k: v for k, v in out.items()
                           if k in ("game_gems", "estate_gems")}}
            return {"ok": True, **out,
                    "note": (f"converted: {out.get('game_spent', '')} "
                             f"game 💎 → {out.get('estate_credited', '')} "
                             f"estate 💎" if out.get("direction")
                             == "game_to_estate" else
                             f"converted: {out.get('estate_spent', '')} "
                             f"estate 💎 → {out.get('game_credited', '')} "
                             f"game 💎")}

        if action in ("welcome", "referral", "motw"):
            if not group:
                return {"ok": False,
                        "error": f"{action} needs group=<group>."}
            key = _find_group(surface, group)
            if key is None:
                return {"ok": False,
                        "error": f"no group matching {group!r}."}
            member = _member_id(actor)
            settings = _growth_settings(surface, key)
            econ = surface.economy
            if action == "welcome":
                from ..community.group_growth import evaluate_welcome_chain, welcome_quest_id
                prog = econ.quest_progress(key, member)
                claimed = [qid for qid, q in prog.items()
                           if q.get("period") == "welcome"
                           and q.get("claimed")]
                chain = evaluate_welcome_chain(
                    econ.activities(key), member,
                    joined_ts=econ.member_join_epoch(key, member),
                    claimed=claimed, settings=settings)
                if quest:
                    step = quest.strip().lower().removeprefix(
                        "welcome_")
                    entry = econ.claim_quest(
                        key, member, welcome_quest_id(step))
                    if entry is None:
                        return {"ok": False, "group": key,
                                "chain": chain,
                                "error": ("that welcome step isn't "
                                          "claimable — unfinished, "
                                          "locked behind an earlier "
                                          "step, or already claimed.")}
                    return {"ok": True, "group": key, "chain": chain,
                            "amount": entry.amount,
                            "note": (f"welcome step claimed: "
                                     f"+{entry.amount} sparks.")}
                lines = []
                for row in chain:
                    mark = ("✅ claimed" if row["claimed"] else
                            "🎁 ready to claim" if row["claimable"] else
                            "🔒 locked" if row["locked"] else
                            f"{row['have']}/{row['need']}")
                    lines.append(
                        f"`{row['id']}` — {row['name']}: {mark} "
                        f"(+{row['reward']} sparks)")
                return {"ok": True, "group": key, "chain": chain,
                        "note": "\n".join(lines)}
            if action == "referral":
                from ..community.group_growth import (
                    make_referral_code,
                    referral_link_name,
                    referral_summary,
                )
                # Records persist on the surface when the
                # coordinator wires them; until then the code +
                # standing shape still answer honestly.
                records: list[dict[str, Any]] = []
                getter = getattr(surface, "referral_records", None)
                if callable(getter):
                    try:
                        records = list(getter(key) or [])
                    except Exception:  # noqa: BLE001
                        records = []
                summary = referral_summary(records, key, member)
                code = make_referral_code(key, member)
                out: dict[str, Any] = {
                    "ok": True, "group": key, "code": code,
                    "link_name": referral_link_name(code),
                    "summary": summary,
                    "settings": {
                        k: settings[k] for k in (
                            "referrals_enabled", "referral_reward",
                            "referral_vest_days",
                            "referral_min_activity")},
                    "note": (f"your referral code in this group: "
                             f"{code} — joins through your "
                             f"referral link pay "
                             f"{settings['referral_reward']} sparks "
                             f"once the invitee stays "
                             f"{settings['referral_vest_days']}d.")}
                minter = getattr(surface, "referral_invite_link",
                                 None)
                if callable(minter):
                    try:
                        minted = minter(key, member)
                        if isinstance(minted, dict) and minted.get(
                                "invite"):
                            out["invite_link"] = minted["invite"]
                    except Exception:  # noqa: BLE001
                        pass
                return out
            # motw
            from ..community.group_growth import member_of_the_week
            verdict = member_of_the_week(
                econ.activities(key), econ.ledger_entries(key),
                settings=settings)
            winner = verdict["winner"]
            if winner is None:
                note = ("no member of the week yet — nobody scored "
                        "in the window.")
            else:
                note = (f"🏆 member of the week: {winner['member']} "
                        f"({winner['score']} pts, "
                        f"{winner['activities']} activities, "
                        f"{winner['earned']} sparks earned).")
            return {"ok": True, "group": key, **verdict,
                    "note": note}

        if action == "directory":
            from ..community.group_growth import search_directory
            from ..social.site import directory_entries
            titles = {}
            try:
                for k in list(surface.store.data):
                    title = str(surface.store.group(k).get(
                        "title") or "")
                    if title:
                        titles[k] = title
            except Exception:  # noqa: BLE001 - titles decorate
                titles = {}
            entries = search_directory(
                directory_entries(surface, titles=titles),
                item or target)
            lines = [
                f"· {e['title'] or 'Group'}"
                + (f" — {e['blurb']}" if e["blurb"] else "")
                + (f" ({e['members']} members)" if e["members"]
                   else "")
                + (f" {e['join_link']}" if e["join_link"] else "")
                for e in entries]
            return {"ok": True, "entries": entries,
                    "note": ("\n".join(lines) if lines else
                             "no public groups in the directory "
                             "yet.")}

        if action == "addbot":
            from ..community.group_growth import addbot_link, addbot_links, make_referral_code
            username = (bot or "").strip().lstrip("@")
            if not username:
                settings_obj = getattr(context, "settings", None)
                web = getattr(settings_obj, "web", None)
                username = str(getattr(web, "bot_username", "")
                               or "").strip().lstrip("@")
            if not username:
                return {"ok": False,
                        "error": ("no bot username configured — "
                                  "pass bot=<username>.")}
            ref = ""
            if group:
                key = _find_group(surface, group)
                if key is not None:
                    ref = make_referral_code(key, _member_id(actor))
            preset = (item or "").strip().lower()
            if preset:
                link = addbot_link(username, preset=preset, ref=ref,
                                   source="economy-tool")
                return {"ok": True, "preset": preset, "link": link,
                        "note": f"add Devon to a group: {link}"}
            links = addbot_links(username, ref=ref,
                                 source="economy-tool")
            return {"ok": True, "links": links,
                    "note": "\n".join(
                        f"{name}: {link}"
                        for name, link in links.items())}

        return {"ok": False,
                "error": (f"unknown action {action!r} — balance/shop/buy/"
                          "use/quests/claim/pay/gems/convert/wallet/"
                          "welcome/referral/directory/motw/addbot")}


# ── economy_query: parity composition (Wave 179) ─────────────────
# Composes this organ (game coins/shop/gems + group sparks/quests/
# pay + gem exchange + growth) into one validated query surface for
# endpoint / brain / plain-words parity. Mutations delegate to the
# exact registered ``economy`` tool closure — refusal-before-
# spending and refund discipline are the chat/brain ones, never a
# second implementation. Reads are paged where list-shaped.

ECONOMY_QUERY_ACTIONS = (
    "status", "home", "actions", "balance", "shop", "buy", "use",
    "quests", "claim", "pay", "gems", "convert", "wallet",
    "welcome", "referral", "directory", "motw", "addbot")
_ECONOMY_ALIASES = {"catalogue": "actions", "catalog": "actions",
                    "coins": "balance", "sparks": "balance"}
_ECONOMY_WRITE_ACTIONS = frozenset(
    ("buy", "use", "claim", "pay", "convert"))
_ECONOMY_DIRECTIONS = ("game_to_estate", "game", "forward",
                       "estate_to_game", "estate", "reverse")
_ECONOMY_PRESETS = ("minimal", "recommended", "full")
_ECONOMY_SOURCE = ("Devon economy organ (game coins/shop/gems + "
                   "group sparks/quests/pay + gem exchange; "
                   "refusal-before-spending, nothing moves on a "
                   "refusal)")


def economy_is_write(action: str, quest: str = "") -> bool:
    """True when the action moves money/items (POST-only). The
    welcome chain read is a read; claiming a step is a write."""
    act = _ECONOMY_ALIASES.get(
        str(action or "").strip().lower(),
        str(action or "").strip().lower())
    if act in _ECONOMY_WRITE_ACTIONS:
        return True
    return act == "welcome" and bool(str(quest or "").strip())


def _eq_err(message: str, kind: str = "bad_input") -> dict[str, Any]:
    return {"ok": False, "error": message, "error_kind": kind,
            "source": _ECONOMY_SOURCE}


def _eq_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _eq_holder(context: Any) -> Any:
    """Registry-shaped holder cached on the context, so the games
    engine (and its ticker) is built once per context, not per
    query; the registered tool closure runs against it."""
    holder = getattr(context, "_economy_query_holder", None)
    if holder is None:
        from types import SimpleNamespace
        holder = SimpleNamespace(context=context)
        try:
            context._economy_query_holder = holder
        except Exception:  # noqa: BLE001 - exotic context
            pass
    return holder


def _eq_tool(context: Any):
    captured: dict[str, Any] = {}
    holder = _eq_holder(context)

    class _Capture:
        pass

    cap = _Capture()
    cap.context = context  # type: ignore[attr-defined]
    # Share the holder's cached games engine across calls.
    cap.__dict__["_games_engine"] = getattr(
        holder, "_games_engine", None)

    def _register(name: str, **_kw: Any):
        def deco(fn: Any) -> Any:
            captured[name] = fn
            return fn
        return deco

    cap.register = _register  # type: ignore[attr-defined]
    register(cap)
    # _game() caches the engine on the registry it is handed;
    # hand it the holder by swapping the closure's registry cell
    # is fragile — instead persist whatever the capture gained.
    return captured["economy"], holder, cap


def _eq_classify(action: str, out: dict[str, Any]) -> dict[str, Any]:
    if out.get("ok"):
        return {**out, "action": action, "source": _ECONOMY_SOURCE}
    msg = str(out.get("error") or "economy failed")
    low = msg.lower()
    if "no group matching" in low or "no member matching" in low:
        kind = "not_found"
    elif ("no game database" in low
          or "no bot username" in low):
        kind = "unavailable"
    elif any(s in low for s in (
            "nothing was spent", "nothing moved", "can't pay",
            "isn't claimable", "owns no", "payment refused",
            "costs", "has to be", "needs ", "direction has",
            "unknown action", "convert a positive", "too small",
            "exchange is off", "not ", "insufficient")):
        kind = "refused" if "needs " not in low and \
            "has to be" not in low and "direction has" not in low \
            and "unknown action" not in low else "bad_input"
    else:
        kind = "refused"
    return {**out, "action": action, "error_kind": kind,
            "source": _ECONOMY_SOURCE}


def economy_query(action: str = "status", *, player: str = "",
                  name: str = "", group: str = "", item: str = "",
                  amount: Any = 0, target: str = "", quest: str = "",
                  direction: str = "", bot: str = "",
                  limit: Any = 20, offset: Any = 0,
                  context: Any = None) -> dict[str, Any]:
    """Compose the economy organ. All validation runs before the
    surface/game store is touched; unknown groups/members are
    not_found, a missing game db is unavailable, and every money
    refusal keeps the organ's nothing-moved guarantee."""
    raw = str(action or "").strip().lower()
    action = _ECONOMY_ALIASES.get(raw, raw)
    if action not in ECONOMY_QUERY_ACTIONS:
        return _eq_err(f"unknown action {action!r} — one of "
                       f"{', '.join(ECONOMY_QUERY_ACTIONS)}")
    for label, value in (("limit", limit), ("offset", offset),
                         ("amount", amount)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _eq_err(f"{label} must be an integer")
    if not 1 <= limit <= 100 or offset < 0:
        return _eq_err("limit must be 1-100 and offset >= 0")
    text = {}
    for label, value in (("player", player), ("name", name),
                         ("group", group), ("item", item),
                         ("target", target), ("quest", quest),
                         ("direction", direction), ("bot", bot)):
        if not isinstance(value, str):
            return _eq_err(f"{label} must be a string")
        text[label] = value.strip()
    if action in ("buy", "use") and not text["item"]:
        return _eq_err(f"economy {action} needs item=<slug>")
    if action == "claim" and not (text["group"] and text["quest"]):
        return _eq_err("economy claim needs group= and quest=")
    if action == "pay":
        if not (text["group"] and text["target"]):
            return _eq_err("economy pay needs group= and target=")
        if amount <= 0:
            return _eq_err("economy pay amount must be positive")
    if action == "convert":
        if not text["group"]:
            return _eq_err("economy convert needs group=")
        if text["direction"].lower() not in _ECONOMY_DIRECTIONS:
            return _eq_err("economy convert direction must be "
                           "game_to_estate or estate_to_game")
        if amount <= 0:
            return _eq_err("economy convert amount must be positive")
    if action in ("welcome", "referral", "motw") \
            and not text["group"]:
        return _eq_err(f"economy {action} needs group=")
    if action == "addbot" and text["item"] \
            and text["item"].lower() not in _ECONOMY_PRESETS:
        return _eq_err("economy addbot item preset must be "
                       "minimal|recommended|full")

    if action in ("status", "home", "actions"):
        rows = [{"name": a,
                 "write": economy_is_write(a, "step")
                 if a == "welcome" else economy_is_write(a)}
                for a in ECONOMY_QUERY_ACTIONS]
        page, meta = _eq_page(rows, limit, offset)
        return {"ok": True, "action": action, "catalogue": page,
                **meta,
                "post_only": [a for a in ECONOMY_QUERY_ACTIONS
                              if economy_is_write(a)]
                + ["welcome (claiming a step)"],
                "note": ("economy ready — balance/shop/quests/"
                         "wallet reads; buy/use/claim/pay/convert "
                         "move money and refuse before spending"),
                "source": _ECONOMY_SOURCE}
    if context is None:
        return _eq_err("economy organ unavailable — no context "
                       "(game db + group surface) on this call",
                       "unavailable")
    tool, holder, cap = _eq_tool(context)
    try:
        out = tool(action, player=text["player"], name=text["name"],
                   group=text["group"], item=text["item"],
                   amount=amount, target=text["target"],
                   quest=text["quest"],
                   direction=text["direction"], bot=text["bot"])
    except Exception as exc:  # noqa: BLE001 - named upstream
        return _eq_err(f"economy {action} failed upstream: {exc}",
                       "upstream")
    finally:
        eng = getattr(cap, "_games_engine", None)
        if eng is not None:
            holder._games_engine = eng
    result = _eq_classify(action, dict(out))
    if result.get("ok"):
        if action == "shop" and isinstance(
                result.get("items"), list):
            page, meta = _eq_page(result["items"], limit, offset)
            result = {**result, "items": page, **meta}
        elif action == "directory" and isinstance(
                result.get("entries"), list):
            page, meta = _eq_page(result["entries"], limit, offset)
            result = {**result, "entries": page, **meta}
        elif action == "welcome" and isinstance(
                result.get("chain"), list):
            page, meta = _eq_page(result["chain"], limit, offset)
            result = {**result, "chain": page, **meta}
        elif action == "wallet" and isinstance(
                result.get("groups"), list):
            page, meta = _eq_page(result["groups"], limit, offset)
            result = {**result, "groups": page, **meta}
        elif action == "quests" and isinstance(
                result.get("quests"), dict):
            rows = [{"id": qid, **q} for qid, q in
                    result["quests"].items()]
            page, meta = _eq_page(rows, limit, offset)
            result = {**result, "quest_rows": page, **meta}
    return result


def format_economy_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not out.get("ok"):
        return f"Economy: {out.get('error', 'failed')}"
    action = out.get("action")
    if action in ("status", "home", "actions"):
        names = ", ".join(r["name"] for r in out["catalogue"])
        text = f"Economy actions: {names}"
        if out.get("has_more"):
            text += f" … more ({out['total']} total)"
        return text + f". Provenance: {out['source']}."
    note = str(out.get("note") or "").strip()
    if note:
        return note
    return f"Economy {action}: done. Source: {out.get('source', '')}."
