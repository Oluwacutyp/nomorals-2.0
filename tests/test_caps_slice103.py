"""Caps sweep slice 103: ``nomorals.games.games.ambitious`` imported
``upgrade_max`` from ``nomorals.limits`` — a module that does not exist.

``nomorals/games/games/ambitious.py:302`` read::

    from ...limits import upgrade_max as _upgrade_max

From ``nomorals.games.games`` that resolves to ``nomorals.limits``,
so every upgrade attempt raised ``ModuleNotFoundError`` at runtime
(the engine caught it and answered "world errored on that move").
The name lives in ``nomorals/games/limits.py`` (default 3, 0 =
uncapped, ``NM_GAMES_UPGRADE_MAX``), so the import is re-pointed to
``..limits`` — the same path the neighbouring ``..limits`` import at
``ambitious.py:1612`` (``arena_house_power_cap``) already uses, and
the path every other ``nomorals/games/games/*`` module uses for
games-local limits.

Re-pointing the import exposed a second defect in the same path:
``on_move`` did ``if level >= cap:`` where ``cap`` is ``None`` when
the knob is 0 (uncapped), so an uncapped upgrade raised ``TypeError``
instead of upgrading. The ``_apply_effect`` path (``upgrade:`` quest
effects) already handled ``None``; the move path now does too
(``cap is not None and level >= cap``).

These tests pin the re-pointed behaviour end to end: the default cap
(3), a custom cap (5), engineering raising it to 5, and 0 meaning
uncapped through the real ``upgrade <name>`` move — all of which
failed on base with ``ModuleNotFoundError: No module named
'nomorals.limits'`` (the 0 leg would additionally have raised
``TypeError`` had the import alone been fixed).
"""

from __future__ import annotations

from nomorals.games.games.ambitious import WorldGame
from tests.test_world_prosperity import ADA, make_engine


def _room(**state):
    base = {"tech": []}
    base.update(state)
    return type("R", (), {"state": base})()


def test_slice103_upgrade_cap_reads_games_limits(monkeypatch):
    """_upgrade_cap resolves through nomorals.games.limits, live."""
    monkeypatch.delenv("NM_GAMES_UPGRADE_MAX", raising=False)
    assert WorldGame()._upgrade_cap(_room()) == 3
    monkeypatch.setenv("NM_GAMES_UPGRADE_MAX", "5")
    assert WorldGame()._upgrade_cap(_room()) == 5
    monkeypatch.setenv("NM_GAMES_UPGRADE_MAX", "0")
    assert WorldGame()._upgrade_cap(_room()) is None
    # engineering raises the cap to 5 regardless of the knob
    monkeypatch.setenv("NM_GAMES_UPGRADE_MAX", "2")
    assert WorldGame()._upgrade_cap(_room(tech=["engineering"])) == 5


def test_slice103_upgrade_path_respects_custom_cap(monkeypatch):
    """NM_GAMES_UPGRADE_MAX=5 caps the real upgrade move at 5."""
    monkeypatch.setenv("NM_GAMES_UPGRADE_MAX", "5")
    engine, _sent = make_engine()
    try:
        engine.start("telegram:1", "world", ADA)
        room = engine.live("telegram:1")
        s = room.state
        s["gold"], s["tools"], s["food"] = 50000, 500, 5000
        engine.move("telegram:1", "build farm", ADA)
        for _ in range(5):
            engine.move("telegram:1", "upgrade farm", ADA)
        assert s["upgrades"]["farm"] == 5
        out = engine.move("telegram:1", "upgrade farm", ADA)
        assert any("max level (5)" in m for m in out)
        assert s["upgrades"]["farm"] == 5
    finally:
        engine.shutdown()


def test_slice103_upgrade_path_uncapped_with_zero(monkeypatch):
    """NM_GAMES_UPGRADE_MAX=0 means unlimited: farm sails past 3."""
    monkeypatch.setenv("NM_GAMES_UPGRADE_MAX", "0")
    engine, _sent = make_engine()
    try:
        engine.start("telegram:1", "world", ADA)
        room = engine.live("telegram:1")
        s = room.state
        s["gold"], s["tools"], s["food"] = 50000, 500, 5000
        engine.move("telegram:1", "build farm", ADA)
        for _ in range(6):
            out = engine.move("telegram:1", "upgrade farm", ADA)
            assert not any("errored on that move" in m for m in out), out
        assert s["upgrades"]["farm"] == 6
    finally:
        engine.shutdown()
