"""Economy gaps: garage upgrade (transport fare share),
licence renewal, and the Devon Board build door.

Audit findings pinned here: ``vehicle_level`` raised fare
share but nothing could raise the level; vehicles had no
licence/expiry/renewal at all; ``Arena.board_build`` existed
with no command, button or plain-word door.  All three ride
existing primaries (``arena_empire_garage`` verbs,
``arena_board`` build verb) — no new census primary.
Buttons (WA/TG/numbered), plain words and exactly-once
``op_id`` receipts are asserted by state, not reply text.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from nomorals.arena.binding import (
    ArenaCommandContext,
    classify_arena_verb,
    handle_arena_command,
)
from nomorals.arena.commands import dispatch, parse_command_text
from nomorals.arena.departments import resolve_departments
from nomorals.arena.empire import (
    GARAGE_MAX_LEVEL,
    LICENCE_TERM_DAYS,
    EmpireWorld,
    garage_upgrade_cost,
    licence_renewal_fee,
    vehicle_fare_bps,
)
from nomorals.arena.engine import Arena
from nomorals.arena.menus import MENUS, build_menu
from nomorals.community.department import safe_group_stem

T = "whatsapp:arena-a"
DAY = datetime(2026, 1, 5, 12, tzinfo=timezone.utc).timestamp()
NIGHT = datetime(2026, 1, 5, 23, tzinfo=timezone.utc).timestamp()
TERM = LICENCE_TERM_DAYS * 86400


@pytest.fixture()
def world():
    w = EmpireWorld()
    w.grant(T, "ada", 5_000_000, op_id="g1", now=DAY)
    w.grant(T, "bola", 5_000_000, op_id="g2", now=DAY)
    return w


def _buttons(result):
    assert result["whatsapp"]["kind"] in ("buttons", "list")
    assert result["telegram"]["keyboard"]
    assert "1." in result["numbered"]
    assert "empire_garage_upgrade" in result["actions"]
    assert "empire_licence_renew" in result["actions"]
    assert result["action_args"]["empire_garage_upgrade"] == \
        ["upgrade"]
    assert result["action_args"]["empire_licence_renew"] == \
        ["renew"]


# ── garage upgrade ────────────────────────────────────────────

def test_upgrade_raises_transport_pay_exactly_once(world):
    bought = world.garage_buy(T, "ada", "bus", op_id="b1",
                              now=DAY)
    assert bought["ok"] and bought["fare_bps"] == 1100
    assert bought["licence_until"] == DAY + TERM
    _buttons(bought)
    before = world.transport_ride(T, "bola", op_id="r1",
                                  now=DAY)
    share0 = world.balance(T, "ada")["pending"]
    assert share0 == before["fare"] * 1100 // 10_000

    up = world.garage_upgrade(T, "ada", op_id="u1", now=DAY)
    assert up["ok"] and up["vehicle_level"] == 1
    assert up["cost"] == garage_upgrade_cost("bus", 0)
    assert up["fare_bps"] == vehicle_fare_bps("bus", 1) == 1200
    _buttons(up)
    wallet = world.balance(T, "ada")["wallet"]
    dup = world.garage_upgrade(T, "ada", op_id="u1", now=DAY)
    assert dup["duplicate"] is True
    assert world.balance(T, "ada")["wallet"] == wallet
    assert world.garage_status(T, "ada", now=DAY)[
        "vehicle_level"] == 1

    world.transport_ride(T, "bola", op_id="r2", now=DAY + 3600)
    share1 = world.balance(T, "ada")["pending"] - share0
    assert share1 > 0
    # same fare would pay strictly more at level 1
    assert share1 * 1100 > share0 * 1200 - 1200
    assert world.audit_conservation()["ok"]


def test_upgrade_refusals_move_nothing(world):
    none = world.garage_upgrade(T, "ada", op_id="u0", now=DAY)
    assert not none["ok"] and none["reason"] == "no_vehicle"
    world.garage_buy(T, "ada", "truck", op_id="b1", now=DAY)
    night = world.garage_upgrade(T, "ada", op_id="u1", now=NIGHT)
    assert not night["ok"] and night["reason"] == "closed"
    # drain to a named shortfall
    bal = world.balance(T, "ada")["wallet"]
    world.deposit(T, "ada", bal, to="bank", op_id="d1", now=DAY)
    world.vault_withdraw(T, "ada", "all", op_id="w1", now=DAY)
    poor = EmpireWorld()
    poor.grant(T, "ada", 9_000, op_id="g", now=DAY)
    poor.garage_buy(T, "ada", "okada", op_id="b", now=DAY)
    short = poor.garage_upgrade(T, "ada", op_id="u", now=DAY)
    assert not short["ok"] and short["reason"] == "shortfall"
    assert short["shortfall"] == short["cost"] - 1_000
    assert poor.garage_status(T, "ada", now=DAY)[
        "vehicle_level"] == 0
    # max level
    for i in range(GARAGE_MAX_LEVEL):
        assert world.garage_upgrade(
            T, "ada", op_id=f"up{i}", now=DAY)["ok"]
    top = world.garage_upgrade(T, "ada", op_id="upX", now=DAY)
    assert not top["ok"] and top["reason"] == "max_level"
    assert world.audit_conservation()["ok"]


# ── licence renewal ───────────────────────────────────────────

def test_licence_expiry_pauses_share_renewal_resumes(world):
    world.garage_buy(T, "ada", "bus", op_id="b1", now=DAY)
    world.garage_upgrade(T, "ada", op_id="u1", now=DAY)
    later = DAY + TERM + 3600  # licence lapsed, still daytime
    ride = world.transport_ride(T, "ada", op_id="r1", now=later)
    assert ride["ok"] and ride["licence_paused"] is True
    assert world.balance(T, "ada")["pending"] == 0
    assert "renew" in ride["reply"]

    fee = licence_renewal_fee("bus")
    wallet = world.balance(T, "ada")["wallet"]
    renewed = world.licence_renew(T, "ada", op_id="l1",
                                  now=later)
    assert renewed["ok"] and renewed["was_expired"] is True
    assert renewed["fee"] == fee
    assert renewed["licence_until"] == later + TERM
    _buttons(renewed)
    dup = world.licence_renew(T, "ada", op_id="l1", now=later)
    assert dup["duplicate"] is True
    assert world.balance(T, "ada")["wallet"] == wallet - fee

    world.transport_ride(T, "bola", op_id="r2", now=later)
    assert world.balance(T, "ada")["pending"] > 0
    assert world.audit_conservation()["ok"]


def test_early_renewal_stacks_and_legacy_grandfathered(world):
    world.garage_buy(T, "ada", "keke", op_id="b1", now=DAY)
    early = world.licence_renew(T, "ada", op_id="l1",
                                now=DAY + 86400)
    assert early["licence_until"] == DAY + 2 * TERM
    assert early["was_expired"] is False
    # legacy vehicle with no licence stamp still earns
    member = world._member(world._tenant(T), "bola")
    member["vehicle"] = "okada"
    member["licence_until"] = 0.0
    world.transport_ride(T, "ada", op_id="r1", now=DAY)
    assert world.balance(T, "bola")["pending"] > 0
    status = world.garage_status(T, "bola", now=DAY)
    assert status["licence_valid"] is True
    assert "grandfathered" in status["licence_line"]
    none = world.licence_renew(T, "chidi", op_id="l2", now=DAY)
    assert not none["ok"] and none["reason"] == "no_vehicle"


# ── doors: dispatch verbs, plain words, hub buttons ───────────

def test_garage_dispatch_verbs_and_plain_classify(world):
    assert classify_arena_verb("garage") == \
        "arena_empire_garage"
    assert classify_arena_verb("licence") == \
        "arena_empire_garage"
    card = world.dispatch(T, "ada", "garage", {"args": []},
                          now=DAY)
    assert card["ok"] and "upgrade" in card["reply"]
    world.dispatch(T, "ada", "garage",
                   {"args": ["okada"]}, op_id="b1", now=DAY)
    up = world.dispatch(T, "ada", "empire_garage_upgrade",
                        {}, op_id="u1", now=DAY)
    assert up["ok"] and up["vehicle_level"] == 1
    ren = world.dispatch(T, "ada", "garage",
                         {"args": ["renew"]}, op_id="l1", now=DAY)
    assert ren["ok"] and ren["licence_valid"] is True


@pytest.fixture()
def arena(tmp_path):
    return Arena(data_dir=tmp_path / "arena",
                 economy_dir=tmp_path / "econ")


def _ctx(member="ada", message_id="m1"):
    return ArenaCommandContext(
        platform="whatsapp", chat_id="arena-a", chat_key=T,
        chat_kind="group", sender_id=member,
        message_id=message_id)


def test_hub_garage_buttons_and_plain_words(arena):
    hub = resolve_departments(arena=arena)
    hub.empire.grant(T, "ada", 500_000, op_id="seed", now=DAY)
    bought = handle_arena_command(
        "arena", "empire_garage bus", _ctx(message_id="m1"),
        arena=arena, now=DAY)
    assert bought.ok, bought.reply
    assert "Upgrade garage" in bought.reply
    assert "Renew licence" in bought.reply
    # plain /arena words reach the same leaves
    up = handle_arena_command(
        "arena", "garage upgrade", _ctx(message_id="m2"),
        arena=arena, now=DAY)
    assert up.ok and "level 1" in up.reply
    # redelivery of the same message id charges once
    again = handle_arena_command(
        "arena", "garage upgrade", _ctx(message_id="m2"),
        arena=arena, now=DAY)
    assert hub.empire.garage_status(T, "ada", now=DAY)[
        "vehicle_level"] == 1
    ren = handle_arena_command(
        "arena", "licence renew", _ctx(message_id="m3"),
        arena=arena, now=DAY)
    assert ren.ok and "Licence renewed" in ren.reply
    assert again is not None


# ── Devon Board build door ────────────────────────────────────

def _board_game(arena, tmp_path):
    for member in ("ada", "bola"):
        arena.economy.verify_member(T, member)
        arena.economy.award(T, member, 1000, "fund", ref="t",
                            now=DAY, op_id=f"fund-{member}")
    gid = arena.board_create(T, "ada", now=DAY,
                             op_id="bc")["game_id"]
    arena.board_join(T, "bola", gid, now=DAY, op_id="bj")
    arena.board_start(T, "ada", gid, now=DAY, op_id="bs")
    path = tmp_path / "arena" / safe_group_stem(T) / "arena.json"
    state = json.loads(path.read_text())
    game = state["board_games"][gid]
    game["owners"] = {"1": "ada", "3": "ada"}  # brown set
    path.write_text(json.dumps(state))
    return gid


def test_board_build_door_button_plain_exactly_once(arena,
                                                    tmp_path):
    gid = _board_game(arena, tmp_path)
    # menu button exists and carries the build verb
    actions = {a.id: a for a in
               build_menu("board_menu").actions}
    assert actions["board_build"].command == "arena_board"
    assert actions["board_build"].args == ("build",)
    assert "board_build" in [
        a.id for a in MENUS["board_menu"]["actions"]]
    # plain forms parse onto the same door
    for text in ("board build", "board_build",
                 "arena_board_build Old Kent Road"):
        parsed = parse_command_text(text)
        assert parsed["command"] == "arena_board", text
        assert parsed["args"][0] == "build", text
    assert classify_arena_verb("board_build") == "arena_board"

    # button tap: no street = cheapest buildable (brown, 50)
    tap = dispatch(arena, T, "ada", "arena_board", ["build"],
                   now=DAY, op_id="tap1")
    assert tap["ok"], tap
    assert tap["result"]["houses"] == 1
    assert "Built on" in tap["reply"]
    cash = tap["result"]["cash"]
    dup = dispatch(arena, T, "ada", "arena_board", ["build"],
                   now=DAY, op_id="tap1")
    assert dup["result"].get("duplicate") is True
    state = arena.board_state(T, gid, now=DAY)["game"]
    assert sum(state["houses"].values()) == 1
    assert state["players"]["ada"]["cash"] == cash

    # named street, plain words
    named = dispatch(arena, T, "ada", "board_build",
                     ["Whitechapel Road"], now=DAY, op_id="tap2")
    assert named["ok"] and named["result"]["tile"] == \
        "Whitechapel Road"
    # refusals name the gate
    not_yours = dispatch(arena, T, "bola", "arena_board",
                         ["build"], now=DAY, op_id="tap3")
    assert not not_yours["ok"]
    assert not_yours["result"]["reason"] == "nothing_to_build"
    bad = dispatch(arena, T, "ada", "arena_board",
                   ["build", "Nowhere Lane"], now=DAY,
                   op_id="tap4")
    assert bad["result"]["reason"] == "bad_tile"
    assert "Old Kent Road" in bad["result"]["buildable"]
