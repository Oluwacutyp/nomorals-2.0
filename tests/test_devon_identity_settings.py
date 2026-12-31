"""devon-identity1: name<->platform-id unification in settings.

Broken: organ keyed on canonical display name only — two people
sharing a name shared a record; a rename orphaned choices;
same person on Telegram/WhatsApp had two records.
Fixed: strong-id canonical (person > platform:id > name),
alias table, legacy adoption, collision never merges.
"""
import json
import tempfile
from pathlib import Path

from nomorals.tools.devon_settings import (
    identity_aliases, identity_key, read_settings,
    reset_settings, settings_door, write_setting)


def _store():
    return str(Path(tempfile.mkdtemp()) / "devon-settings.json")


def test_alias_ordering_and_legacy_string():
    assert identity_aliases("Anu") == ["name:anu"]
    d = {"person_id": "P1", "platform": "Telegram",
         "platform_id": "111", "sender_alt_id": "999",
         "name": "Anu James"}
    assert identity_aliases(d) == [
        "person:p1", "telegram:111", "telegram:999",
        "name:anu james"]
    assert identity_key(d) == "person:p1"
    assert identity_aliases({}) == []
    assert identity_aliases(None) == []


def test_legacy_name_adopted_by_first_strong_id():
    store = _store()
    write_setting("Anu", "buttons", False,
                  settings_store_path=store)
    tg = {"platform": "telegram", "platform_id": "111",
          "name": "Anu"}
    _cur, explicit = read_settings(tg, settings_store_path=store)
    assert explicit == {"ux_buttons": False}
    data = json.loads(Path(store).read_text())
    assert "telegram:111" in data["users"]
    assert "anu" not in data["users"]


def test_same_name_different_platform_id_never_collides():
    store = _store()
    a = {"platform": "telegram", "platform_id": "111",
         "name": "Anu"}
    b = {"platform": "telegram", "platform_id": "222",
         "name": "Anu"}
    write_setting(a, "buttons", False, settings_store_path=store)
    _c, eb = read_settings(b, settings_store_path=store)
    assert eb == {}
    write_setting(b, "buttons", True, settings_store_path=store)
    assert read_settings(a, settings_store_path=store)[1] == {
        "ux_buttons": False}
    assert read_settings(b, settings_store_path=store)[1] == {
        "ux_buttons": True}


def test_rename_same_platform_id_keeps_record():
    store = _store()
    write_setting({"platform": "whatsapp",
                   "platform_id": "234", "name": "Anu"},
                  "brief", False, settings_store_path=store)
    renamed = {"platform": "whatsapp", "platform_id": "234",
               "name": "Anu James"}
    assert read_settings(renamed,
                         settings_store_path=store)[1] == {
        "daily_brief": False}
    # New name alone resolves through the alias table too.
    assert read_settings("Anu James",
                         settings_store_path=store)[1] == {
        "daily_brief": False}


def test_person_id_merges_cross_platform_records():
    store = _store()
    tg = {"platform": "telegram", "platform_id": "111",
          "name": "Anu"}
    wa = {"platform": "whatsapp", "platform_id": "234",
          "name": "Anu J"}
    write_setting(tg, "buttons", False, settings_store_path=store)
    write_setting(wa, "quote", False, settings_store_path=store)
    both = dict(tg, person_id="p1")
    _c, explicit = read_settings(both, settings_store_path=store)
    assert explicit == {"ux_buttons": False}
    both_wa = dict(wa, person_id="p1")
    _c, explicit = read_settings(both_wa,
                                 settings_store_path=store)
    assert explicit == {"ux_buttons": False,
                        "quote_context": False}
    # Either platform alone now sees the unified record.
    assert read_settings(tg, settings_store_path=store)[1] == {
        "ux_buttons": False, "quote_context": False}
    assert read_settings("Anu", settings_store_path=store)[1] == {
        "ux_buttons": False, "quote_context": False}


def test_door_and_reset_with_descriptor():
    store = _store()
    who = {"platform": "telegram", "platform_id": "111",
           "name": "Anu"}
    out = settings_door(who, "buttons off",
                        settings_store_path=store)
    assert "ux_buttons) is now off" in out
    reset_settings(who, settings_store_path=store)
    assert read_settings(who, settings_store_path=store)[1] == {}
    out = settings_door({}, "", settings_store_path=store)
    assert "won't guess" in out
