"""Music-engine v2, rebuilt for the text-art card + caption trigger.

Owner correction 2026-11-30 14:27 MST: the "card" is TEXT ART in the
message (cool design arts in text and emoticons/kaomoji, headed
"Devon music engine 💥") — NOT an image. The v1/v2 image
card (render_music_card / render_music_thumb / the thumb plumbing)
was the wrong read and is gone by the owner's order. The thumb
tests below were deleted with that machinery, each deletion
carrying this reason; the delivery tests pin the text-art card
instead, and the WhatsApp dressed-audio tests pin the new trigger
— an audio send WITH a caption goes as a document (a WhatsApp
audio message carries no caption on either bridge), where the v2
trigger was the card thumbnail.

New modules are imported INSIDE the tests that need them, so the
failing-first run is granular: new-behavior tests fail/error on
base, while the control tests pass on base. The delivery rig
(``_handler`` / ``_chat``) is a small local copy of the v1 file's
rig — a cross-test import does not resolve under this pytest
config (``test_gapfix_music_engine`` is not importable from here),
so the helpers live here rather than pretending to share.
"""

import contextlib
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.social.chat.base import ChatKind, ChatRef, MediaRef

# The text-art card for Midnight City / M83, exactly as
# render_music_text_card renders it — header double-struck,
# title/artist names in script. Anchored to the live render by
# test_caption_is_the_rendered_music_card below: the consumers
# hand CAPTION to an adapter and assert it comes back, so only
# that test can catch the constant going stale again.
CAPTION = ("✦•┈๑⋅⋯ ⋯⋅๑┈•✦\n"
           "💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥\n"
           "✦•┈๑⋅⋯ ⋯⋅๑┈•✦\n"
           "♪ ℳ𝒾𝒹𝓃𝒾ℊ𝒽𝓉 𝒞𝒾𝓉𝓎 ♫\n"
           "🎤 ℳ83\n"
           "(^～^;ゞ ♪\n"
           "✦•┈๑⋅⋯ ⋯⋅๑┈•✦")


def test_caption_is_the_rendered_music_card():
    # CAPTION is the pin for the real card, not a second copy of
    # itself: the five consumers below hand it to an adapter and
    # assert it comes back unchanged, so a stale CAPTION would
    # pass by construction. This test anchors it to the production
    # render — it fails if the render drifts or the constant goes
    # stale again.
    from nomorals.media.music_card import render_music_text_card

    assert render_music_text_card("Midnight City", "M83") == CAPTION


class _FakeBridge:
    """A scripted JSON-lines bridge on 127.0.0.1:<ephemeral> —
    the same rig as test_whatsapp.py (a cross-test import does
    not resolve under this pytest config, so it lives here)."""

    def __init__(self, script=None):
        import json as _json
        import socket as _socket

        self.script = script or {}
        self.received: list[dict] = []
        self._srv = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
        self._srv.setsockopt(_socket.SOL_SOCKET, _socket.SO_REUSEADDR, 1)
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(1)
        self.port = self._srv.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()
        self._json = _json

    def _serve(self):
        try:
            conn, _ = self._srv.accept()
        except OSError:
            return
        buf = b""
        try:
            with conn:
                conn.settimeout(5)
                while True:
                    chunk = conn.recv(65536)
                    if not chunk:
                        return
                    buf += chunk
                    while b"\n" in buf:
                        line, _, buf = buf.partition(b"\n")
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            obj = self._json.loads(line.decode("utf-8"))
                        except self._json.JSONDecodeError:
                            continue
                        self.received.append(obj)
                        resp = self._respond(obj)
                        if resp is not None:
                            conn.sendall(
                                (self._json.dumps(resp) + "\n").encode())
        except OSError:
            pass

    def _respond(self, obj):
        handler = self.script.get(obj.get("cmd"))
        if handler is None:
            return {"id": obj.get("id"), "ok": False,
                    "error": "unknown command"}
        if callable(handler):
            return handler(obj)
        return {"id": obj.get("id"), **handler}

    def close(self):
        with contextlib.suppress(OSError):
            self._srv.close()


def _make_wa_adapter(bridge, **kw):
    import socket as _socket

    from nomorals.social.chat.whatsapp import WhatsAppAdapter

    tmp = None
    if "outbox_dir" not in kw:
        # Slice 226: isolate the outbox per rig adapter. The
        # default relative outbox shares one Baileys burst-guard
        # state file (data/chat/outbox/whatsapp_baileys_guard.json)
        # across pytest processes, so a burst of sends in one
        # test trips the 5-in-60s guard in the next test that
        # sends — the dressed-audio tests flake back-to-back on
        # it. A caller-passed outbox_dir is respected.
        tmp = tempfile.TemporaryDirectory()
        kw["outbox_dir"] = str(Path(tmp.name) / "outbox")
    adapter = WhatsAppAdapter(host="127.0.0.1", port=bridge.port, **kw)
    sock = _socket.create_connection(("127.0.0.1", bridge.port), timeout=5)
    adapter._sock = sock
    handler_msgs: list = []
    reader = threading.Thread(
        target=adapter._reader_loop, args=(handler_msgs.append,),
        daemon=True)
    reader.start()
    adapter.connected.set()
    if tmp is not None:
        # Keep the per-adapter tmp outbox alive as long as the
        # adapter lives; the TemporaryDirectory finalizer removes
        # it when the adapter is collected.
        adapter._test_outbox_tmpdir = tmp
    return adapter, handler_msgs


def _handler():
    """A bare RuntimeMediaMixin with a mock gateway (the delivery
    contract tests' seam) — same rig as test_gapfix_music_engine."""
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    rt = RuntimeMediaMixin.__new__(RuntimeMediaMixin)
    rt.context = SimpleNamespace()
    rt.gateway = mock.Mock()
    rt.gateway.send.return_value = mock.Mock(ok=True)
    rt.gateway.send_file.return_value = mock.Mock(ok=True)
    return rt


def _chat(chat_id="12345"):
    chat = mock.Mock()
    chat.platform = "telegram"
    chat.chat_id = chat_id
    chat.key = f"telegram:{chat_id}"
    return chat


# ── one-message delivery on each send site ─────────────────────────


class TestOneMessageDelivery:
    def _engine(self):
        engine = mock.Mock()
        engine.download.return_value = {
            "ok": True, "path": "/tmp/real.mp3",
            "title": "Midnight City", "artist": "M83"}
        return engine

    def test_version_send_is_one_message_card(self, monkeypatch, tmp_path):
        # EVERY play stage uses one message card — a version send
        # (reverb / nightcore / slowed / sped-up, /play R, button
        # taps) is its own one-message card with that version's
        # audio inside it. The card is text art now: no thumb rides
        # the send at all.
        from nomorals.audio import edit

        # The mocked render output must name the track it claims
        # to be (see the note on the download path below).
        monkeypatch.setattr(
            edit, "apply_fx",
            lambda *a, **k: {"ok": True,
                             "output": "/tmp/Midnight City (Reverb version).wav"})
        rt = _handler()
        chat = _chat()
        engine = self._engine()
        # The landed file's NAME is its identity evidence:
        # the song verdict reads the filename as the title when no
        # tags exist, and "real-reverb" names a different track, so
        # the send is refused. This name says it IS the version.
        engine.download.return_value = {
            "ok": True, "path": "/tmp/Midnight City (Reverb version).wav",
            "title": "Midnight City (Reverb version)", "artist": "M83"}
        engine._enqueue.return_value = {
            "title": "Midnight City (Reverb version)",
            "artist": "M83", "kind": "file", "duration": 0.0}
        # The render needs a real source file on disk:
        # render_variant refuses a nonexistent file before the
        # mocked apply_fx ever runs, so the version send needs a
        # landed file, not just a path string. Content is
        # irrelevant — apply_fx is mocked — only existence matters.
        landed = tmp_path / "real.mp3"
        landed.write_bytes(b"\x00" * 64)
        line, sent = rt._play_send_rendered(
            engine, {"title": "Midnight City", "artist": "M83"},
            str(landed), "reverb", chat,
            "Midnight City", "M83")
        assert sent is True
        calls = rt.gateway.send_file.call_args_list
        assert len(calls) == 1, calls
        assert calls[0].kwargs.get("kind") == "audio"
        assert "thumb" not in calls[0].kwargs
        caption = calls[0].kwargs.get("caption") or ""
        # The header is the design-system double-struck
        # header (music_card.BRAND_LINE through
        # design.header), not plain ASCII — pin the
        # rendered line, 💥 markers included.
        assert "💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥" in caption
        # The title is a name in script now, not
        # fullwidth — pin the rendered script title.
        assert "ℳ𝒾𝒹𝓃𝒾ℊ𝒽𝓉 𝒞𝒾𝓉𝓎" in caption
        # A version carries no buttons of its own (a tap can never
        # recurse) — the card is the whole message.
        assert "buttons" not in calls[0].kwargs
        # The version rides in the script title line.
        assert "ℛℯ𝓋ℯ𝓇𝒷 𝓋ℯ𝓇𝓈𝒾ℴ𝓃" in line
        assert "𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼" in line

    def test_text_card_never_blocks_audio(self):
        # The text-art card is pure text — there is no render to
        # fail, so the dressing can never block the audio. (Owner
        # correction 2026-11-30: the v2 thumb-failure test died
        # with the thumb machinery; this pins the same fail-open
        # contract in the new shape.)
        rt = _handler()
        chat = _chat()
        line, sent = rt._play_send_in_chat_result(
            self._engine(),
            {"title": "Midnight City", "artist": "M83"}, chat)
        assert sent is True
        calls = rt.gateway.send_file.call_args_list
        assert len(calls) == 1, calls
        assert calls[0].kwargs.get("kind") == "audio"
        assert "thumb" not in calls[0].kwargs
        assert "𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼" in line


# ── Telegram: Bot API audio carries the dressed caption ────────────


class _FakeResp:
    def __init__(self, payload=None):
        self._payload = payload or {
            "ok": True,
            "result": {"message_id": 7,
                       "audio": {"file_id": "AUD123"}}}

    def json(self):
        return self._payload


class _FakeSession:
    """Records Bot API calls; never touches the network."""

    def __init__(self):
        self.uploads = []

    def post_multipart(self, url, fields, files, timeout=None):
        self.uploads.append((url, dict(fields), list(files)))
        return _FakeResp()

    def post_json(self, url, params, timeout=None):
        return _FakeResp()

    def get(self, url, timeout=None):
        return _FakeResp()


def _bot_adapter(tmp_path):
    from nomorals.social.chat.telegram import TelegramBotAdapter

    return TelegramBotAdapter(token="test-token-123",
                              media_dir=str(tmp_path),
                              session=_FakeSession(),
                              lock_path=str(tmp_path / "bot.lock"),
                              offset_path=str(tmp_path / "offset"))


class TestTelegramAudioCaption:
    def test_send_audio_carries_caption_and_no_thumbnail(self, tmp_path):
        # Owner correction 2026-11-30: the card is text art, so
        # there is no thumbnail to ride sendAudio — the audio goes
        # with the dressed caption and nothing else. (The v2
        # thumbnail tests died with the thumb plumbing.)
        adapter = _bot_adapter(tmp_path)
        audio = tmp_path / "song.mp3"
        audio.write_bytes(b"fake audio")
        chat = ChatRef(platform="telegram-bot", chat_id="12345",
                       kind=ChatKind.DM)
        res = adapter.send_media(
            chat, MediaRef(path=str(audio), kind="audio"),
            caption=CAPTION)
        assert res.ok
        assert len(adapter._session.uploads) == 1
        url, fields, files = adapter._session.uploads[0]
        assert "sendAudio" in url
        assert [f[0] for f in files] == ["audio"]
        assert fields.get("caption") == CAPTION

    def test_send_voice_takes_no_caption_field(self, tmp_path):
        # .ogg maps to sendVoice, which takes no caption field in
        # the Bot API — the voice goes, the caption is dropped by
        # the platform's shape, never a failed send.
        adapter = _bot_adapter(tmp_path)
        audio = tmp_path / "song.ogg"
        audio.write_bytes(b"fake audio")
        chat = ChatRef(platform="telegram-bot", chat_id="12345",
                       kind=ChatKind.DM)
        res = adapter.send_media(
            chat, MediaRef(path=str(audio), kind="audio"),
            caption=CAPTION)
        assert res.ok
        _url, _fields, files = adapter._session.uploads[0]
        assert [f[0] for f in files] == ["voice"]


# ── Telegram: userbot (Telethon) takes no thumb ────────────────────


class _FakeTelethonClient:
    def __init__(self):
        self.calls = []

    async def send_file(self, entity, file, caption=None, **kwargs):
        self.calls.append((entity, file, caption, dict(kwargs)))
        return SimpleNamespace(id=99, views=None)


def _userbot_adapter(tmp_path):
    """A TelegramAdapter with a fake client on a real loop thread."""
    import asyncio as _asyncio

    from nomorals.social.chat.telegram import TelegramAdapter

    adapter = TelegramAdapter.__new__(TelegramAdapter)
    adapter._client = _FakeTelethonClient()
    adapter._input_entity_cache = {"12345": "entity-12345"}
    adapter._sent_ids = set()
    adapter.stats = {"send_errors": 0}
    adapter.flood_max_wait_s = 5.0
    loop = _asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    for _ in range(100):
        if loop.is_running():
            break
        time.sleep(0.01)
    adapter._loop = loop
    return adapter


class TestTelethonAudioNoThumb:
    def test_send_file_carries_no_thumb_kwarg(self, tmp_path):
        # Owner correction 2026-11-30: the thumb is gone — Telethon
        # gets the file and the dressed caption, nothing else.
        adapter = _userbot_adapter(tmp_path)
        try:
            audio = tmp_path / "song.mp3"
            audio.write_bytes(b"fake audio")
            chat = ChatRef(platform="telegram", chat_id="12345",
                           kind=ChatKind.DM)
            res = adapter.send_media(
                chat, MediaRef(path=str(audio), kind="audio"),
                caption=CAPTION)
            assert res.ok
            assert res.message_id == "99"
            assert len(adapter._client.calls) == 1
            _entity, _file, caption, kwargs = adapter._client.calls[0]
            assert "thumb" not in kwargs
            assert caption == CAPTION
        finally:
            adapter._loop.call_soon_threadsafe(adapter._loop.stop)


# ── WhatsApp: dressed audio goes as a document ─────────────────────


def _wa_chat():
    return ChatRef(platform="whatsapp", chat_id="2348012345678",
                   kind=ChatKind.DM)


class TestWhatsAppDressedAudio:
    def test_dressed_audio_sends_as_document_with_caption(self):
        # Both bridges drop the caption on an audio message (the
        # AudioMessage proto has no caption field), while a document
        # carries it — so an audio send WITH a caption goes as a
        # document. Owner correction 2026-11-30: the trigger is the
        # caption itself now (the v2 trigger was the card thumb,
        # which is gone with the image card).
        bridge = _FakeBridge({"send_media": {"ok": True}})
        try:
            adapter, _ = _make_wa_adapter(bridge)
            res = adapter.send_media(
                _wa_chat(),
                MediaRef(path="/tmp/song.mp3", kind="audio"),
                caption=CAPTION)
            assert res.ok
            assert len(bridge.received) == 1
            cmd = bridge.received[0]
            assert cmd["cmd"] == "send_media"
            assert cmd["media_kind"] == "document"
            assert cmd["caption"] == CAPTION
        finally:
            bridge.close()

    def test_plain_audio_stays_an_audio_message(self):
        # No caption, no dressing signal: an ordinary audio send is
        # untouched — still an audio message. (Control: passes on
        # base too — the trigger fires only on a non-empty caption.)
        bridge = _FakeBridge({"send_media": {"ok": True}})
        try:
            adapter, _ = _make_wa_adapter(bridge)
            res = adapter.send_media(
                _wa_chat(), MediaRef(path="/tmp/song.mp3", kind="audio"),
                caption="")
            assert res.ok
            cmd = bridge.received[0]
            assert cmd["media_kind"] == "audio"
        finally:
            bridge.close()

    def test_dressed_audio_with_buttons_keeps_caption_on_document(self):
        # The 7-button keyboard cannot head the media (WhatsApp's
        # native quick_reply set caps at 3), so the keyboard follows
        # as its own text — but the card itself stays complete in
        # message 1: document + dressed caption, never the caption
        # twice.
        bridge = _FakeBridge({"send_media": {"ok": True},
                             "send": {"ok": True}})
        try:
            adapter, _ = _make_wa_adapter(bridge)
            buttons = [[("Reverb", "play ver tkn12345 reverb"),
                        ("Nightcore", "play ver tkn12345 nightcore")],
                       [("Slowed", "play ver tkn12345 slowed"),
                        ("Sped up", "play ver tkn12345 sped up")],
                       [("📜 Lyrics", "play lyrics tkn12345"),
                        ("⬇️ Download", "play dl tkn12345")],
                       [("🎬 Lyric video", "play video tkn12345")]]
            res = adapter.send_media(
                _wa_chat(),
                MediaRef(path="/tmp/song.mp3", kind="audio"),
                caption=CAPTION, buttons=buttons)
            assert res.ok
            assert len(bridge.received) == 2
            media_cmd, follow = bridge.received
            assert media_cmd["media_kind"] == "document"
            assert media_cmd["caption"] == CAPTION
            assert follow["cmd"] == "send"
            assert follow["text"] == "👇"
            # Nav paging law: WhatsApp quick_reply caps at 3, so
            # the 7-button keyboard pages — page 1 is the first
            # row plus Next, the rest waits in the page session
            # (never dropped, never one oversized keyboard).
            follow_buttons = follow["buttons"]
            assert len(follow_buttons) == 1
            assert follow_buttons[0][:2] == [
                [b[0], b[1]] for b in buttons[0]]
            assert follow_buttons[0][2][0] == "Next ›"
            assert follow_buttons[0][2][1].startswith("wa_page ")
        finally:
            bridge.close()

    def test_dressed_audio_queues_as_document(self, tmp_path):
        # Bridge down: the dressed decision is stored with the row,
        # so the reconnect flush replays a document, not a bare
        # audio message.
        from nomorals.social.chat.whatsapp import WhatsAppAdapter

        adapter = WhatsAppAdapter(outbox_dir=str(tmp_path))
        res = adapter.send_media(
            _wa_chat(),
            MediaRef(path="/tmp/song.mp3", kind="audio"),
            caption=CAPTION)
        assert res.message_id.startswith("queued-")
        pending = adapter.outbox.pending()
        assert len(pending) == 1
        assert pending[0]["media_kind"] == "document"
        assert pending[0]["caption"] == CAPTION
