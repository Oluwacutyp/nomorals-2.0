""" /convtexts — the conversation version of /channeltexts
(owner tap 2026-12-06 12:41; offer 2026-12-06 03:46).

Pins, by layer:

* the conversation source adapter: a ChatMessage (any platform)
  becomes a channeltexts row (kind text/media/own, sender display,
  media kind + local path when one is in hand) — the SAME row shape
  the channel exporter renders, so there is one exporter;
* the export in conversation shape: txt/md/csv headers say
  "Conversation texts", "message(s)", "Read coverage" (a live read,
  nothing stored), no channel-archive note, the WhatsApp
  session-scoped note, own messages read "You";
* the adapter verbs the export reads through: Telegram history()
  carries sender/sender_id (cached entity only, no new network);
  Discord history() gains include_own/include_bots (defaults keep
  every existing caller exactly as-is);
* the command end-to-end over the wave-F rig: Telegram DM + group,
  WhatsApp DM from bridge history, Discord DM including own + bot
  messages, bare /convtexts opens the channel+group picker
  (test_convtxt_picker.py) and /convtexts this exports the
  chat it was typed in,
  unknown/ambiguous/channel/no-adapter/empty reads answer honestly
  and never guess, media bundles ride the same ZIP path, the export
  is journaled;
* the registry: convtexts in every table channeltexts is in,
  owner-only.
"""

from __future__ import annotations

import os
import sys
import zipfile
from datetime import UTC, datetime
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from nomorals.social.chat import channeltexts as ct  # noqa: E402
from nomorals.social.chat import convtexts as cv  # noqa: E402
from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef, MediaRef  # noqa: E402

T0 = 1762000000.0
DAY = 86400.0


def _msg(**kw):
    base = {"chat": ChatRef(platform="telegram", chat_id="777",
                            kind=ChatKind.DM, title="Precious"),
            "incoming": True, "text": "", "sender": "",
            "sender_id": "", "message_id": "1", "ts": T0}
    base.update(kw)
    return ChatMessage(**base)


def _rows():
    return [
        {"kind": "conversation_post", "text": "hey, you there?",
         "ts": T0, "source_id": "11", "media_kind": "text",
         "path": "", "poster_name": "Precious",
         "platform": "telegram", "counterpart_id": "777",
         "account": ""},
        {"kind": "conversation_posted", "text": "yes — on my way",
         "ts": T0 + 60, "source_id": "12", "media_kind": "text",
         "path": "", "poster_name": "You", "platform": "telegram",
         "counterpart_id": "777", "account": ""},
        {"kind": "conversation_post", "text": "look at this",
         "ts": T0 + 120, "source_id": "13", "media_kind": "photo",
         "path": "", "poster_name": "Precious",
         "platform": "telegram", "counterpart_id": "777",
         "account": ""},
    ]


def _channel_rows():
    """The same three messages as stored channel rows (the
    journal kinds row_class maps)."""
    rows = _rows()
    rows[0] = {**rows[0], "kind": "tg_channel_post"}
    rows[1] = {**rows[1], "kind": "channel_posted"}
    rows[2] = {**rows[2], "kind": "tg_channel_post"}
    return rows


def _stored(rows):
    return ct.coverage(rows)


# ── the conversation source adapter (pure) ────────────────────


def test_row_from_telegram_dm_incoming():
    row = cv.history_row_to_row(
        _msg(text="hey", sender="Precious", sender_id="777",
             message_id="11", ts=T0),
        platform="telegram", conv_id="777", conv_name="Precious")
    assert row["kind"] == "conversation_post"
    assert row["text"] == "hey"
    assert row["poster_name"] == "Precious"
    assert row["source_id"] == "11"
    assert row["ts"] == T0
    assert row["counterpart_id"] == "777"


def test_row_from_telegram_dm_outgoing_is_own():
    row = cv.history_row_to_row(
        _msg(text="on my way", incoming=False, sender="",
             message_id="12", ts=T0 + 60),
        platform="telegram", conv_id="777", conv_name="Precious")
    assert row["kind"] == "conversation_posted"
    assert row["poster_name"] == "You"


def test_row_from_group_without_sender_falls_back_to_id():
    row = cv.history_row_to_row(
        _msg(text="gm", sender="", sender_id="4242",
             message_id="21", ts=T0,
             chat=ChatRef(platform="telegram", chat_id="-100555",
                          kind=ChatKind.GROUP, title="Life Sim")),
        platform="telegram", conv_id="-100555", conv_name="Life Sim")
    assert row["kind"] == "conversation_post"
    assert row["poster_name"] == "sender 4242"


def test_row_from_dm_without_sender_falls_back_to_conv_name():
    row = cv.history_row_to_row(
        _msg(text="gm", sender="", sender_id="777",
             message_id="22", ts=T0),
        platform="telegram", conv_id="777", conv_name="Precious")
    assert row["poster_name"] == "Precious"


def test_row_whatsapp_media_path_kept():
    row = cv.history_row_to_row(
        _msg(text="the chart", sender="Nina", sender_id="23480",
             message_id="31", ts=T0,
             media=[MediaRef(path="/tmp/x/chart.png", kind="image")],
             chat=ChatRef(platform="whatsapp",
                          chat_id="23480@s.whatsapp.net",
                          kind=ChatKind.DM, title="Nina")),
        platform="whatsapp", conv_id="23480@s.whatsapp.net",
        conv_name="Nina")
    assert row["kind"] == "conversation_post"
    assert row["media_kind"] == "image"
    assert row["path"] == "/tmp/x/chart.png"
    assert row["poster_name"] == "Nina"


def test_row_discord_own_message_reads_you():
    row = cv.history_row_to_row(
        _msg(text="noted", incoming=False, sender="peacethefirst",
             sender_id="999", message_id="41", ts=T0,
             chat=ChatRef(platform="discord", chat_id="555",
                          kind=ChatKind.DM, title="Ada")),
        platform="discord", conv_id="555", conv_name="Ada")
    assert row["kind"] == "conversation_posted"
    assert row["poster_name"] == "You"


# ── the export in conversation shape (shared renderer) ───────


def test_render_conversation_txt_shape():
    rows = _rows()
    body = ct.render_export(
        rows, channel_name="Precious", platform="telegram",
        channel_id="777", fmt="txt", stored=_stored(rows),
        opts={"since": 0.0, "until": 0.0, "limit": 1000},
        exported_ts=T0 + 200, subject="conversation")
    assert "Conversation texts — Precious" in body
    assert "Platform: Telegram · Conversation: 777" in body
    assert "Read coverage:" in body
    assert "Stored coverage:" not in body
    assert "3 message(s)" in body
    assert "post(s)" not in body
    assert "archive's first stored post" not in body
    assert ct.stamp(T0) in body
    assert "hey, you there?" in body
    assert "yes — on my way" in body
    # own messages read "You", not "You (posted via Devon)"
    assert "] You\n" in body
    assert "posted via Devon" not in body
    # a media row with no file says so in message words
    assert "[photo — the message's media itself is not in the export]" in body


def test_render_conversation_md_and_csv():
    rows = _rows()
    md = ct.render_export(
        rows, channel_name="Precious", platform="telegram",
        channel_id="777", fmt="md", stored=_stored(rows),
        opts={"since": 0.0, "until": 0.0, "limit": 1000},
        exported_ts=T0 + 200, subject="conversation")
    assert md.startswith("# Conversation texts — Precious")
    assert "## " in md and "Precious" in md
    csv_body = ct.render_export(
        rows, channel_name="Precious", platform="telegram",
        channel_id="777", fmt="csv", stored=_stored(rows),
        opts={"since": 0.0, "until": 0.0, "limit": 1000},
        exported_ts=T0 + 200, subject="conversation")
    lines = csv_body.splitlines()
    assert lines[0] == "ts,datetime,sender,kind,media_kind,text,source_id,saved_file"
    assert len(lines) == 4
    assert "You,own" in csv_body


def test_render_conversation_whatsapp_session_note():
    rows = _rows()
    body = ct.render_export(
        rows, channel_name="Nina", platform="whatsapp",
        channel_id="23480@s.whatsapp.net", fmt="txt",
        stored=_stored(rows),
        opts={"since": 0.0, "until": 0.0, "limit": 1000},
        exported_ts=T0 + 200, subject="conversation")
    assert "bridge's remembered messages" in body
    assert "not the phone's full archive" in body


def test_render_channel_shape_unchanged():
    rows = _channel_rows()
    body = ct.render_export(
        rows, channel_name="Gold Signals", platform="telegram",
        channel_id="-100222", fmt="txt", stored=_stored(rows),
        opts={"since": 0.0, "until": 0.0, "limit": 1000},
        exported_ts=T0 + 200)
    assert body.startswith("Channel texts — Gold Signals")
    assert "Stored coverage:" in body
    assert "3 post(s)" in body
    assert "You (posted via Devon)" in body


# ── the adapter verbs the export reads through ────────────────


def _running_loop():
    import asyncio
    import threading
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    return loop, thread


def _stop_loop(loop, thread):
    loop.call_soon_threadsafe(loop.stop)
    thread.join(timeout=5)


def _tg_msg(mid, text, *, photo=False, mime=None, size=0,
            sender_id="", sender=None):
    media = None
    if photo:
        media = SimpleNamespace(photo=object(), document=None)
    elif mime:
        media = SimpleNamespace(
            photo=None,
            document=SimpleNamespace(mime_type=mime, size=size))
    return SimpleNamespace(
        id=int(mid),
        date=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
        raw_text=text, out=False, media=media, voice=None,
        sender_id=sender_id, sender=sender)


class _FakeTGClient:
    def __init__(self, messages):
        self._by_id = {str(m.id): m for m in messages}
        self.downloads = []

    async def iter_messages(self, entity, limit=20):
        for m in list(self._by_id.values())[:limit]:
            yield m

    async def get_messages(self, entity, ids=None):
        return self._by_id.get(str(ids))

    async def download_media(self, message, file=None):
        path = str(file)
        with open(path, "wb") as fh:
            fh.write(b"FAKE-IMAGE-BYTES")
        self.downloads.append(path)
        return path


def _tg_adapter(tmp_path, client):
    from nomorals.social.chat.telegram import TelegramAdapter
    ad = object.__new__(TelegramAdapter)
    ad._client = client
    ad._input_entity_cache = {"-100555": SimpleNamespace(),
                              "777": SimpleNamespace()}
    ad.media_in_groups = False
    ad.media_max_mb = 20.0
    loop, thread = _running_loop()
    ad._loop = loop
    return ad, loop, thread


def test_telegram_history_populates_sender(tmp_path):
    ada = SimpleNamespace(first_name="Ada", last_name="Lovelace",
                          username="ada")
    client = _FakeTGClient([
        _tg_msg("3", "third", sender_id="4242", sender=ada),
        _tg_msg("2", "second", sender_id="4242"),
        _tg_msg("1", "first", sender_id="777"),
    ])
    ad, loop, thread = _tg_adapter(tmp_path, client)
    try:
        ref = ChatRef(platform="telegram", chat_id="-100555",
                      kind=ChatKind.GROUP, title="Life Sim")
        rows = ad.history(ref, limit=10)
    finally:
        _stop_loop(loop, thread)
    assert [r.message_id for r in rows] == ["1", "2", "3"]
    assert rows[0].sender_id == "777"
    assert rows[1].sender_id == "4242"
    # a cached sender entity names the author; an uncached one
    # leaves the name blank (the export falls back to the id)
    assert rows[2].sender == "Ada Lovelace"
    assert rows[1].sender == ""


def test_telegram_download_gate_uses_chat_kind(tmp_path):
    client = _FakeTGClient([
        _tg_msg("7", "chart", photo=True),
    ])
    ad, loop, thread = _tg_adapter(tmp_path, client)
    try:
        dest = tmp_path / "dl"
        dest.mkdir()
        # a group pull respects the media_in_groups flood guard
        # (False here): the download is refused, never attempted
        ref = ChatRef(platform="telegram", chat_id="-100555",
                      kind=ChatKind.GROUP, title="Life Sim")
        assert ad.download_message_media(ref, "7", str(dest)) == ""
        assert client.downloads == []
        # the same file from a DM downloads fine
        ref = ChatRef(platform="telegram", chat_id="777",
                      kind=ChatKind.DM, title="Precious")
        path = ad.download_message_media(ref, "7", str(dest))
        assert path and os.path.exists(path)
    finally:
        _stop_loop(loop, thread)


class _FakeDCAuthor:
    def __init__(self, uid, name, bot=False):
        self.id = uid
        self.name = name
        self.bot = bot

    def __str__(self):
        return self.name


class _FakeDCMessage:
    def __init__(self, mid, author, content, ts):
        self.id = mid
        self.author = author
        self.content = content
        self.created_at = datetime.fromtimestamp(ts, tz=UTC)


class _FakeDCChannel:
    def __init__(self, messages):
        self._messages = list(messages)

    async def history(self, limit=20, oldest_first=True):
        rows = list(self._messages)
        if not oldest_first:
            rows = rows[::-1]
        for m in rows[:limit]:
            yield m


class _FakeDCBot:
    def __init__(self, channels):
        self._channels = dict(channels)

    async def fetch_channel(self, cid):
        return self._channels[int(cid)]

    async def fetch_user(self, uid):
        raise LookupError("no such user")


def _dc_adapter(tmp_path, bot, me_id="999"):
    from nomorals.social.chat.discord import DiscordAdapter
    ad = object.__new__(DiscordAdapter)
    ad._bot = bot
    ad._me = SimpleNamespace(id=me_id)
    loop, thread = _running_loop()
    ad._loop = loop
    return ad, loop, thread


def test_discord_history_include_own_and_bots(tmp_path):
    me = _FakeDCAuthor("999", "peacethefirst")
    ada = _FakeDCAuthor("111", "Ada")
    bot = _FakeDCAuthor("222", "HelperBot", bot=True)
    chan = _FakeDCChannel([
        _FakeDCMessage("1", ada, "hello", T0),
        _FakeDCMessage("2", me, "hi back", T0 + 60),
        _FakeDCMessage("3", bot, "beep", T0 + 120),
    ])
    ad, loop, thread = _dc_adapter(
        tmp_path, _FakeDCBot({555: chan}))
    try:
        ref = ChatRef(platform="discord", chat_id="555",
                      kind=ChatKind.DM, title="Ada")
        # the brain-context default is unchanged: inbound, human
        default = ad.history(ref, limit=10)
        assert [m.message_id for m in default] == ["1"]
        assert all(m.incoming for m in default)
        # the export shape keeps both sides + bots
        full = ad.history(ref, limit=10, include_own=True,
                          include_bots=True)
        assert [m.message_id for m in full] == ["1", "2", "3"]
        assert full[0].incoming is True
        assert full[1].incoming is False
        assert full[1].sender == "peacethefirst"
        assert full[2].sender == "HelperBot"
    finally:
        _stop_loop(loop, thread)


# ── the command (wave-F rig shape) ──────────────────────────


from nomorals.social.pairing import AccountRecord, PairingRegistry  # noqa: E402
from nomorals.social.personal import PersonalSurfaces, PersonalVault  # noqa: E402

WA_ACC = "whatsapp:2348012345678"
TG_ACC = "telegram:777000"
TG_DM = "777"
TG_GROUP = "-100555"
NL = "120363000111222333@newsletter"
TG_CHAN = "-100222333444"


class _FakeWA2:
    name = "whatsapp"

    def __init__(self, chats=(), history_rows=None):
        self._chats = list(chats)
        self._rows = dict(history_rows or {})

    def chats(self, limit=500):
        return list(self._chats)

    def groups(self, limit=100):
        return [c for c in self._chats if c.get("kind") == "group"]

    def history(self, chat, limit=20, *, include_own=False,
                include_bots=False):
        return list(self._rows.get(str(chat.chat_id), []))[:limit]


class _FakeTG2:
    name = "telegram"

    def __init__(self, history_rows=None, downloads=None):
        self._rows = dict(history_rows or {})
        self._downloads = dict(downloads or {})

    def history(self, chat, limit=20, *, include_own=False,
                include_bots=False):
        # the adapter's own entity resolution: a @handle names
        # the same chat as its bare form.
        key = str(chat.chat_id or chat.title or "")
        rows = self._rows.get(key)
        if rows is None:
            norm = key.lstrip("@").lower()
            for k, v in self._rows.items():
                if str(k).lstrip("@").lower() == norm:
                    rows = v
                    break
        return list(rows or [])[:limit]

    def download_message_media(self, chat, message_id, dest_dir):
        payload = self._downloads.get(str(message_id))
        if payload is None:
            return ""
        path = os.path.join(dest_dir, f"tg-{message_id}.png")
        with open(path, "wb") as fh:
            fh.write(payload)
        return path


class _FakeDC2:
    name = "discord"

    def __init__(self, history_rows=None, contacts=()):
        self._rows = dict(history_rows or {})
        self._contacts = list(contacts)

    def contacts(self, limit=20):
        return list(self._contacts)

    def history(self, chat, limit=20, *, include_own=False,
                include_bots=False):
        return list(self._rows.get(str(chat.chat_id), []))[:limit]


class _FakeDB:
    """Title index only: (chat_key -> title)."""

    def __init__(self, index=None):
        self._index = dict(index or {})

    def query(self, sql, params=()):
        return [{"chat_key": k, "title": t, "updated_at": 1.0}
                for k, t in self._index.items()]

    def execute(self, sql, params=()):
        return None


def _runtime(tmp_path, *, wa=None, tg=None, dc=None, db=None,
             saving=True):
    from nomorals.agents.partner.runtime_chatops import RuntimeChatOpsMixin
    from nomorals.agents.partner.runtime_provision import RuntimeProvisionMixin

    registry = PairingRegistry(tmp_path / "paired.json")
    vault = PersonalVault(tmp_path / "personal")
    personal = PersonalSurfaces(registry, vault)
    wa_rec = registry.upsert(AccountRecord(
        id=WA_ACC, platform="whatsapp", identity="2348012345678",
        status="linked", created_at=1.0))
    tg_rec = registry.upsert(AccountRecord(
        id=TG_ACC, platform="telegram", identity="777000",
        status="linked", created_at=1.0))
    registry.set_toggles(wa_rec.id, status_saving=saving)
    registry.set_toggles(tg_rec.id, status_saving=saving)
    files: list = []

    def fake_send_file(platform, chat, path, caption="",
                       name=""):
        if str(name).endswith(".zip"):
            with open(path, "rb") as fh:
                data = fh.read()
            entries = {}
            with zipfile.ZipFile(path) as zf:
                for info in zf.infolist():
                    entries[info.filename] = zf.read(info.filename)
            files.append({"platform": platform, "path": path,
                          "caption": caption, "name": name,
                          "zip_bytes": data, "entries": entries})
            return SimpleNamespace(ok=True, error="")
        with open(path, encoding="utf-8") as fh:
            body = fh.read()
        files.append({"platform": platform, "path": path,
                      "caption": caption, "name": name,
                      "body": body})
        return SimpleNamespace(ok=True, error="")

    class _RT(RuntimeChatOpsMixin, RuntimeProvisionMixin):
        pass

    rt = object.__new__(_RT)
    rt.context = SimpleNamespace(
        db=db,
        settings=SimpleNamespace(workspace_dir=str(tmp_path)))
    adapters = {"whatsapp": wa if wa is not None else _FakeWA2(),
                "telegram": tg if tg is not None else _FakeTG2()}
    if dc is not None:
        adapters["discord"] = dc
    rt.gateway = SimpleNamespace(adapters=adapters,
                                 send_file=fake_send_file)
    rt._pair_personal_svc = {"registry": registry,
                             "personal": personal}
    return rt, personal, vault, files


DM = ChatRef(platform="telegram", chat_id="777",
             kind=ChatKind.DM, title="Owner", peer="777")


def _cmd(rt, tail, chat=DM):
    msg = ChatMessage(chat=chat, incoming=True, text=tail,
                      sender="Owner", sender_id="777",
                      message_id="c1")
    return rt._control_chatops("convtexts", tail, msg)


def _tg_rows(conv="777"):
    return {
        conv: [
            _msg(text="hey, you there?", sender="Precious",
                 sender_id="777", message_id="11", ts=T0),
            _msg(text="yes — on my way", incoming=False,
                 message_id="12", ts=T0 + 60),
            _msg(text="look at this", sender="Precious",
                 sender_id="777", message_id="13", ts=T0 + 120,
                 media=[MediaRef(path="", kind="photo",
                                 mime="image/jpeg")]),
        ]}


def test_command_exports_tg_dm_as_file(tmp_path):
    rt, _personal, vault, files = _runtime(
        tmp_path, tg=_FakeTG2(_tg_rows(), downloads={"13": b"PNG"}),
        db=_FakeDB({"telegram:777": "Precious"}))
    out = _cmd(rt, "telegram:777")
    assert len(files) == 1
    assert files[0]["name"] == "precious-texts.zip"
    assert "3 message(s)" in out
    assert "1 image(s) bundled in the zip." in out
    entries = files[0]["entries"]
    assert "precious-texts.txt" in entries
    assert "media/003-13.png" in entries
    body = entries["precious-texts.txt"].decode()
    assert "Conversation texts — Precious" in body
    assert "hey, you there?" in body
    assert "yes — on my way" in body
    assert vault.journal(kind="conversation_texts_exported")


def test_command_exports_tg_group_as_file(tmp_path):
    rows = {
        TG_GROUP: [
            _msg(text="gm all", sender="Ada", sender_id="4242",
                 message_id="21", ts=T0,
                 chat=ChatRef(platform="telegram", chat_id=TG_GROUP,
                              kind=ChatKind.GROUP,
                              title="Life Sim")),
            _msg(text="gm Ada", incoming=False, message_id="22",
                 ts=T0 + 60,
                 chat=ChatRef(platform="telegram", chat_id=TG_GROUP,
                              kind=ChatKind.GROUP,
                              title="Life Sim")),
        ]}
    rt, _personal, _vault, files = _runtime(
        tmp_path, tg=_FakeTG2(rows),
        db=_FakeDB({"telegram:-100555": "Life Sim"}))
    out = _cmd(rt, "Life Sim")
    assert len(files) == 1
    assert "2 message(s)" in out
    body = files[0]["body"]
    assert "Conversation texts — Life Sim" in body
    assert "gm all" in body
    assert "] Ada\n" in body
    assert "] You\n" in body


def test_command_exports_wa_dm_from_bridge_history(tmp_path):
    media_file = tmp_path / "chart.png"
    media_file.write_bytes(b"\x89PNG\r\n")
    wa_rows = {
        "2348012345678@s.whatsapp.net": [
            _msg(text="nina here", sender="Nina",
                 sender_id="2348012345678", message_id="31",
                 ts=T0,
                 chat=ChatRef(platform="whatsapp",
                              chat_id="2348012345678@s.whatsapp.net",
                              kind=ChatKind.DM, title="Nina")),
            _msg(text="the chart", sender="Nina",
                 sender_id="2348012345678", message_id="32",
                 ts=T0 + 60,
                 media=[MediaRef(path=str(media_file),
                                 kind="image")],
                 chat=ChatRef(platform="whatsapp",
                              chat_id="2348012345678@s.whatsapp.net",
                              kind=ChatKind.DM, title="Nina")),
        ]}
    wa = _FakeWA2(
        chats=[{"id": "2348012345678@s.whatsapp.net",
                "title": "Nina", "kind": "dm", "last_ts": T0}],
        history_rows=wa_rows)
    rt, _personal, _vault, files = _runtime(tmp_path, wa=wa)
    out = _cmd(rt, "Nina")
    assert len(files) == 1
    assert files[0]["name"] == "nina-texts.zip"
    assert "2 message(s)" in out
    assert "bridge's remembered messages" in files[0]["entries"][
        "nina-texts.txt"].decode()
    assert "media/002-32.png" in files[0]["entries"]


def test_command_exports_discord_dm_including_own(tmp_path):
    dc_rows = {
        "555": [
            _msg(text="hello", sender="Ada", sender_id="111",
                 message_id="41", ts=T0,
                 chat=ChatRef(platform="discord", chat_id="555",
                              kind=ChatKind.DM, title="Ada")),
            _msg(text="hi back", incoming=False,
                 sender="peacethefirst", sender_id="999",
                 message_id="42", ts=T0 + 60,
                 chat=ChatRef(platform="discord", chat_id="555",
                              kind=ChatKind.DM, title="Ada")),
            _msg(text="beep", sender="HelperBot",
                 sender_id="222", message_id="43", ts=T0 + 120,
                 chat=ChatRef(platform="discord", chat_id="555",
                              kind=ChatKind.DM, title="Ada")),
        ]}
    dc = _FakeDC2(
        history_rows=dc_rows,
        contacts=[{"id": "111", "name": "Ada", "tag": "Ada",
                   "dm_id": "555", "last": 1}])
    rt, _personal, _vault, files = _runtime(tmp_path, dc=dc)
    out = _cmd(rt, "Ada")
    assert len(files) == 1
    assert "3 message(s)" in out
    body = files[0]["body"]
    assert "hello" in body and "hi back" in body and "beep" in body
    assert "] You\n" in body


def test_command_bare_opens_picker_this_exports_current(tmp_path):
    rt, _personal, _vault, files = _runtime(
        tmp_path, tg=_FakeTG2(_tg_rows()))
    # bare = the channel+group picker (empty stores here, so
    # the honest empty line; the full picker is pinned in
    # test_convtxt_picker.py) — it pulls nothing itself
    out = _cmd(rt, "")
    assert files == []
    text = out if isinstance(out, str) else out.text
    assert "no channels or groups" in text.lower()
    # this = the chat it was typed in, as bare used to mean
    out = _cmd(rt, "this")
    assert len(files) == 1
    assert "3 message(s)" in out
    assert "Conversation texts — Owner" in files[0]["body"]


def test_command_username_fallback_resolves_via_adapter(tmp_path):
    rt, _personal, _vault, files = _runtime(
        tmp_path, tg=_FakeTG2({"precious": [
            _msg(text="hey", sender="Precious", sender_id="777",
                 message_id="11", ts=T0)]}))
    out = _cmd(rt, "@precious")
    assert len(files) == 1
    assert "1 message(s)" in out
    # an unresolvable @name falls back to the resolver's line
    out = _cmd(rt, "@ghost")
    assert len(files) == 1
    assert "no chat matches" in out


def test_command_unknown_conversation_is_honest(tmp_path):
    rt, _personal, _vault, files = _runtime(tmp_path)
    out = _cmd(rt, "Nobody Here")
    assert files == []
    assert "no chat matches" in out


def test_command_ambiguity_is_never_guessed(tmp_path):
    wa = _FakeWA2(chats=[
        {"id": "111@g.us", "title": "Gold Group", "kind": "group",
         "last_ts": T0},
        {"id": "222@g.us", "title": "Gold Group", "kind": "group",
         "last_ts": T0}])
    rt, _personal, _vault, files = _runtime(tmp_path, wa=wa)
    out = _cmd(rt, "Gold Group")
    assert files == []
    assert "more than one chat" in out


def test_command_channel_redirects_to_channeltexts(tmp_path):
    wa = _FakeWA2(chats=[
        {"id": NL, "title": "Gold Signals", "kind": "channel",
         "last_ts": T0}])
    rt, personal, _vault, files = _runtime(tmp_path, wa=wa)
    out = _cmd(rt, "Gold Signals")
    assert files == []
    assert "/channeltexts" in out
    # a Telegram id the vault knows as a channel redirects too
    personal.observe_channel_text(
        "telegram", channel_id=TG_CHAN, channel_name="Gold Signals",
        text="tg post one", source_id="11", ts=T0)
    rt, _personal, _vault, files = _runtime(tmp_path)
    out = _cmd(rt, TG_CHAN)
    assert files == []
    assert "/channeltexts" in out


def test_command_no_adapter_is_honest(tmp_path):
    rt, _personal, _vault, files = _runtime(tmp_path)
    out = _cmd(rt, "discord:555")
    assert files == []
    assert "no Discord surface" in out


def test_command_empty_history_is_honest(tmp_path):
    rt, _personal, _vault, files = _runtime(tmp_path)
    out = _cmd(rt, "telegram:777")
    assert files == []
    assert "nothing to export" in out
    assert "777" in out


def test_command_window_and_format(tmp_path):
    # the rows span three days, so a --since date can keep
    # exactly the last one (a same-day window cannot split
    # rows — --since is day-granular).
    rows = {TG_DM: [
        _msg(text="hey, you there?", sender="Precious",
             sender_id="777", message_id="11", ts=T0),
        _msg(text="yes — on my way", incoming=False,
             message_id="12", ts=T0 + DAY),
        _msg(text="look at this", sender="Precious",
             sender_id="777", message_id="13", ts=T0 + 2 * DAY,
             media=[MediaRef(path="", kind="photo",
                             mime="image/jpeg")]),
    ]}
    rt, _personal, _vault, files = _runtime(
        tmp_path, tg=_FakeTG2(rows))
    since = datetime.fromtimestamp(
        T0 + 2 * DAY, tz=UTC).strftime("%Y-%m-%d")
    out = _cmd(rt, f"telegram:777 --since {since} --format csv")
    assert len(files) == 1
    assert files[0]["name"] == "precious-texts.csv"
    assert "1 message(s)" in out
    assert "look at this" in files[0]["body"]
    assert "hey, you there?" not in files[0]["body"]


def test_command_media_download_failure_is_honest(tmp_path):
    rt, _personal, _vault, files = _runtime(
        tmp_path, tg=_FakeTG2(_tg_rows(), downloads={}))
    out = _cmd(rt, "telegram:777")
    assert len(files) == 1
    # no images bundled -> the plain file, not a zip
    assert files[0]["name"] == "precious-texts.txt"
    assert "could not be downloaded" in out
    assert "look at this" in files[0]["body"]


def test_command_pull_depth_is_the_read_depth(tmp_path):
    rows = {TG_DM: [_msg(text=f"m{i}", sender="Precious",
                         sender_id="777", message_id=str(i),
                         ts=T0 + i)
                    for i in range(5)]}
    tg = _FakeTG2(rows)
    rt, _personal, _vault, files = _runtime(tmp_path, tg=tg)
    out = _cmd(rt, "telegram:777 --pull 2")
    assert len(files) == 1
    assert "2 message(s)" in out
    assert "m0" in files[0]["body"] and "m1" in files[0]["body"]
    assert "m4" not in files[0]["body"]


# ── resolution: Discord DMs join the shared resolver ──────────


def test_resolver_consults_discord_contacts():
    from nomorals.partner.chat_targets import resolve_chat_target

    class _DC:
        name = "discord"

        def contacts(self, limit=20):
            return [{"id": "111", "name": "Ada", "tag": "Ada",
                     "dm_id": "555", "last": 1}]

    res = resolve_chat_target(
        "Ada", current_key="telegram:777", current_title="Owner",
        current_platform="telegram", db=None, adapters=[_DC()])
    assert res.resolved
    assert res.key == "discord:555"
    assert res.title == "Ada"


# ── registry ──────────────────────────────────────────────────


def test_registry_convtexts():
    from nomorals.social.chat import control
    from nomorals.social.chat.chatops import CHATOPS_COMMANDS

    kind = "convtexts"
    assert kind in CHATOPS_COMMANDS
    assert kind in control.CONTROL_COMMANDS
    assert kind in control.COMMAND_DETAILS
    assert kind in control.LIST_ONELINERS
    assert any(kind in kinds for _, kinds in control.LIST_GROUPS)
    assert kind not in control.PUBLIC_COMMANDS
    assert kind not in control.GAME_COMMANDS
    assert control.caller_may_run(kind, is_owner=True)
    assert not control.caller_may_run(kind, is_owner=False)
