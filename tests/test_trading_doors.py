"""Trading-desk doors: /crypto /forex /goldprice /portfolio.

Devon had the organs (/fx rates, /trade positions) with no
doors under the words people type — the same buried-capability
shape the owner called out on Peace. Doors resolve onto the
existing departments; scope is the department's own.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from nomorals.social.chat import control  # noqa: E402


def test_crypto_door():
    parsed = control.parse_control("/crypto")
    assert (parsed.kind, parsed.tail) == ("fx", "BTC USD")
    parsed = control.parse_control("/crypto bitcoin NGN")
    assert (parsed.kind, parsed.tail) == ("fx", "BTC NGN")
    parsed = control.parse_control("/crypto sol")
    assert (parsed.kind, parsed.tail) == ("fx", "SOL USD")


def test_forex_and_gold_doors():
    parsed = control.parse_control("/forex")
    assert (parsed.kind, parsed.tail) == ("fx", "USD NGN")
    parsed = control.parse_control("/forex 100 EUR NGN")
    assert (parsed.kind, parsed.tail) == ("fx", "100 EUR NGN")
    for door in ("/goldprice", "/xauusd"):
        parsed = control.parse_control(door)
        assert (parsed.kind, parsed.tail) == ("fx", "XAU USD")


def test_portfolio_door_owner_scope():
    parsed = control.parse_control("/portfolio")
    assert (parsed.kind, parsed.tail) == ("trade", "positions")
    assert control.command_scope("portfolio") == "personal"
    assert not control.caller_may_run("portfolio",
                                      is_owner=False)
    assert control.command_scope("crypto") == "public"
    for door in ("crypto", "forex", "goldprice", "xauusd",
                 "portfolio"):
        assert door in control.PEER_ALIAS_COMMANDS
        assert door not in control.CONTROL_COMMANDS
