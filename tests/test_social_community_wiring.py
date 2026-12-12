"""Coordinator wiring: growth surface cycle, directory, commands."""
import time

from nomorals.community.group_growth import make_referral_code
from nomorals.social.chat.group_surface import default_surface


def _surface(tmp_path):
    surface = default_surface(str(tmp_path))
    key = "telegram-bot:-1001"
    surface.store.group(key)
    surface.update_settings(
        key, growth={**surface.growth_settings(key),
                     "visibility": "public",
                     "referral_vest_days": 0})
    surface.store.group(key)["settings"]["system_claim"] = {
        "designated": True, "bot_admin": True}
    surface.record_join(key, "inviter", name="Inv")
    surface.record_join(key, "invitee", name="New")
    surface.economy.verify_member(key, "inviter")
    surface.economy.verify_member(key, "invitee")
    return surface, key


def test_referral_vests_and_pays(tmp_path):
    surface, key = _surface(tmp_path)
    code = make_referral_code(key, "inviter")
    assert surface.claim_referral_code(key, "invitee", code)
    # first attribution wins
    assert surface.claim_referral_code(key, "invitee", code) is None
    surface.economy.record_activity(key, "invitee", "message")
    notices = surface.growth_cycle(key, now=time.time() + 10)
    assert any("referral vested" in n for n in notices)
    assert surface.economy.balance(key, "inviter") == 25
    # idempotent: a second cycle pays nothing more
    surface.growth_cycle(key, now=time.time() + 20)
    assert surface.economy.balance(key, "inviter") == 25


def test_directory_only_claimed_public(tmp_path):
    surface, key = _surface(tmp_path)
    entries = surface.directory_entries()
    assert [e["key"] for e in entries] == [key]
    surface.update_settings(
        key, growth={**surface.growth_settings(key),
                     "visibility": "private"})
    assert surface.directory_entries() == []


def test_welcome_chain_view(tmp_path):
    surface, key = _surface(tmp_path)
    surface.economy.record_activity(key, "invitee", "message")
    chain = surface.welcome_chain_view(key, "invitee")
    assert chain[0]["id"] == "say_hello"
    assert chain[0]["claimable"] is True
    assert chain[1]["locked"] is False  # first complete unlocks


def test_growth_commands_registered():
    from nomorals.social.chat import control
    for verb in ("welcomequests", "referral", "directory",
                 "motw", "addbot", "modsync"):
        assert verb in control.PUBLIC_COMMANDS or \
            verb in getattr(control, "COMMANDS", {}), verb
