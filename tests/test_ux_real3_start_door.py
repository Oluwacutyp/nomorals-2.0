"""ux-real3: Telegram /start front door in every sent shape.

Bare /start was the only menu trigger; /start@BotName (group
command menu) and /start <payload> (deep link) fell into the
/start <platform> hot-start and errored. start_door is the one
generic mechanism dispatch/gate/first-run/grid-clear all ask.
"""
from nomorals.social.chat.control import start_door


def test_bare_start_is_the_door():
    assert start_door("/start") == ("", "")
    assert start_door("  /start  ") == ("", "")


def test_addressed_start_is_the_door():
    assert start_door("/start@Nomorals_bot") == ("nomorals_bot", "")
    assert start_door("/START@Nomorals_bot") == ("nomorals_bot", "")


def test_deep_link_payload_is_the_door():
    assert start_door("/start welcome") == ("", "welcome")
    assert start_door("/start@Nomorals_bot ref-42") == (
        "nomorals_bot", "ref-42")


def test_hot_start_platform_is_not_the_door():
    for platform in ("telegram", "discord", "whatsapp", "local"):
        assert start_door(f"/start {platform}") is None


def test_non_door_shapes():
    assert start_door("/start two words") is None
    assert start_door("/menu") is None
    assert start_door("/startx") is None
    assert start_door("hello") is None
    assert start_door("") is None
    assert start_door(None) is None
