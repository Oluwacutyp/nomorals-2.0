"""Focus 6 — the /desk name collision + Golden Swing docs wiring.

/desk is the betting desk; Golden Swing lives at /trade (trading) and
/markets (analysis). These tests pin that a Golden Swing user typing
/desk is no longer stranded: the bare card disambiguates, /desk trade
lands on the trading desk, unambiguous /trade verbs route there, and
an unknown verb points at /trade. The betting desk loses no verb:
/desk status and /desk signals keep their betting meaning.

No network, no broker, no real money anywhere: the trading verbs are
asserted at the routing boundary (the trading card / the trading
desk's own failure), and the betting desk runs against a temp dir
(NOMORALS_BETDESK_DIR).
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.agents.partner.runtime_games import RuntimeGamesMixin
from nomorals.social.chat.control import (
    COMMAND_DETAILS,
    CONTROL_COMMANDS,
    LIST_ONELINERS,
)


def _mixin(tmp_path: Path) -> RuntimeGamesMixin:
    """A bare RuntimeGamesMixin with a stub context (no runtime boot)."""
    mixin = object.__new__(RuntimeGamesMixin)
    mixin.context = SimpleNamespace(
        settings=SimpleNamespace(home_path=tmp_path))
    return mixin


@pytest.fixture(autouse=True)
def _betdesk_tmp(tmp_path, monkeypatch):
    monkeypatch.setenv("NOMORALS_BETDESK_DIR", str(tmp_path / "betdesk"))


# ── Disambiguation ────────────────────────────────────────────────────

def test_bare_desk_names_both_desks(tmp_path):
    out = _mixin(tmp_path)._control_desk("", "test:1")
    assert "betting desk" in out
    assert "/trade" in out
    assert "/markets" in out
    assert "/desk trade" in out
    # ... and still carries the betting usage below the pointer.
    assert "/desk status" in out
    assert "/desk signals" in out


def test_desk_help_disambiguates_too(tmp_path):
    out = _mixin(tmp_path)._control_desk("help", "test:1")
    assert "/trade" in out
    assert "betting desk" in out


def test_unknown_desk_verb_points_at_trade(tmp_path):
    out = _mixin(tmp_path)._control_desk("nosuchverb", "test:1")
    assert "unknown /desk verb 'nosuchverb'" in out
    assert "/trade" in out
    assert "/desk trade" in out


# ── Alias + verb routing ──────────────────────────────────────────────

def test_desk_trade_lands_on_trading_card(tmp_path):
    """`/desk trade` == `/trade`: the trading usage card, not betting."""
    out = _mixin(tmp_path)._control_desk("trade", "test:1")
    assert "/trade open" in out
    assert "/trade status" in out
    assert "betting desk" not in out


def test_desk_trade_with_rest_routes_tail(tmp_path):
    """`/desk trade status` reaches the trading desk's status verb."""
    out = _mixin(tmp_path)._control_desk("trade status", "test:1")
    # Trading status, not the betting desk's: the TA status card (or
    # the trading desk's own failure naming /trade status).
    assert "TA status" in out or "mode:" in out or "/trade status" in out
    assert "unknown /desk verb" not in out


def test_desk_trading_verbs_route_to_trade(tmp_path):
    """Unambiguous /trade verbs leave the betting desk.

    With no vault the desk cannot be reached, so the reply is the
    trading desk's own failure — which is the proof it got there:
    the betting desk would have answered "unknown /desk verb".
    Once Focus 1/4 land, /desk mode and /desk supervision answer
    with the real mode/supervision cards instead — those are the
    same proof, from the trading side.
    """
    for tail in ("positions", "stats", "mode", "supervision", "policy"):
        out = _mixin(tmp_path)._control_desk(tail, "test:1")
        assert "unknown /desk verb" not in out, tail
        assert ("couldn't reach the trading desk" in out
                or "trading" in out.lower()
                or "/trade" in out
                or "goldenswing supervision" in out.lower()
                or "trading mode" in out.lower()), tail


def test_desk_golden_alias_routes(tmp_path):
    out = _mixin(tmp_path)._control_desk("golden", "test:1")
    assert "/trade open" in out


# ── Betting desk keeps its verbs ──────────────────────────────────────

def test_desk_status_is_still_betting(tmp_path):
    """/desk status keeps its betting meaning (shared word, no steal)."""
    out = _mixin(tmp_path)._control_desk("status", "test:1")
    assert "betting" in out.lower() or "desk" in out.lower()
    assert "TA status" not in out


def test_desk_signals_is_still_betting(tmp_path):
    out = _mixin(tmp_path)._control_desk("signals", "test:1")
    assert "unknown /desk verb" not in out
    assert "no callable signals" in out or "signal call" in out


# ── Registry / help wiring ────────────────────────────────────────────

def test_desk_registered_and_help_points_at_trade():
    assert "desk" in CONTROL_COMMANDS
    assert "desk" not in _public_commands()
    detail = COMMAND_DETAILS["desk"]
    assert "/trade" in detail["what"]
    assert "/desk trade" in detail["usage"]
    assert "/trade" in detail["related"]
    assert "/trade" in LIST_ONELINERS["desk"]
    assert LIST_ONELINERS["trade"].startswith("Golden Swing")


def _public_commands():
    from nomorals.social.chat.control import PUBLIC_COMMANDS

    return PUBLIC_COMMANDS
