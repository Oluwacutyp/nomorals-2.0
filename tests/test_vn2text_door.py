"""vn2text peer door + reply-aware /stt (WhatsApp-bot parity
sweep gap 8, 2026-12-27).

Transcription existed (/stt <path>) but the muscle-memory door
did not, and replying to a voice note — how every peer bot's
vn2text is used — had no path in. Pins: the hidden alias
resolving onto the transcription department with its scope
unchanged, bare /stt parsing, the replied voice note's bytes
reaching the transcriber, a replied photo named not-audio, and
the honest usage line when there is nothing to transcribe.
"""
from __future__ import annotations

from types import SimpleNamespace

from nomorals.social.chat.control import (
    COMMAND_DETAILS,
    CONTROL_COMMANDS,
    PEER_ALIAS_COMMANDS,
    command_scope,
    parse_control,
    resolve_peer_alias,
)


def test_vn2text_door_hidden_resolves_to_stt():
    assert "vn2text" in PEER_ALIAS_COMMANDS
    assert "vn2text" not in CONTROL_COMMANDS
    assert "vn2text" not in COMMAND_DETAILS
    assert resolve_peer_alias("vn2text", "") == ("stt", "")
    cmd = parse_control("/vn2text")
    assert (cmd.kind, cmd.tail) == ("stt", "")
    # alias scope is exactly the department's scope, never wider
    assert command_scope("vn2text") == command_scope("stt")


def test_bare_stt_parses_for_reply_form():
    cmd = parse_control("/stt")
    assert cmd is not None and cmd.kind == "stt" and cmd.tail == ""
    cmd = parse_control("/stt /sdcard/audio/voice.ogg")
    assert cmd.tail == "/sdcard/audio/voice.ogg"


class _Tools:
    def __init__(self):
        self.calls = []

    def call(self, name, **kw):
        self.calls.append((name, kw))
        return SimpleNamespace(
            ok=True, error=None,
            value={"text": "hello from the voice note",
                   "provider": "fake", "seconds": 3})


def _rig():
    from nomorals.agents.partner.runtime_expression import (
        RuntimeExpressionMixin,
    )
    from nomorals.agents.partner.runtime_voice import (
        RuntimeVoiceMixin,
    )

    class _Rig(RuntimeVoiceMixin, RuntimeExpressionMixin):
        pass

    rig = _Rig()
    rig.context = SimpleNamespace(tools=_Tools())
    rig._group_adapter = lambda platform: None  # type: ignore[method-assign]
    return rig


def _msg(meta=None):
    return SimpleNamespace(
        chat=SimpleNamespace(key="whatsapp:1", platform="whatsapp",
                             kind="group"),
        sender_id="u1", sender="Ada", text="/vn2text",
        meta=meta or {}, media=[], reply_to="m9",
        message_id="m10")


def test_replied_voice_note_transcribed():
    rig = _rig()
    msg = _msg({"replied_media_local": {
        "path": "/tmp/vn.ogg", "kind": "voice"}})
    out = rig._control_stt("", msg)
    assert "hello from the voice note" in out
    assert rig.context.tools.calls == [
        ("transcribe", {"path": "/tmp/vn.ogg"})]


def test_replied_photo_named_not_audio():
    rig = _rig()
    msg = _msg({"replied_media_local": {
        "path": "/tmp/pic.jpg", "kind": "image"}})
    out = rig._control_stt("", msg)
    assert "not audio" in out
    assert rig.context.tools.calls == []


def test_no_tail_no_reply_honest_usage():
    rig = _rig()
    out = rig._control_stt("", _msg())
    assert "reply to a voice note" in out
    assert rig.context.tools.calls == []
    out = rig._control_stt("")
    assert "reply to a voice note" in out


def test_path_tail_still_transcribes_file():
    rig = _rig()
    out = rig._control_stt("/sdcard/audio/voice.ogg", _msg())
    assert "hello from the voice note" in out
    assert rig.context.tools.calls == [
        ("transcribe", {"path": "/sdcard/audio/voice.ogg"})]
