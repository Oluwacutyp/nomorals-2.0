"""ux-settings1: /settings door over the unified organ.

The organ existed (devon_settings, have-all defaults, aliases,
shared store) with no user door: no /settings kind, settings
fragmented across owner-only grammars. Now list/toggle/reset
in plain words, per-person, public, group reply private.
"""
import tempfile
from pathlib import Path

from nomorals.social.chat.control import (
    COMMAND_DETAILS, CONTROL_COMMANDS, EPHEMERAL_GROUP_KINDS,
    PUBLIC_COMMANDS, caller_may_run, command_scope,
    private_reply_required)
from nomorals.tools.devon_settings import (
    read_settings, settings_door)


def _store():
    return str(Path(tempfile.mkdtemp()) / "devon-settings.json")


def test_registered_public_private_reply():
    assert "settings" in CONTROL_COMMANDS
    assert "settings" in PUBLIC_COMMANDS
    assert "settings" in COMMAND_DETAILS
    assert command_scope("settings") == "public"
    assert caller_may_run("settings", is_owner=False)
    assert "settings" in EPHEMERAL_GROUP_KINDS
    assert private_reply_required("settings")


def test_list_shows_defaults_and_usage():
    out = settings_door("Anu", "", settings_store_path=_store())
    assert "ux_buttons" in out and "daily_brief" in out
    assert "/settings <name> on|off" in out
    assert "/gsettings" in out


def test_toggle_alias_persists_own_record_only():
    store = _store()
    out = settings_door("Anu", "buttons off",
                        settings_store_path=store)
    assert "ux_buttons) is now off" in out
    current, explicit = read_settings(
        "anu", settings_store_path=store)
    assert current["ux_buttons"] is False
    assert explicit == {"ux_buttons": False}
    other, _ = read_settings("Bello",
                             settings_store_path=store)
    assert all(other.values())


def test_plain_words_and_single_show():
    store = _store()
    settings_door("Anu", "turn off brief",
                  settings_store_path=store)
    out = settings_door("Anu", "daily_brief",
                        settings_store_path=store)
    assert "is off" in out and "your choice" in out


def test_reset_all_and_one():
    store = _store()
    settings_door("Anu", "economy off",
                  settings_store_path=store)
    out = settings_door("Anu", "reset economy",
                        settings_store_path=store)
    assert "back to its default (on)" in out
    settings_door("Anu", "economy off",
                  settings_store_path=store)
    settings_door("Anu", "reset", settings_store_path=store)
    current, explicit = read_settings(
        "Anu", settings_store_path=store)
    assert all(current.values()) and explicit == {}


def test_unknown_writes_nothing():
    store = _store()
    out = settings_door("Anu", "nonsense off",
                        settings_store_path=store)
    assert "didn't change anything" in out
    out = settings_door("Anu", "economy sideways",
                        settings_store_path=store)
    assert "didn't change anything" in out
    current, explicit = read_settings(
        "Anu", settings_store_path=store)
    assert all(current.values()) and explicit == {}


def test_no_identity_refuses():
    out = settings_door("", "economy off",
                        settings_store_path=_store())
    assert "won't guess" in out
