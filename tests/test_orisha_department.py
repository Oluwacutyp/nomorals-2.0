"""Orisha department: Yoruba tradition living in Devon.

Owner law 2027-01-01: Yoruba gods/incantations belong in his
products. Peace carries the game form; Devon carries the living
form — twelve Orisha, ose cycle, oriki/ofo/ifa/ase/egun doors,
Ko Yoruba tutor, patron bond, per-user state.
"""

from __future__ import annotations

import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from nomorals.social.chat import control  # noqa: E402
from nomorals.wisdom.orisha import ORISHA, OrishaStore, find_orisha, render_orisha, todays_orisha  # noqa: E402


def _store(tmp_path):
    return OrishaStore(tmp_path / "orisha.json")


def test_twelve_orisha_each_with_door():
    assert len(ORISHA) == 12
    keys = {o.key for o in ORISHA}
    assert {"eshu", "ogun", "shango", "obatala", "osun", "oya",
            "yemoja", "orunmila", "osanyin", "oshosi", "olokun",
            "egun"} == keys
    for o in ORISHA:
        assert o.door.startswith("/"), o.key
        assert o.praise and o.teaching and o.greeting


def test_aliases_and_cards(tmp_path):
    assert find_orisha("sango").key == "shango"
    assert find_orisha("ifa").key == "orunmila"
    card = render_orisha("shango", store=_store(tmp_path))
    assert "Ṣàngó" in card and "thunder" in card
    assert "Door in Devon:" in card


def test_ose_cycle_rotates(tmp_path):
    days = [todays_orisha(date(2027, 1, 1) + timedelta(days=i)).key
            for i in range(4)]
    assert days == ["ogun", "shango", "obatala", "orunmila"]
    home = render_orisha("", store=_store(tmp_path),
                         today=date(2027, 1, 2))
    assert "Ọjọ́ Ṣàngó" in home and "twelve" in home


def test_doors_resolve_public():
    for door, tail in [("/oriki ogun", "oriki ogun"),
                       ("/ifa", "ifa"), ("/ase", "ase"),
                       ("/egun", "egun"), ("/koyoruba", "koyoruba"),
                       ("/ofo shango", "ofo shango")]:
        parsed = control.parse_control(door)
        assert (parsed.kind, parsed.tail) == ("orisha", tail), door
        assert control.command_scope(door[1:].split()[0]) == "public"
    assert "orisha" in control.CONTROL_COMMANDS
    assert "orisha" in control.PUBLIC_COMMANDS
    assert control.LIST_ONELINERS["orisha"]
    assert control.COMMAND_DETAILS["orisha"]["example"] == \
        "/orisha shango"


def test_patron_journal_egun_tutor_state(tmp_path):
    store = _store(tmp_path)
    out = render_orisha("bond shango", user="u1", store=store)
    assert "Bonded" in out and store.patron("u1") == "shango"
    # state survives a fresh store (real persistence)
    assert _store(tmp_path).patron("u1") == "shango"
    assert "No patron" not in render_orisha(
        "", user="u1", store=store)
    render_orisha("ifa journal dream of the river", user="u1",
                  store=store)
    assert "dream of the river" in render_orisha(
        "ifa journal", user="u1", store=store)
    assert "remembered" in render_orisha(
        "egun add Grandma", user="u1", store=store)
    assert "already" in render_orisha(
        "egun add Grandma", user="u1", store=store)
    assert "Grandma" in render_orisha("egun", user="u1", store=store)
    first = render_orisha("koyoruba", user="u1", store=store)
    second = render_orisha("koyoruba", user="u1", store=store)
    assert "lesson 1" in first and "lesson 2" in second
    # other users do not inherit state
    assert _store(tmp_path).patron("u2") == ""


def test_ofo_teaches_form_not_scripture(tmp_path):
    out = render_orisha("ofo shango", store=_store(tmp_path))
    assert "not scripture" in out and "àṣẹ" in out.lower()
    ifa = render_orisha("ifa", store=_store(tmp_path))
    assert "256" in ifa and "never fabricated" in ifa


def test_unknown_door_teaches(tmp_path):
    out = render_orisha("zeus", store=_store(tmp_path))
    assert "twelve" in out and "/koyoruba" in out


def test_corrupt_store_degrades_named(tmp_path):
    path = tmp_path / "orisha.json"
    path.write_text("{broken", encoding="utf-8")
    store = OrishaStore(path)
    assert store.recovered
    assert "note:" in render_orisha("", store=store)
