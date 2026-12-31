"""fix95: start_door grid-clear/first-run addressee check.

Dispatch already refused /start@OtherBot, but the grid-clear
and first-run sites asked only start_door(...) is not None, so
another bot's /start burned the once-per-chat grid-clear and
first-run marks. start_door_for is the one addressee-aware
ask every site uses: bare/deep-link always ours, addressed
only when the addressee is a known surface username (unknown
owners = unproven, handle as before, matching dispatch).
"""
from nomorals.social.chat.control import start_door, start_door_for

OWNERS = {"nomorals_bot": "telegram-bot"}

def test_bare_and_deep_link_are_ours():
    assert start_door_for("/start", OWNERS) == ("", "")
    assert start_door_for("/start welcome", OWNERS) == ("", "welcome")

def test_addressed_to_us_is_ours():
    assert start_door_for("/start@Nomorals_bot", OWNERS) == (
        "nomorals_bot", "")
    assert start_door_for("/start@nomorals_bot ref-42", OWNERS) == (
        "nomorals_bot", "ref-42")

def test_addressed_to_other_bot_is_not_ours():
    assert start_door("/start@OtherBot") is not None
    assert start_door_for("/start@OtherBot", OWNERS) is None
    assert start_door_for("/start@OtherBot ref-42", OWNERS) is None

def test_unknown_owners_unproven_handle_as_before():
    assert start_door_for("/start@OtherBot", {}) == ("otherbot", "")
    assert start_door_for("/start@OtherBot", None) == ("otherbot", "")

def test_non_door_stays_none():
    assert start_door_for("/start telegram", OWNERS) is None
    assert start_door_for("/menu", OWNERS) is None
    assert start_door_for(None, OWNERS) is None
