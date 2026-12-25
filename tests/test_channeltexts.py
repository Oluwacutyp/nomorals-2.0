"""/channeltexts — pull a channel's stored texts as a FILE
(owner ask 2026-11-08 01:31 + file delivery 01:34).

Pins, by layer:

* the vault reader/index over the channel kinds: WhatsApp
  sweep rows (text + media, captions kept — G4), Telegram
  archive rows, missed rows, the owner's own posts (full text
  kept — G5's journal half), oldest → newest;
* the Telegram archive writer at the sighting funnel: gated
  on status_saving, deduped across restarts, failure-isolated,
  and the 2026-11-02 posture intact (the post reaches no
  brain, no memory, no reply — the archive is a store the
  owner pulls from, nothing reads it back into the brain);
* the export builder: txt/md/csv shapes, window + latest-cap,
  coverage honesty in the header (stored span next to the
  exported window; the Telegram archive's start named);
* the command end-to-end over the wave-F rig: resolution
  across both platforms, ambiguity answered never guessed,
  empty results carrying the store's real coverage and the
  saving toggle's state in words, --pull backfilling from
  the userbot history verb, the file delivered through
  gateway.send_file and the export journaled;
* the published ring keeps the full text beside its label
  (G5); the sweep asks the adapter for its full 50-post
  window (G2).
"""

from __future__ import annotations

import os
import sys
import time
import zipfile
from datetime import UTC, datetime
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from nomorals.social.chat import channeltexts as ct  # noqa: E402
from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef, MediaRef  # noqa: E402
from nomorals.social.pairing import AccountRecord, PairingRegistry  # noqa: E402
from nomorals.social.personal import PersonalSurfaces, PersonalVault  # noqa: E402

WA_ACC = "whatsapp:2348012345678"
TG_ACC = "telegram:777000"
NL = "120363000111222333@newsletter"      # a WhatsApp channel
TG_CHAN = "-100222333444"                 # a Telegram channel

T0 = 1762000000.0                          # a fixed past instant
DAY = 86400.0


def make_personal(tmp_path, *, wa_saving=True, tg_saving=True):
    registry = PairingRegistry(tmp_path / "paired.json")
    vault = PersonalVault(tmp_path / "personal")
    personal = PersonalSurfaces(registry, vault)
    wa = registry.upsert(AccountRecord(
        id=WA_ACC, platform="whatsapp", identity="2348012345678",
        status="linked", created_at=1.0))
    tg = registry.upsert(AccountRecord(
        id=TG_ACC, platform="telegram", identity="777000",
        status="linked", created_at=1.0))
    registry.set_toggles(wa.id, status_saving=wa_saving)
    registry.set_toggles(tg.id, status_saving=tg_saving)
    return personal, registry, vault, wa, tg


def seed_wa(personal, tmp_path):
    """Two text posts, one captioned media post and one own
    post on the WhatsApp channel, through the real observe
    path with fetcher-shaped inputs."""
    media_file = tmp_path / "chart.png"
    media_file.write_bytes(b"\x89PNG\r\n")
    personal.observe_channel_post(
        "whatsapp", channel_id=NL, channel_name="Gold Signals",
        text="gold update one", source_id="s1", ts=T0)
    personal.observe_channel_post(
        "whatsapp", channel_id=NL, channel_name="Gold Signals",
        text="gold update two", source_id="s2", ts=T0 + DAY)
    personal.observe_channel_post(
        "whatsapp", channel_id=NL, channel_name="Gold Signals",
        text="chart caption here",
        media=[{"path": str(media_file), "kind": "photo"}],
        source_id="s3", ts=T0 + 2 * DAY)
    personal.note_channel_posted(
        "whatsapp", account_id=WA_ACC, channel_id=NL,
        channel_name="Gold Signals",
        text="my own announcement " + "x" * 250,
        source_id="own1", ts=T0 + 3 * DAY)


def seed_tg(personal):
    personal.observe_channel_text(
        "telegram", channel_id=TG_CHAN, channel_name="Gold Signals",
        text="tg post one", source_id="11", ts=T0 + 3600)
    personal.observe_channel_text(
        "telegram", channel_id=TG_CHAN, channel_name="Gold Signals",
        text="", media_kind="photo", source_id="12",
        ts=T0 + DAY + 3600)


# ── the archive writer (store level) ─────────────────────────


def test_tg_archive_writes_row_when_saving_on(tmp_path):
    personal, _r, vault, _wa, tg = make_personal(tmp_path)
    out = personal.observe_channel_text(
        "telegram", channel_id=TG_CHAN, channel_name="Gold Signals",
        text="hello channel", source_id="42", ts=T0)
    assert len(out) == 1
    row = out[0]
    assert row["kind"] == "tg_channel_post"
    assert row["platform"] == "telegram"
    assert row["account"] == tg.id
    assert row["counterpart_id"] == TG_CHAN
    assert row["poster_name"] == "Gold Signals"
    assert row["text"] == "hello channel"
    assert row["media_kind"] == "text"
    assert vault.journal(tg.id, "tg_channel_post") == [row]


def test_tg_archive_gated_on_status_saving(tmp_path):
    personal, _r, vault, _wa, tg = make_personal(
        tmp_path, tg_saving=False)
    out = personal.observe_channel_text(
        "telegram", channel_id=TG_CHAN, channel_name="Gold Signals",
        text="hello channel", source_id="42", ts=T0)
    assert out == []
    assert vault.journal(tg.id, "tg_channel_post") == []


def test_tg_archive_dedupes_across_restarts(tmp_path):
    personal, registry, vault, _wa, _tg = make_personal(tmp_path)
    personal.observe_channel_text(
        "telegram", channel_id=TG_CHAN, channel_name="Gold Signals",
        text="once only", source_id="42", ts=T0)
    # a fresh surface over the same vault: the seen set seeds
    # from the journal, so a redelivery writes nothing
    again = PersonalSurfaces(registry, vault)
    out = again.observe_channel_text(
        "telegram", channel_id=TG_CHAN, channel_name="Gold Signals",
        text="once only", source_id="42", ts=T0)
    assert out == []
    assert len(vault.journal(kind="tg_channel_post")) == 1


def test_tg_archive_media_only_post_keeps_a_row(tmp_path):
    personal, _r, _v, _wa, _tg = make_personal(tmp_path)
    out = personal.observe_channel_text(
        "telegram", channel_id=TG_CHAN, channel_name="Gold Signals",
        text="", media_kind="video", source_id="7", ts=T0)
    assert len(out) == 1
    assert out[0]["media_kind"] == "video"
    # a post with neither text nor media is not a post at all
    assert personal.observe_channel_text(
        "telegram", channel_id=TG_CHAN, channel_name="Gold Signals",
        text="", source_id="8", ts=T0) == []


def test_wa_media_post_keeps_its_caption(tmp_path):
    personal, _r, vault, wa, _tg = make_personal(tmp_path)
    media_file = tmp_path / "clip.mp4"
    media_file.write_bytes(b"\x00\x00")
    personal.observe_channel_post(
        "whatsapp", channel_id=NL, channel_name="Gold Signals",
        text="the caption is text too",
        media=[{"path": str(media_file), "kind": "video"}],
        source_id="m1", ts=T0)
    rows = [r for r in vault.journal(wa.id, "channel_post")
            if r.get("source_id") == "m1"]
    assert len(rows) == 1
    assert rows[0]["text"] == "the caption is text too"
    assert rows[0]["media_kind"] == "video"


def test_own_post_journal_keeps_full_text(tmp_path):
    personal, _r, vault, wa, _tg = make_personal(tmp_path)
    long_text = "announcement " + "y" * 400
    personal.note_channel_posted(
        "whatsapp", account_id=wa.id, channel_id=NL,
        channel_name="Gold Signals", text=long_text,
        source_id="o1", ts=T0)
    rows = vault.journal(wa.id, "channel_posted")
    assert rows[0]["text"] == long_text


def test_toggle_activity_counts_channel_saves(tmp_path):
    personal, _r, _v, _wa, tg = make_personal(tmp_path)
    assert personal.toggle_activity(tg.id).get(
        "status_saving") is None
    personal.observe_channel_text(
        "telegram", channel_id=TG_CHAN, channel_name="Gold Signals",
        text="proof of life", source_id="1", ts=T0)
    assert personal.toggle_activity(tg.id)["status_saving"] == T0


# ── the vault reader / index ────────────────────────────────


def test_channel_index_and_reader(tmp_path):
    personal, _r, vault, _wa, _tg = make_personal(tmp_path)
    seed_wa(personal, tmp_path)
    seed_tg(personal)
    index = {(s["platform"], s["channel_id"]): s
             for s in vault.channel_index()}
    wa_slot = index[("whatsapp", NL)]
    assert wa_slot["channel_name"] == "Gold Signals"
    assert wa_slot["text"] == 2 and wa_slot["media"] == 1
    assert wa_slot["own"] == 1 and wa_slot["missed"] == 0
    assert wa_slot["first_ts"] == T0
    assert wa_slot["last_ts"] == T0 + 3 * DAY
    tg_slot = index[("telegram", TG_CHAN)]
    assert tg_slot["text"] == 1 and tg_slot["media"] == 1

    rows = vault.channel_texts(platform="whatsapp",
                               channel_id=NL)
    assert [r["source_id"] for r in rows] == \
        ["s1", "s2", "s3", "own1"]          # oldest → newest
    texts = [r.get("text") for r in rows]
    assert texts[2] == "chart caption here"
    assert texts[3].startswith("my own announcement")


def test_reader_matches_own_post_by_name(tmp_path):
    """An own Telegram post journaled under its @name ref is
    still the channel's row once the channel is resolved."""
    personal, _r, vault, _wa, tg = make_personal(tmp_path)
    seed_tg(personal)
    personal.note_channel_posted(
        "telegram", account_id=tg.id, channel_id="@goldsignals",
        channel_name="Gold Signals", text="posted from the queue",
        source_id="99", ts=T0 + 2 * DAY)
    rows = vault.channel_texts(platform="telegram",
                               channel_id=TG_CHAN,
                               channel_name="Gold Signals")
    assert [r["source_id"] for r in rows] == ["11", "12", "99"]
    assert rows[-1]["text"] == "posted from the queue"


# ── the export builder (pure) ───────────────────────────────


def _rows(tmp_path):
    personal, _r, vault, _wa, _tg = make_personal(tmp_path)
    seed_wa(personal, tmp_path)
    return vault.channel_texts(platform="whatsapp", channel_id=NL)


def test_parse_tail_forms():
    query, opts, err = ct.parse_tail("Gold Signals --days 7")
    assert (query, err) == ("Gold Signals", "")
    assert opts["days"] == 7 and opts["since"] > 0
    query, opts, err = ct.parse_tail("--format md Gold Signals")
    assert query == "Gold Signals" and opts["format"] == "md"
    query, opts, err = ct.parse_tail("Gold Signals --pull")
    assert opts["pull"] == ct.DEFAULT_PULL
    query, opts, err = ct.parse_tail("Gold Signals --pull 25")
    assert opts["pull"] == 25
    _q, _o, err = ct.parse_tail("Gold Signals --format pdf")
    assert "txt, md or csv" in err
    _q, _o, err = ct.parse_tail("Gold Signals --bogus 1")
    assert "unknown option" in err
    _q, _o, err = ct.parse_tail("Gold Signals --days nope")
    assert "--days" in err


def test_render_txt_shape_and_coverage(tmp_path):
    rows = _rows(tmp_path)
    stored = ct.coverage(rows)
    body = ct.render_export(
        rows, channel_name="Gold Signals", platform="whatsapp",
        channel_id=NL, fmt="txt", stored=stored,
        opts={"since": 0.0, "until": 0.0, "limit": 1000},
        exported_ts=T0 + 4 * DAY)
    assert "Channel texts — Gold Signals" in body
    assert "Stored coverage: 4 stored post(s)" in body
    assert "gold update one" in body
    assert "chart caption here" in body
    assert "[photo — saved file:" in body
    assert "You (posted via Devon)" in body
    assert "my own announcement" in body


def test_render_md_and_csv(tmp_path):
    rows = _rows(tmp_path)
    stored = ct.coverage(rows)
    opts = {"since": 0.0, "until": 0.0, "limit": 1000}
    md = ct.render_export(
        rows, channel_name="Gold Signals", platform="whatsapp",
        channel_id=NL, fmt="md", stored=stored, opts=opts,
        exported_ts=T0)
    assert md.startswith("# Channel texts — Gold Signals")
    assert "## " in md and "gold update two" in md
    csv_body = ct.render_export(
        rows, channel_name="Gold Signals", platform="whatsapp",
        channel_id=NL, fmt="csv", stored=stored, opts=opts,
        exported_ts=T0)
    lines = csv_body.strip().splitlines()
    assert lines[0].startswith("ts,datetime,sender,kind")
    assert len(lines) == 5
    assert any("chart caption here" in ln for ln in lines)


def test_render_tg_header_names_archive_start(tmp_path):
    personal, _r, vault, _wa, _tg = make_personal(tmp_path)
    seed_tg(personal)
    rows = vault.channel_texts(platform="telegram",
                               channel_id=TG_CHAN)
    body = ct.render_export(
        rows, channel_name="Gold Signals", platform="telegram",
        channel_id=TG_CHAN, fmt="txt", stored=ct.coverage(rows),
        opts={"since": 0.0, "until": 0.0, "limit": 1000},
        exported_ts=T0 + 9 * DAY)
    assert "was not stored" in body
    assert "before this archive" in body
    assert "tg post one" in body
    assert "[photo — the post's media itself is not in the" \
        " archive]" in body


def test_filter_window_and_latest_cap(tmp_path):
    rows = _rows(tmp_path)
    windowed = ct.filter_rows(
        rows, {"since": T0 + DAY, "until": 0.0, "limit": 1000})
    assert [r["source_id"] for r in windowed] == \
        ["s2", "s3", "own1"]
    capped = ct.filter_rows(
        rows, {"since": 0.0, "until": 0.0, "limit": 2})
    assert [r["source_id"] for r in capped] == ["s3", "own1"]


# ── the sighting funnel (full runtime, posture rig shape) ───


def _wait_rows(personal, count, timeout=10.0):
    import time as _time

    deadline = _time.monotonic() + timeout
    rows = []
    while _time.monotonic() < deadline:
        rows = personal.vault.journal(kind="tg_channel_post")
        if len(rows) >= count:
            return rows
        _time.sleep(0.05)
    return rows


def _posture_rig(tmp_path):
    from nomorals.agents.context import build_context
    from nomorals.agents.partner_runtime import PartnerRuntime
    from nomorals.core.config import load_settings

    settings = load_settings(overrides={
        "home": str(tmp_path),
        "partner.platforms": "local",
        "chat.local_enabled": "true",
    })
    context = build_context(settings, with_executor=False,
                            with_tools=False)

    class _Router:
        def chat(self, *a, **k):
            raise AssertionError("the brain must not be called "
                                 "for a channel post")

    context.router = _Router()
    sends: list = []

    class _Gateway:
        adapters: dict = {}
        dry_run = False

        def status(self):
            return {"local": {"running_in_session": True}}

        def set_rate_limit(self, *a, **k):
            return None

        def typing(self, *a, **k):
            return True

        def send(self, platform, chat, text, **kw):
            sends.append(text)
            return SimpleNamespace(ok=True)

    runtime = PartnerRuntime(context, gateway=_Gateway())
    return runtime, sends


def _tg_channel_msg(text="big announcement everyone", mid="42"):
    return ChatMessage(
        chat=ChatRef(platform="telegram", chat_id=TG_CHAN,
                     kind=ChatKind.CHANNEL, title="Gold Signals"),
        incoming=True, text=text, sender="channel",
        sender_id="", message_id=mid, ts=T0)


def test_funnel_archives_tg_post_and_posture_holds(tmp_path):
    runtime, sends = _posture_rig(tmp_path)
    svc = runtime._pairing_personal()
    registry, personal = svc["registry"], svc["personal"]
    rec = registry.upsert(AccountRecord(
        id=TG_ACC, platform="telegram", identity="777000",
        status="linked", created_at=1.0))
    registry.set_toggles(rec.id, status_saving=True)
    runtime._process_inner(_tg_channel_msg())
    assert sends == []                      # silence, as ever
    # Archive rides the background channel beat (wave 49: network
    # drive off the message path) — wait for it to land.
    rows = _wait_rows(personal, 1)
    assert len(rows) == 1
    assert rows[0]["text"] == "big announcement everyone"
    assert rows[0]["counterpart_id"] == TG_CHAN
    assert rows[0]["poster_name"] == "Gold Signals"
    assert rows[0]["account"] == TG_ACC
    # and the post fed nothing else in the vault
    assert {r["kind"] for r in personal.vault.journal()} == \
        {"tg_channel_post"}


def test_funnel_archives_nothing_when_saving_off(tmp_path):
    runtime, sends = _posture_rig(tmp_path)
    svc = runtime._pairing_personal()
    svc["registry"].upsert(AccountRecord(
        id=TG_ACC, platform="telegram", identity="777000",
        status="linked", created_at=1.0))
    # status_saving stays off (the default)
    runtime._process_inner(_tg_channel_msg())
    assert sends == []
    assert svc["personal"].vault.journal(
        kind="tg_channel_post") == []


def test_funnel_archive_failure_never_breaks_the_funnel(tmp_path):
    runtime, sends = _posture_rig(tmp_path)
    svc = runtime._pairing_personal()
    rec = svc["registry"].upsert(AccountRecord(
        id=TG_ACC, platform="telegram", identity="777000",
        status="linked", created_at=1.0))
    svc["registry"].set_toggles(rec.id, status_saving=True)

    def _boom(*a, **k):
        raise RuntimeError("vault on fire")

    svc["personal"].observe_channel_text = _boom
    runtime._process_inner(_tg_channel_msg())   # must not raise
    assert sends == []


# ── the command (wave-F rig shape) ──────────────────────────


class _FakeWA:
    def __init__(self, channels=()):
        self._channels = list(channels)

    def chats(self, limit=500):
        return list(self._channels)


class _FakeTG:
    def __init__(self, history_rows=(), downloads=None):
        self._history = list(history_rows)
        # message_id -> bytes to "download", or None to fail it
        self._downloads = dict(downloads or {})

    def history(self, chat, limit=20):
        return list(self._history)[:limit]

    def download_message_media(self, chat, message_id, dest_dir):
        payload = self._downloads.get(str(message_id))
        if payload is None:
            return ""
        path = os.path.join(dest_dir, f"tg-{message_id}.png")
        with open(path, "wb") as fh:
            fh.write(payload)
        return path


def _runtime(tmp_path, *, wa=None, tg=None, saving=True):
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
        db=None,
        settings=SimpleNamespace(workspace_dir=str(tmp_path)))
    rt.gateway = SimpleNamespace(
        adapters={"whatsapp": wa if wa is not None else _FakeWA(),
                  "telegram": tg if tg is not None else _FakeTG()},
        send_file=fake_send_file)
    rt._pair_personal_svc = {"registry": registry,
                             "personal": personal}
    return rt, personal, vault, files


DM = ChatRef(platform="telegram", chat_id="777",
             kind=ChatKind.DM, title="Owner", peer="777")


def _cmd(rt, tail):
    msg = ChatMessage(chat=DM, incoming=True, text=tail,
                      sender="Owner", sender_id="777",
                      message_id="c1")
    return rt._control_chatops("channeltexts", tail, msg)


def test_command_exports_wa_channel_as_file(tmp_path):
    # DELIBERATE (2026-12-06, images bundle): seed_wa includes a
    # real media file, so this export now arrives as a ZIP holding
    # the texts file + the bundled image — the plain-file shape
    # below is the no-images case, covered by the TG pull test.
    rt, personal, vault, files = _runtime(tmp_path)
    seed_wa(personal, tmp_path)
    out = _cmd(rt, "Gold Signals")
    assert len(files) == 1
    assert files[0]["name"] == "gold-signals-texts.zip"
    entries = files[0]["entries"]
    assert "gold-signals-texts.txt" in entries
    assert "media/003-s3.png" in entries
    body = entries["gold-signals-texts.txt"].decode("utf-8")
    assert "gold update one" in body
    assert "gold update two" in body
    assert "chart caption here" in body
    assert "my own announcement" in body
    assert "[photo — in the bundle as media/003-s3.png]" in body
    assert "4 post(s) in gold-signals-texts.zip" in out
    assert "Stored coverage: 4 stored post(s)" in out
    # the export itself is journaled
    kinds = [r["kind"] for r in vault.journal()]
    assert "channel_texts_exported" in kinds


def test_command_ambiguity_is_answered_never_guessed(tmp_path):
    rt, personal, _v, files = _runtime(tmp_path)
    seed_wa(personal, tmp_path)
    seed_tg(personal)
    out = _cmd(rt, "Gold Signals")
    assert "more than one channel answers" in out
    assert "WhatsApp" in out and "Telegram" in out
    assert files == []
    out = _cmd(rt, "tg:Gold Signals")
    assert len(files) == 1
    assert "tg post one" in files[0]["body"]
    out = _cmd(rt, "wa:Gold Signals")
    assert len(files) == 2
    # DELIBERATE (2026-12-06, images bundle): the WA export is a
    # ZIP now; the texts ride inside it.
    assert "gold update one" in files[1]["entries"][
        "gold-signals-texts.txt"].decode("utf-8")


def test_command_resolves_jid_directly(tmp_path):
    rt, personal, _v, files = _runtime(tmp_path)
    seed_wa(personal, tmp_path)
    _cmd(rt, NL)
    assert len(files) == 1
    # DELIBERATE (2026-12-06, images bundle): the WA export is a
    # ZIP now; the texts ride inside it.
    assert "gold update two" in files[0]["entries"][
        "gold-signals-texts.txt"].decode("utf-8")


def test_command_unknown_channel_lists_stored(tmp_path):
    rt, personal, _v, files = _runtime(tmp_path)
    seed_wa(personal, tmp_path)
    out = _cmd(rt, "No Such Place")
    assert "no channel here answers" in out
    assert "Gold Signals" in out
    assert files == []


def test_command_empty_window_reports_coverage(tmp_path):
    rt, personal, _v, files = _runtime(tmp_path)
    seed_wa(personal, tmp_path)
    out = _cmd(rt, "Gold Signals --days 0 --since 2030-01-01")
    assert "nothing in that window" in out
    assert "4 stored post(s)" in out
    assert files == []


def test_command_saving_off_names_the_toggle(tmp_path):
    rt, _p, _v, files = _runtime(tmp_path, saving=False)
    out = _cmd(rt, NL)
    assert "status_saving is off" in out
    assert WA_ACC in out
    assert files == []
    out = _cmd(rt, TG_CHAN)
    assert "status_saving is off" in out
    assert TG_ACC in out


def test_command_limit_notes_truncation(tmp_path):
    rt, personal, _v, files = _runtime(tmp_path)
    seed_wa(personal, tmp_path)
    out = _cmd(rt, "Gold Signals --limit 2")
    # DELIBERATE (2026-12-06, images bundle): the WA export is a
    # ZIP now; the texts ride inside it.
    body = files[0]["entries"]["gold-signals-texts.txt"].decode(
        "utf-8")
    assert "gold update one" not in body
    assert "chart caption here" in body
    assert "latest 2 of 4" in out


def test_command_formats(tmp_path):
    # DELIBERATE (2026-12-06, images bundle): seed_wa includes a
    # real media file, so the md/csv exports also arrive as ZIPs
    # now; the inner files keep their formats.
    rt, personal, _v, files = _runtime(tmp_path)
    seed_wa(personal, tmp_path)
    _cmd(rt, "Gold Signals --format md")
    assert files[0]["name"].endswith(".zip")
    assert files[0]["entries"]["gold-signals-texts.md"].decode(
        "utf-8").startswith("# Channel texts")
    _cmd(rt, "Gold Signals --format csv")
    assert files[1]["name"].endswith(".zip")
    assert files[1]["entries"]["gold-signals-texts.csv"].decode(
        "utf-8").startswith("ts,datetime")


def test_command_pull_backfills_from_history(tmp_path):
    history = [
        ChatMessage(
            chat=ChatRef(platform="telegram", chat_id=TG_CHAN,
                         kind=ChatKind.CHANNEL,
                         title="Gold Signals"),
            incoming=True, text="an older post", sender="channel",
            message_id="5", ts=T0 - DAY),
        ChatMessage(
            chat=ChatRef(platform="telegram", chat_id=TG_CHAN,
                         kind=ChatKind.CHANNEL,
                         title="Gold Signals"),
            incoming=True, text="a newer old post",
            sender="channel", message_id="6", ts=T0 - 3600),
    ]
    rt, personal, vault, files = _runtime(
        tmp_path, tg=_FakeTG(history))
    out = _cmd(rt, f"{TG_CHAN} --pull")
    assert "Pulled 2 more post(s)" in out
    body = files[0]["body"]
    assert "an older post" in body and "a newer old post" in body
    assert len(vault.journal(kind="tg_channel_post")) == 2
    # a second pull writes nothing twice (dedupe by source id)
    out = _cmd(rt, f"{TG_CHAN} --pull")
    assert "Pulled 0 more post(s)" in out
    assert len(vault.journal(kind="tg_channel_post")) == 2


def test_command_pull_on_whatsapp_names_the_sweep(tmp_path):
    rt, personal, _v, files = _runtime(tmp_path)
    seed_wa(personal, tmp_path)
    out = _cmd(rt, "Gold Signals --pull")
    assert len(files) == 1
    assert "saving sweep" in out


# ── G5: the published ring keeps the full text ──────────────


def test_published_ring_keeps_full_text_beside_label(tmp_path):
    from nomorals.social.chat.group_surface import GroupStore, GroupSurface

    surface = GroupSurface(
        GroupStore(tmp_path / "g.json").load())
    key = "telegram-bot:-100222"
    surface.note_channel_seen(key, title="Gold Signals")
    surface.note_bot_admin(key, True)
    assert surface.claim_state(key)["claimed"]
    long_text = "full announcement body " + "z" * 200
    surface.channel_enqueue(key, {
        "kind": "once", "text": long_text,
        "due": time.time() - 5000, "source": "dm"})
    sent = []

    def _send(text, entry):
        sent.append(text)
        return True, "m1"

    posts = surface.channel_cycle(key, now=time.time(),
                                  send=_send, force=True)
    assert len(posts) == 1
    record = surface.channel_posts(key)[0]
    assert record["text"] == sent[0]
    assert long_text in record["text"]
    assert record["label"] == long_text[:60]


# ── G2: the sweep asks for the adapter's full window ────────


def test_channel_fetcher_requests_full_depth(tmp_path):
    from nomorals.agents.partner.runtime_provision import RuntimeProvisionMixin

    seen = {}

    class _Adapter:
        def fetch_channel_posts(self, channels=None, *, count=10):
            seen["count"] = count
            return []

    class _RT(RuntimeProvisionMixin):
        pass

    rt = object.__new__(_RT)
    rt.gateway = SimpleNamespace(adapters={"whatsapp": _Adapter()})
    # the fetcher closure lives inside _pairing_personal; drive
    # it through a built bundle instead of re-implementing it
    rt.context = SimpleNamespace(
        settings=SimpleNamespace(
            workspace_dir=str(tmp_path),
            chat=SimpleNamespace(telegram_api_id="",
                                 telegram_api_hash="")))
    svc = rt._pairing_personal()
    out = svc["personal"].channel_fetcher(
        SimpleNamespace(id=WA_ACC))
    assert out == []
    assert seen["count"] == 50


# ── catalog (the wave-F parity suites pin the rest) ─────────


def test_catalog_registration():
    from nomorals.social.chat import control
    from nomorals.social.chat.chatops import CHATOPS_COMMANDS

    assert "channeltexts" in CHATOPS_COMMANDS
    assert "channeltexts" in control.CONTROL_COMMANDS
    assert "channeltexts" in control.COMMAND_DETAILS
    assert "channeltexts" in control.LIST_ONELINERS
    assert "channeltexts" not in control.PUBLIC_COMMANDS


# ── the images bundle (owner ask 2026-12-06 03:52) ─────────


def test_observe_channel_text_with_media_path_saves_file(tmp_path):
    personal, _r, vault, _wa, tg = make_personal(tmp_path)
    media_file = tmp_path / "chart.png"
    media_file.write_bytes(b"\x89PNG\r\n")
    out = personal.observe_channel_text(
        "telegram", channel_id=TG_CHAN, channel_name="Gold Signals",
        text="signal chart", media_kind="photo", source_id="42",
        media_path=str(media_file), ts=T0)
    assert len(out) == 1
    row = out[0]
    assert row["kind"] == "tg_channel_post"
    assert row["text"] == "signal chart"
    assert row["media_kind"] == "photo"
    assert row["path"] and os.path.exists(row["path"])
    assert row["path"] != str(media_file)  # vault copy, not the src
    assert vault.journal(tg.id, "tg_channel_post") == [row]


def test_observe_channel_text_media_path_upgrades_text_only_row(
        tmp_path):
    """A first pull that could not download leaves a text-only
    row; a later pull whose download works upgrades it instead
    of duplicating the post in the export."""
    personal, _r, vault, _wa, _tg = make_personal(tmp_path)
    personal.observe_channel_text(
        "telegram", channel_id=TG_CHAN, channel_name="Gold Signals",
        text="signal chart", media_kind="photo", source_id="42",
        ts=T0)
    media_file = tmp_path / "chart.png"
    media_file.write_bytes(b"\x89PNG\r\n")
    out = personal.observe_channel_text(
        "telegram", channel_id=TG_CHAN, channel_name="Gold Signals",
        text="signal chart", media_kind="photo", source_id="42",
        media_path=str(media_file), ts=T0)
    assert len(out) == 1
    assert out[0]["path"] and os.path.exists(out[0]["path"])
    rows = vault.channel_texts(platform="telegram",
                               channel_id=TG_CHAN)
    assert len(rows) == 1  # one post, not two
    assert rows[0]["path"] == out[0]["path"]
    # a third call finds the media already archived: nothing new
    assert personal.observe_channel_text(
        "telegram", channel_id=TG_CHAN, channel_name="Gold Signals",
        text="signal chart", media_kind="photo", source_id="42",
        media_path=str(media_file), ts=T0) == []


def test_observe_channel_text_media_path_missing_file_falls_back(
        tmp_path):
    personal, _r, vault, _wa, _tg = make_personal(tmp_path)
    out = personal.observe_channel_text(
        "telegram", channel_id=TG_CHAN, channel_name="Gold Signals",
        text="signal chart", media_kind="photo", source_id="42",
        media_path=str(tmp_path / "gone.png"), ts=T0)
    assert len(out) == 1
    assert out[0]["path"] == ""  # text-only row, never a lie
    assert out[0]["text"] == "signal chart"


def test_funnel_archives_live_media_path_when_in_hand(tmp_path):
    runtime, _sends = _posture_rig(tmp_path)
    svc = runtime._pairing_personal()
    rec = svc["registry"].upsert(AccountRecord(
        id=TG_ACC, platform="telegram", identity="777000",
        status="linked", created_at=1.0))
    svc["registry"].set_toggles(rec.id, status_saving=True)
    media_file = tmp_path / "live.png"
    media_file.write_bytes(b"\x89PNG\r\n")
    msg = _tg_channel_msg(text="live chart", mid="77")
    msg.media = [MediaRef(path=str(media_file), kind="photo")]
    runtime._process_inner(msg)
    rows = _wait_rows(svc["personal"], 1)
    assert len(rows) == 1
    assert rows[0]["path"] and os.path.exists(rows[0]["path"])
    assert rows[0]["text"] == "live chart"
    # a live post whose media never arrived on disk stays text-only
    msg2 = _tg_channel_msg(text="no file", mid="78")
    msg2.media = [MediaRef(path="", kind="photo")]
    runtime._process_inner(msg2)
    rows = _wait_rows(svc["personal"], 2)
    assert len(rows) == 2
    assert rows[1]["path"] == ""
    assert rows[1]["text"] == "no file"


def test_plan_bundle_names_and_counts(tmp_path):
    keep = tmp_path / "keep.png"
    keep.write_bytes(b"\x89PNG\r\n")
    rows = [
        {"ts": T0, "kind": "channel_post", "text": "a",
         "media_kind": "text", "source_id": "s1", "path": ""},
        {"ts": T0 + 1, "kind": "tg_channel_post", "text": "cap",
         "media_kind": "photo", "source_id": "42",
         "path": str(keep)},
        {"ts": T0 + 2, "kind": "tg_channel_post", "text": "",
         "media_kind": "photo", "source_id": "43",
         "path": str(tmp_path / "ghost.png")},
        {"ts": T0 + 3, "kind": "channel_post_missed", "text": "",
         "media_kind": "", "source_id": "44", "path": ""},
    ]
    entries, missing = ct.plan_bundle(rows)
    assert [(i, name) for i, _p, name in entries] == \
        [(1, "media/002-42.png")]
    assert missing == 2  # the ghost file + the missed post


def test_render_with_bundle_names(tmp_path):
    rows = _rows(tmp_path)
    stored = ct.coverage(rows)
    bundle = {2: "media/003-s3.png"}
    opts = {"since": 0.0, "until": 0.0, "limit": 1000}
    body = ct.render_export(
        rows, channel_name="Gold Signals", platform="whatsapp",
        channel_id=NL, fmt="txt", stored=stored, opts=opts,
        exported_ts=T0 + 4 * DAY, bundle_names=bundle)
    assert "[photo — in the bundle as media/003-s3.png]" in body
    assert "1 file(s) bundled" in body
    csv_body = ct.render_export(
        rows, channel_name="Gold Signals", platform="whatsapp",
        channel_id=NL, fmt="csv", stored=stored, opts=opts,
        exported_ts=T0, bundle_names=bundle)
    assert "media/003-s3.png" in csv_body
    # without bundle_names the render is exactly today's shape
    plain = ct.render_export(
        rows, channel_name="Gold Signals", platform="whatsapp",
        channel_id=NL, fmt="txt", stored=stored, opts=opts,
        exported_ts=T0 + 4 * DAY)
    assert "[photo — saved file:" in plain


def _photo_history(mid, text, ts):
    return ChatMessage(
        chat=ChatRef(platform="telegram", chat_id=TG_CHAN,
                     kind=ChatKind.CHANNEL, title="Gold Signals"),
        incoming=True, text=text, sender="channel",
        message_id=str(mid), ts=ts,
        media=[MediaRef(path="", kind="photo")])


def test_command_pull_downloads_media_and_zips(tmp_path):
    history = [
        _photo_history("5", "older chart", T0 - DAY),
        _photo_history("6", "newer chart", T0 - 3600),
    ]
    rt, personal, vault, files = _runtime(
        tmp_path, tg=_FakeTG(history, downloads={
            "5": b"\x89PNG\r\n5", "6": b"\x89PNG\r\n6"}))
    out = _cmd(rt, f"{TG_CHAN} --pull")
    assert len(files) == 1
    assert files[0]["name"] == "100222333444-texts.zip"
    entries = files[0]["entries"]
    assert "100222333444-texts.txt" in entries
    assert "media/001-5.png" in entries
    assert "media/002-6.png" in entries
    assert entries["media/001-5.png"] == b"\x89PNG\r\n5"
    body = entries["100222333444-texts.txt"].decode("utf-8")
    assert "older chart" in body and "newer chart" in body
    assert "[photo — in the bundle as media/001-5.png]" in body
    assert "[photo — in the bundle as media/002-6.png]" in body
    assert "2 image(s) downloaded" in out
    assert "100222333444-texts.zip" in out
    rows = vault.journal(kind="tg_channel_post")
    assert len(rows) == 2
    assert all(r["path"] for r in rows)


def test_command_pull_download_failure_is_honest(tmp_path):
    history = [_photo_history("5", "older chart", T0 - DAY)]
    rt, _personal, vault, files = _runtime(
        tmp_path, tg=_FakeTG(history, downloads={}))
    out = _cmd(rt, f"{TG_CHAN} --pull")
    assert len(files) == 1
    # no images bundled → the plain file, not a zip
    assert files[0]["name"] == "100222333444-texts.txt"
    assert "could not be downloaded" in out
    assert "older chart" in files[0]["body"]
    assert "[photo — the post's media itself is not in the" \
        " archive]" in files[0]["body"]
    rows = vault.journal(kind="tg_channel_post")
    assert len(rows) == 1
    assert rows[0]["path"] == ""


# ── the Telegram adapter verbs (fake client, real loop) ──────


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


def _tg_msg(mid, text, *, photo=False, mime=None, size=0):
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
        raw_text=text, out=False, media=media, voice=None)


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
    ad._input_entity_cache = {TG_CHAN: SimpleNamespace()}
    ad.media_in_groups = False
    ad.media_max_mb = 20.0
    loop, thread = _running_loop()
    ad._loop = loop
    return ad, loop, thread


def test_telegram_history_populates_media_kind(tmp_path):
    # iter_messages yields newest-first; history() reverses to
    # oldest→newest, so the fake yields in that order.
    client = _FakeTGClient([
        _tg_msg("3", "a clip", mime="video/mp4", size=100),
        _tg_msg("2", "a photo", photo=True),
        _tg_msg("1", "plain"),
    ])
    ad, loop, thread = _tg_adapter(tmp_path, client)
    try:
        ref = ChatRef(platform="telegram", chat_id=TG_CHAN,
                      kind=ChatKind.CHANNEL, title="Gold Signals")
        rows = ad.history(ref, limit=10)
    finally:
        _stop_loop(loop, thread)
    assert [r.message_id for r in rows] == ["1", "2", "3"]
    assert rows[0].media == []
    assert len(rows[1].media) == 1
    assert rows[1].media[0].kind == "image"
    assert rows[1].media[0].path == ""
    assert rows[2].media[0].kind == "video"


def test_telegram_download_message_media(tmp_path):
    client = _FakeTGClient([
        _tg_msg("7", "chart", photo=True),
        _tg_msg("8", "plain"),
    ])
    ad, loop, thread = _tg_adapter(tmp_path, client)
    try:
        ref = ChatRef(platform="telegram", chat_id=TG_CHAN,
                      kind=ChatKind.CHANNEL, title="Gold Signals")
        dest = tmp_path / "dl"
        dest.mkdir()
        path = ad.download_message_media(ref, "7", str(dest))
        assert path and os.path.exists(path)
        with open(path, "rb") as fh:
            assert fh.read() == b"FAKE-IMAGE-BYTES"
        assert client.downloads == [path]
        # no media → "" and no download attempted
        assert ad.download_message_media(ref, "8", str(dest)) == ""
        assert len(client.downloads) == 1
        # unknown message → ""
        assert ad.download_message_media(ref, "99", str(dest)) == ""
    finally:
        _stop_loop(loop, thread)


def test_telegram_download_refuses_oversize(tmp_path):
    client = _FakeTGClient([
        _tg_msg("9", "huge clip", mime="video/mp4",
                size=21 * 1024 * 1024),
    ])
    ad, loop, thread = _tg_adapter(tmp_path, client)
    try:
        ref = ChatRef(platform="telegram", chat_id=TG_CHAN,
                      kind=ChatKind.CHANNEL, title="Gold Signals")
        dest = tmp_path / "dl"
        dest.mkdir()
        assert ad.download_message_media(ref, "9", str(dest)) == ""
        assert client.downloads == []
    finally:
        _stop_loop(loop, thread)
