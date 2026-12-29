"""Chatbot semantics + next peer audit doors.

Audit on fcfa0296 (after antimedia/autodl/joinreq/nextgaps/
peergaps2/prefixecho sibling batches): ``chatbot`` had no door
and no semantics — Devon in a group spoke only when addressed
(name/mention/reply/owner). Peer bots' ``.chatbot on`` means
conversational mode in that room. That is now a per-group
setting (default OFF, listen-first preserved), flipped by
admins through /gsettings chatbot or the chatbot/autoreply
peer doors, and consulted by the brain's group-speech gate.

The rest of the batch is peer words resolving onto departments
that already own them (welcome/goodbye templates included).
ai/gpt/chatgpt and tagadmins stay absent: plain conversation
is the AI door (/think is owner-scoped), and tagall tags
everyone, not admins only — doors onto wrong semantics are
fakes.
"""
from __future__ import annotations

import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from nomorals.social.chat import control  # noqa: E402

GROUP = "whatsapp:120363000000000000@g.us"


def _surface(tmp_path):
    from nomorals.social.chat.group_surface import (
        GroupStore, GroupSurface)
    store = GroupStore(path=tmp_path / "groups.json").load()
    return GroupSurface(store)


def test_chatbot_door_resolves_to_group_setting():
    for text, tail in (("/chatbot", "chatbot"),
                       ("/chatbot on", "chatbot on"),
                       ("/chatbot off", "chatbot off"),
                       ("/autoreply on", "chatbot on")):
        cmd = control.parse_control(text)
        assert cmd is not None and cmd.kind == "gsettings", text
        assert cmd.tail == tail, text
    for name in ("chatbot", "autoreply"):
        assert name in control.PEER_ALIAS_COMMANDS
        assert name not in control.CONTROL_COMMANDS  # hidden


def test_chatbot_setting_default_off_and_admin_verb(tmp_path):
    surface = _surface(tmp_path)
    assert surface.chatbot_enabled(GROUP) is False
    # Peeked read created no tenant state.
    assert GROUP not in surface.store.data
    bare = surface.apply_setting_verb(GROUP, "chatbot", "")
    assert bare["ok"] and bare["value"] is False
    assert "off" in bare["reply"]
    on = surface.apply_setting_verb(GROUP, "chatbot", "on",
                                    by="admin1")
    assert on["ok"] and on["value"] is True
    assert surface.chatbot_enabled(GROUP) is True
    # Tenant law: another room is untouched.
    assert surface.chatbot_enabled(
        "whatsapp:120363999999999999@g.us") is False
    garbage = surface.apply_setting_verb(GROUP, "chatbot",
                                         "maybe")
    assert garbage["ok"] is False
    assert surface.chatbot_enabled(GROUP) is True  # unchanged
    off = surface.apply_setting_verb(GROUP, "chatbot", "off")
    assert off["ok"] and surface.chatbot_enabled(GROUP) is False


def test_chatbot_setting_persists(tmp_path):
    surface = _surface(tmp_path)
    surface.apply_setting_verb(GROUP, "chatbot", "on")
    again = _surface(tmp_path)
    assert again.chatbot_enabled(GROUP) is True


def _brain(hook):
    from nomorals.agents.partner.brain import PartnerBrain
    brain = PartnerBrain.__new__(PartnerBrain)
    brain.persona = SimpleNamespace(name="Devon", nickname="")
    brain.settings = SimpleNamespace(
        partner=SimpleNamespace(owner_sender_ids=""))
    brain.chatbot_hook = hook
    return brain


def _group_msg(text):
    from nomorals.social.chat.base import (
        ChatKind, ChatMessage, ChatRef)
    chat = ChatRef(platform="whatsapp",
                   chat_id="120363000000000000@g.us",
                   kind=ChatKind.GROUP)
    return ChatMessage(chat=chat, incoming=True, text=text,
                       sender="ada", sender_id="2348011111111")


def test_brain_speaks_on_plain_text_only_when_chatbot_on():
    msg = _group_msg("anyone up for lunch?")
    assert _brain(None).should_speak_in_group(msg) is False
    assert _brain(lambda key: False).should_speak_in_group(
        msg) is False
    seen = []
    brain = _brain(lambda key: seen.append(key) or True)
    assert brain.should_speak_in_group(msg) is True
    assert seen == [msg.chat.key]
    # Media-only arrival: no text, chatbot never triggers.
    assert _brain(lambda key: True).should_speak_in_group(
        _group_msg("   ")) is False
    # Broken hook fails back to listen-first, never chatter.
    def boom(key):
        raise RuntimeError("store down")
    assert _brain(boom).should_speak_in_group(msg) is False
    # Addressed still speaks with chatbot off (unchanged law).
    assert _brain(None).should_speak_in_group(
        _group_msg("Devon, thoughts?")) is True


def test_welcome_goodbye_template_verbs(tmp_path):
    surface = _surface(tmp_path)
    set_w = surface.apply_setting_verb(
        GROUP, "welcome", "Welcome {member} to {group}!")
    assert set_w["ok"]
    settings = surface.store.settings(GROUP)
    assert settings["welcome_enabled"] is True
    assert settings["welcome_text"] == \
        "Welcome {member} to {group}!"
    bare = surface.apply_setting_verb(GROUP, "welcome", "")
    assert "on" in bare["reply"]
    cleared = surface.apply_setting_verb(GROUP, "welcome",
                                         "clear")
    assert cleared["ok"]
    assert surface.store.settings(GROUP)["welcome_text"] == ""
    for text, tail in (("/welcome on", "welcome on"),
                       ("/setwelcome hi there",
                        "welcome hi there"),
                       ("/goodbye off", "goodbye off"),
                       ("/setgoodbye bye {member}",
                        "goodbye bye {member}")):
        cmd = control.parse_control(text)
        assert (cmd.kind, cmd.tail) == ("gsettings", tail), text


def test_peer_audit_doors_resolve_onto_departments():
    cases = {
        "/bc hello all": ("broadcast", "hello all"),
        "/q": ("quote", ""),
        "/s": ("sticker", ""),
        "/bgremove": ("removebg", ""),
        "/tr hello": ("translate", "hello"),
        "/qrcode https://example.com":
            ("qr", "https://example.com"),
        "/song some track": ("play", "some track"),
        "/dl https://example.com/v":
            ("download", "https://example.com/v"),
        "/everyone meeting now": ("tagall", "meeting now"),
        "/warnings @ada": ("strikes", "@ada"),
        "/resetwarn @ada": ("resetwarns", "@ada"),
        "/runtime": ("ping", ""),
        "/uptime": ("ping", ""),
        "/speed": ("ping", ""),
        "/bug it broke": ("report", "it broke"),
        "/imagine a neon city": ("image", "a neon city"),
    }
    for text, (kind, tail) in cases.items():
        cmd = control.parse_control(text)
        assert cmd is not None and cmd.kind == kind, text
        assert cmd.tail == tail, text
        assert control.command_scope(
            text.split()[0][1:], tail) == \
            control.command_scope(kind, tail), text
    for name in ("bc", "q", "s", "bgremove", "tr", "qrcode",
                 "song", "dl", "everyone", "warnings",
                 "resetwarn", "runtime", "uptime", "speed",
                 "bug", "imagine", "welcome", "setwelcome",
                 "goodbye", "setgoodbye"):
        assert name in control.PEER_ALIAS_COMMANDS
        assert name not in control.CONTROL_COMMANDS  # hidden


def test_wrong_semantics_doors_stay_absent():
    # ai/gpt: plain conversation is the AI door; /think is
    # owner-scoped show-the-work. tagadmins: tagall is
    # everyone. Neither alias would mean what it says.
    for name in ("ai", "gpt", "chatgpt", "tagadmins"):
        assert name not in control.PEER_ALIAS_COMMANDS
        assert control.parse_control(f"/{name} hi") is None
