"""Wave-50 naming: Devon domain names, hidden legacy aliases.

Canonical: rich_list / land_card / latency / board modules,
arena_rich_list + arena_board* commands.  Pre-rename spellings
resolve to the same leaves but never appear in catalogs, help,
menus, or public command lists (docs/WAVE50_NAMING.md).
"""
import importlib

from nomorals.arena import rich_list
from nomorals.arena.binding import (ALL_ARENA_KINDS,
                                    classify_arena_verb,
                                    is_arena_kind)
from nomorals.arena.commands import catalog_entries, resolve_command
from nomorals.arena.config import resolve_config, validate_patch
from nomorals.arena.departments import (DEPARTMENT_ACTIONS,
                                        DEPARTMENT_KINDS,
                                        resolve_department_command)
from nomorals.arena.engine import quest_events_for
from nomorals.arena.menus import MENUS, build_menu, parse_reply
from nomorals.social.chat.control import (ARENA_ALL_COMMANDS,
                                          LEGACY_COMMAND_ALIASES,
                                          parse_control)


def test_canonical_modules_and_hidden_import_aliases():
    assert importlib.import_module(
        "nomorals.arena.wave47_forbes") is rich_list
    assert importlib.import_module(
        "nomorals.arena.wave47_land_card").__name__ == \
        "nomorals.arena.land_card"
    assert importlib.import_module(
        "nomorals.core.wave48_latency").__name__ == \
        "nomorals.core.latency"
    assert importlib.import_module(
        "nomorals.arena.monopoly").__name__ == \
        "nomorals.arena.board"
    # PEP 562 name aliases point at the same objects
    assert rich_list.ForbesError is rich_list.RichListError
    assert rich_list.build_forbes_packet is \
        rich_list.build_rich_list_packet


def test_old_commands_resolve_new_names_catalogued():
    for old, new in (("arena_forbes", "arena_rich_list"),
                     ("arena_monopoly", "arena_board"),
                     ("arena_monopoly_join", "arena_board_join"),
                     ("arena_monopoly_roll", "arena_board_roll"),
                     ("arena_monopoly_buy", "arena_board_buy")):
        assert LEGACY_COMMAND_ALIASES[old] == new
        assert parse_control(f"/{old}").kind == new
        assert is_arena_kind(old)
        assert old not in ARENA_ALL_COMMANDS
        assert old not in ALL_ARENA_KINDS
        assert new in ARENA_ALL_COMMANDS
    assert "arena_rich_list" in DEPARTMENT_KINDS
    assert resolve_department_command("forbes")["name"] == \
        "arena_rich_list"
    assert resolve_department_command("richlist")["name"] == \
        "arena_rich_list"
    assert classify_arena_verb("forbes") == "arena_rich_list"
    assert classify_arena_verb("rich_list") == "arena_rich_list"
    assert classify_arena_verb("monopoly") == "arena_board"
    assert classify_arena_verb("board") == "arena_board"
    assert classify_arena_verb("board_roll") == "arena_board_roll"
    assert resolve_command("arena_monopoly_roll")["name"] == \
        "arena_board_roll"
    names = {e["name"] for e in catalog_entries()}
    assert "arena_board" in names
    assert not any("monopoly" in n or "forbes" in n for n in names)
    assert not any("monopoly" in str(m) or "forbes" in str(m).lower()
                   for m in MENUS.values())


def test_legacy_buttons_menus_and_payloads():
    menu = build_menu("monopoly_menu")  # delivered-menu id
    assert menu.id == "board_menu"
    assert parse_reply("arena:mono_roll", menu) == "board_roll"
    assert parse_reply("ix:tok:mono_buy", menu) == "board_buy"
    assert DEPARTMENT_ACTIONS["forbes"] == \
        DEPARTMENT_ACTIONS["rich_list"]
    assert rich_list.parse_rich_list_reply(
        "arena:forbes_dice") == "rich_list_dice"
    packet = rich_list.build_rich_list_packet(
        {"forbes": [{"display_name": "Ada", "net_worth": 5}]},
        now=0)
    assert packet["kind"] == "arena_rich_list_card"
    assert "RICH LIST" in packet["svg"]
    assert "Forbes" not in packet["svg"] + packet["caption"]


def test_legacy_config_and_quest_events():
    cfg = resolve_config({"monopoly": {"entry_fee": 7}})
    assert cfg["board"]["entry_fee"] == 7
    assert "monopoly" not in cfg
    assert validate_patch(
        {"monopoly": {"entry_fee": 9}})["board"]["entry_fee"] == 9
    events = quest_events_for(
        "arena_monopoly_roll", "ada", {"ok": True})
    assert events and events[0]["command"] == "arena_board_roll"
    assert events[0]["event"] == "board"
