"""Music-engine v2: the audio goes INSIDE the first message, dressed.

Owner correction 2026-11-30 12:47 + 12:48 MST (v1 shipped 3dabaf02
sent the rendered card as an image first, then the audio as a
second message): EVERY play stage uses one message card with the
audio inside it — original, registry/fetched, and every version
send. The card art rides as the audio's cover/thumbnail where the
platform supports it; the dressed text rides the caption.

New modules are imported INSIDE the tests that need them, so the
failing-first run is granular: new-behavior tests fail/error on
base, while the control tests pass on base. The delivery rig
(``_handler`` / ``_chat``) is a small local copy of the v1 file's
rig — a cross-test import does not resolve under this pytest
config (``test_gapfix_music_engine`` is not importable from here),
so the helpers live here rather than pretending to share.
"""

import contextlib
import io
import threading
import time
from types import SimpleNamespace
from unittest import mock

from nomorals.social.chat.base import ChatKind, ChatRef, MediaRef, SendResult

CAPTION = "🎵 Midnight City — M83\npeacethefirst music engine"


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

    adapter = WhatsAppAdapter(host="127.0.0.1", port=bridge.port, **kw)
    sock = _socket.create_connection(("127.0.0.1", bridge.port), timeout=5)
    adapter._sock = sock
    handler_msgs: list = []
    reader = threading.Thread(
        target=adapter._reader_loop, args=(handler_msgs.append,),
        daemon=True)
    reader.start()
    adapter.connected.set()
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


# ── the thumb itself ─────────────────────────────────────────────────


class TestMusicThumb:
    def test_thumb_is_small_jpeg_of_the_card(self):
        from nomorals.media.music_card import (
            THUMB_SIZE,
            render_music_card,
            render_music_thumb,
        )

        jpeg, record = render_music_thumb("Midnight City", "M83")
        assert record["thumb"] is True
        assert record["thumb_format"] == "JPEG"
        assert record["thumb_size"] == list(THUMB_SIZE)
        assert record["brand"] == "peacethefirst music engine"
        assert record["fonts"]["title"] == "Anton"
        from PIL import Image

        img = Image.open(io.BytesIO(jpeg))
        assert img.format == "JPEG"
        assert img.size == tuple(THUMB_SIZE)
        assert len(jpeg) < 200 * 1024
        # Same renderer, shrunk — the card it derives from is the
        # v1 card, not a second design.
        png, _ = render_music_card("Midnight City", "M83")
        assert Image.open(io.BytesIO(png)).size == (1000, 1000)

    def test_thumb_handles_long_titles_and_empty(self):
        from nomorals.media.music_card import render_music_thumb

        jpeg, _ = render_music_thumb(
            "A Very Long Song Title That Keeps Going And Going And "
            "Going Past Any Reasonable Cover Width At All",
            "Some Artist With An Equally Long Name")
        from PIL import Image

        assert Image.open(io.BytesIO(jpeg)).size == (320, 320)
        jpeg2, _ = render_music_thumb("", "")
        assert Image.open(io.BytesIO(jpeg2)).size == (320, 320)

    def test_thumb_never_raises(self, monkeypatch):
        # A render failure yields empty bytes + a named note, never
        # an exception — the audio still goes, without a cover.
        from nomorals.media import music_card

        monkeypatch.setattr(
            music_card, "render_music_card",
            mock.Mock(side_effect=RuntimeError("no fonts")))
        jpeg, record = music_card.render_music_thumb("T", "A")
        assert jpeg == b""
        assert record["thumb"] is False
        assert "no fonts" in record["note"]


# ── one-message delivery on each send site ─────────────────────────


class TestOneMessageDelivery:
    def _engine(self):
        engine = mock.Mock()
        engine.download.return_value = {
            "ok": True, "path": "/tmp/real.mp3",
            "title": "Midnight City", "artist": "M83"}
        return engine

    def test_version_send_is_one_message_card(self, monkeypatch):
        # EVERY play stage uses one message card — a version send
        # (reverb / nightcore / slowed / sped-up, /play R, button
        # taps) is its own one-message card with that version's
        # audio inside it.
        from nomorals.audio import edit

        monkeypatch.setattr(
            edit, "apply_fx",
            lambda *a, **k: {"ok": True,
                             "output": "/tmp/real-reverb.wav"})
        rt = _handler()
        chat = _chat()
        engine = self._engine()
        engine.download.return_value = {
            "ok": True, "path": "/tmp/real-reverb.wav",
            "title": "Midnight City (Reverb version)", "artist": "M83"}
        engine._enqueue.return_value = {
            "title": "Midnight City (Reverb version)",
            "artist": "M83", "kind": "file", "duration": 0.0}
        line, sent = rt._play_send_rendered(
            engine, {"title": "Midnight City", "artist": "M83"},
            "/tmp/real.mp3", "reverb", chat,
            "Midnight City", "M83")
        assert sent is True
        calls = rt.gateway.send_file.call_args_list
        assert len(calls) == 1, calls
        assert calls[0].kwargs.get("kind") == "audio"
        assert (calls[0].kwargs.get("thumb") or "").endswith(".jpg")
        # A version carries no buttons of its own (a tap can never
        # recurse) — the card is the whole message.
        assert "buttons" not in calls[0].kwargs
        assert "Reverb version" in line
        assert "peacethefirst music engine" in line

    def test_thumb_failure_still_delivers_audio(self, monkeypatch):
        # Dressing is best-effort and fail-open: worst case the
        # audio still arrives, one message, with the dressed caption.
        from nomorals.media import music_card

        monkeypatch.setattr(
            music_card, "render_music_card",
            mock.Mock(side_effect=RuntimeError("no fonts")))
        rt = _handler()
        chat = _chat()
        line, sent = rt._play_send_in_chat_result(
            self._engine(),
            {"title": "Midnight City", "artist": "M83"}, chat)
        assert sent is True
        calls = rt.gateway.send_file.call_args_list
        assert len(calls) == 1, calls
        assert calls[0].kwargs.get("kind") == "audio"
        assert not calls[0].kwargs.get("thumb")
        assert "peacethefirst music engine" in line


# ── gateway thumb plumbing ─────────────────────────────────────────


class _FakeAdapter:
    name = "telegram"

    def __init__(self):
        self.calls = []

    def send_media(self, chat, media, caption="", **extra):
        self.calls.append((chat, media, caption, extra))
        return SendResult(ok=True, platform="telegram", message_id="1")


class TestGatewayThumb:
    def test_send_file_carries_thumb_to_adapter(self, tmp_path):
        from nomorals.social.chat.gateway import ChatGateway

        audio = tmp_path / "song.mp3"
        audio.write_bytes(b"fake mp3 bytes")
        thumb = tmp_path / "thumb.jpg"
        thumb.write_bytes(b"fake jpeg bytes")
        fake = _FakeAdapter()
        gw = ChatGateway({"telegram": fake})
        res = gw.send_file("telegram", "telegram:12345", str(audio),
                           caption=CAPTION, kind="audio",
                           thumb=str(thumb))
        assert res.ok
        assert len(fake.calls) == 1
        _chat_ref, media, caption, _extra = fake.calls[0]
        assert media.kind == "audio"
        assert media.thumb == str(thumb)
        # The gateway presents the caption (F7) — the dressed words
        # ride, whatever the presentation layer's exact form.
        assert "Midnight City" in caption
        assert "peacethefirst music engine" in caption

    def test_outbox_drain_restores_thumb(self):
        # A durable send keeps the cover through the row: the drain
        # rebuilds the MediaRef from the stored dict, thumb included.
        from nomorals.social.chat.gateway import ChatGateway

        fake = _FakeAdapter()
        gw = ChatGateway({"telegram": fake})
        payload = {
            "platform": "telegram", "chat_key": "telegram:12345",
            "chat_id": "12345", "chat_kind": "DM", "thread_id": "",
            "kind": "chat_send_file",
            "media": {"path": "/tmp/song.mp3", "mime": "",
                      "kind": "audio", "name": "song.mp3",
                      "caption": CAPTION, "caption_parse_mode": "",
                      "buttons": None, "view_once": False,
                      "thumb": "/tmp/thumb.jpg"},
        }
        result, _attempts = gw._deliver_outbox_payload(payload)
        assert result.ok
        assert len(fake.calls) == 1
        _chat_ref, media, caption, _extra = fake.calls[0]
        assert media.kind == "audio"
        assert media.thumb == "/tmp/thumb.jpg"
        assert caption == CAPTION


# ── Telegram: Bot API thumbnail ────────────────────────────────────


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


class TestTelegramBotThumb:
    def _files(self, tmp_path, name, content=b"fake audio"):
        audio = tmp_path / name
        audio.write_bytes(content)
        thumb = tmp_path / "thumb.jpg"
        thumb.write_bytes(b"fake jpeg")
        return audio, thumb

    def test_send_audio_carries_thumbnail(self, tmp_path):
        # Bot API sendAudio takes a `thumbnail` multipart file —
        # the card rides the audio message itself.
        adapter = _bot_adapter(tmp_path)
        audio, thumb = self._files(tmp_path, "song.mp3")
        chat = ChatRef(platform="telegram-bot", chat_id="12345",
                       kind=ChatKind.DM)
        res = adapter.send_media(
            chat, MediaRef(path=str(audio), kind="audio",
                           thumb=str(thumb)),
            caption=CAPTION)
        assert res.ok
        assert len(adapter._session.uploads) == 1
        url, _fields, files = adapter._session.uploads[0]
        assert "sendAudio" in url
        by_field = {f[0]: f for f in files}
        assert by_field["audio"][1] == audio
        assert by_field["thumbnail"][1] == thumb
        assert by_field["thumbnail"][2] == "image/jpeg"

    def test_send_voice_takes_no_thumbnail(self, tmp_path):
        # .ogg maps to sendVoice, which takes no thumbnail in the
        # Bot API — the dressing degrades to caption, never a
        # failed send.
        adapter = _bot_adapter(tmp_path)
        audio, thumb = self._files(tmp_path, "song.ogg")
        chat = ChatRef(platform="telegram-bot", chat_id="12345",
                       kind=ChatKind.DM)
        res = adapter.send_media(
            chat, MediaRef(path=str(audio), kind="audio",
                           thumb=str(thumb)),
            caption=CAPTION)
        assert res.ok
        _url, _fields, files = adapter._session.uploads[0]
        assert [f[0] for f in files] == ["voice"]

    def test_missing_thumb_file_sends_without_it(self, tmp_path):
        adapter = _bot_adapter(tmp_path)
        audio, _thumb = self._files(tmp_path, "song.mp3")
        chat = ChatRef(platform="telegram-bot", chat_id="12345",
                       kind=ChatKind.DM)
        res = adapter.send_media(
            chat, MediaRef(path=str(audio), kind="audio",
                           thumb="/tmp/does-not-exist.jpg"),
            caption=CAPTION)
        assert res.ok
        _url, _fields, files = adapter._session.uploads[0]
        assert [f[0] for f in files] == ["audio"]


# ── Telegram: userbot (Telethon) thumbnail ─────────────────────────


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


class TestTelethonThumb:
    def test_send_file_carries_thumb_kwarg(self, tmp_path):
        adapter = _userbot_adapter(tmp_path)
        try:
            audio = tmp_path / "song.mp3"
            audio.write_bytes(b"fake audio")
            thumb = tmp_path / "thumb.jpg"
            thumb.write_bytes(b"fake jpeg")
            chat = ChatRef(platform="telegram", chat_id="12345",
                           kind=ChatKind.DM)
            res = adapter.send_media(
                chat, MediaRef(path=str(audio), kind="audio",
                               thumb=str(thumb)),
                caption=CAPTION)
            assert res.ok
            assert res.message_id == "99"
            assert len(adapter._client.calls) == 1
            _entity, _file, caption, kwargs = adapter._client.calls[0]
            assert kwargs.get("thumb") == str(thumb)
            assert caption == CAPTION
        finally:
            adapter._loop.call_soon_threadsafe(adapter._loop.stop)

    def test_missing_thumb_file_sends_without_it(self, tmp_path):
        adapter = _userbot_adapter(tmp_path)
        try:
            audio = tmp_path / "song.mp3"
            audio.write_bytes(b"fake audio")
            chat = ChatRef(platform="telegram", chat_id="12345",
                           kind=ChatKind.DM)
            res = adapter.send_media(
                chat, MediaRef(path=str(audio), kind="audio",
                               thumb="/tmp/does-not-exist.jpg"),
                caption=CAPTION)
            assert res.ok
            _entity, _file, _caption, kwargs = adapter._client.calls[0]
            assert "thumb" not in kwargs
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
        # carries it — so a thumb-carrying audio goes as a document.
        bridge = _FakeBridge({"send_media": {"ok": True}})
        try:
            adapter, _ = _make_wa_adapter(bridge)
            res = adapter.send_media(
                _wa_chat(),
                MediaRef(path="/tmp/song.mp3", kind="audio",
                         thumb="/tmp/thumb.jpg"),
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
        # No thumb, no dressing signal: an ordinary audio send is
        # untouched — still an audio message, caption passed to the
        # bridge as before.
        bridge = _FakeBridge({"send_media": {"ok": True}})
        try:
            adapter, _ = _make_wa_adapter(bridge)
            res = adapter.send_media(
                _wa_chat(), MediaRef(path="/tmp/song.mp3", kind="audio"),
                caption=CAPTION)
            assert res.ok
            cmd = bridge.received[0]
            assert cmd["media_kind"] == "audio"
            assert cmd["caption"] == CAPTION
        finally:
            bridge.close()

    def test_dressed_audio_with_buttons_keeps_caption_on_document(self):
        # The 4 version buttons cannot head the media (WhatsApp's
        # native quick_reply set caps at 3), so the keyboard follows
        # as its own text — but the card itself stays complete in
        # message 1: document + dressed caption, never the caption
        # twice.
        bridge = _FakeBridge({"send_media": {"ok": True},
                             "send": {"ok": True}})
        try:
            adapter, _ = _make_wa_adapter(bridge)
            buttons = [[("Reverb", "/play x reverb")],
                       [("Nightcore", "/play x nightcore")],
                       [("Slowed", "/play x slowed")],
                       [("Sped up", "/play x sped up")]]
            res = adapter.send_media(
                _wa_chat(),
                MediaRef(path="/tmp/song.mp3", kind="audio",
                         thumb="/tmp/thumb.jpg"),
                caption=CAPTION, buttons=buttons)
            assert res.ok
            assert len(bridge.received) == 2
            media_cmd, follow = bridge.received
            assert media_cmd["media_kind"] == "document"
            assert media_cmd["caption"] == CAPTION
            assert follow["cmd"] == "send"
            assert follow["text"] == "👇"
            assert follow["buttons"] == [[["Reverb", "/play x reverb"]],
                                         [["Nightcore",
                                           "/play x nightcore"]],
                                         [["Slowed", "/play x slowed"]],
                                         [["Sped up",
                                           "/play x sped up"]]]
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
            MediaRef(path="/tmp/song.mp3", kind="audio",
                     thumb="/tmp/thumb.jpg"),
            caption=CAPTION)
        assert res.message_id.startswith("queued-")
        pending = adapter.outbox.pending()
        assert len(pending) == 1
        assert pending[0]["media_kind"] == "document"
        assert pending[0]["caption"] == CAPTION
