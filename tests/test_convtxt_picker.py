"""/convtxt picker — plain /convtxt and plain /convtexts list
every channel + group Devon can actually reach (Telegram,
WhatsApp, Discord where a store knows them), as dynamic
buttons AND a numbered list whose bare-number reply is armed;
picking one (button callback, bare number, or /convtxt <n>)
pulls that chat's texts as a FILE with the coverage summary —
groups through the /convtexts live read, channels through the
/channeltexts stored-archive path.  /convtxt is the alias kind
of /convtexts everywhere the registry spells kinds.
"""

from __future__ import annotations

import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef  # noqa: E402
from nomorals.social.pairing import AccountRecord, PairingRegistry  # noqa: E402
from nomorals.social.personal import PersonalSurfaces, PersonalVault  # noqa: E402

T0 = 1762000000.0
WA_ACC = "whatsapp:2348012345678"
TG_ACC = "telegram:777000"
NL = "120363000111222333@newsletter"
WA_GROUP = "120363999888777666@g.us"
TG_GROUP = "-100555"
TG_CHAN = "-100222333444"
DC_CHAN = "999888777"


def _msg(text, *, chat, sender="", sender_id="", mid="1",
         ts=T0, incoming=True):
    return ChatMessage(chat=chat, incoming=incoming, text=text,
                       sender=sender, sender_id=sender_id,
                       message_id=mid, ts=ts)


class _FakeWA:
    name = "whatsapp"

    def __init__(self, chats=(), history_rows=None):
        self._chats = list(chats)
        self._rows = dict(history_rows or {})

    def chats(self, limit=500):
        return list(self._chats)[:limit]

    def groups(self, limit=100):
        return [{"id": c["id"], "subject": c["title"]}
                for c in self._chats
                if c.get("kind") == "group"][:limit]

    def history(self, chat, limit=20, *, include_own=False,
                include_bots=False):
        return list(self._rows.get(str(chat.chat_id), []))[:limit]


class _FakeTG:
    name = "telegram"

    def __init__(self, history_rows=None):
        self._rows = dict(history_rows or {})

    def history(self, chat, limit=20, *, include_own=False,
                include_bots=False):
        return list(self._rows.get(str(chat.chat_id), []))[:limit]


class _FakeDC:
    name = "discord"

    def __init__(self, history_rows=None):
        self._rows = dict(history_rows or {})

    def contacts(self, limit=20):
        return [{"id": "111", "name": "Ada", "dm_id": "555"}]

    def history(self, chat, limit=20, *, include_own=False,
                include_bots=False):
        return list(self._rows.get(str(chat.chat_id), []))[:limit]


class _FakeDB:
    def __init__(self, index=None):
        self._index = dict(index or {})

    def query(self, sql, params=()):
        return [{"chat_key": k, "title": t, "updated_at": 1.0}
                for k, t in self._index.items()]

    def execute(self, sql, params=()):
        return None


class _FakeSurface:
    """Group-surface store shape: known keys, channel notes,
    per-entry titles."""

    def __init__(self, entries=None, channels=()):
        self.store = SimpleNamespace(data=dict(entries or {}))
        self._channels = list(channels)

    def known_group_keys(self):
        return sorted(self.store.data)

    def channel_keys(self):
        return sorted(self._channels)

    def channel_title(self, key):
        entry = self.store.data.get(key) or {}
        note = (entry.get("extras") or {}).get("channel") or {}
        return str(note.get("title") or "")

    def is_channel(self, key):
        return key in self._channels


def _runtime(tmp_path, *, wa=None, tg=None, dc=None, db=None,
             surface=None):
    from nomorals.agents.partner.runtime_chatops import RuntimeChatOpsMixin
    from nomorals.agents.partner.runtime_provision import RuntimeProvisionMixin

    registry = PairingRegistry(tmp_path / "paired.json")
    vault = PersonalVault(tmp_path / "personal")
    personal = PersonalSurfaces(registry, vault)
    for acc, plat, ident in ((WA_ACC, "whatsapp", "2348012345678"),
                             (TG_ACC, "telegram", "777000")):
        rec = registry.upsert(AccountRecord(
            id=acc, platform=plat, identity=ident,
            status="linked", created_at=1.0))
        registry.set_toggles(rec.id, status_saving=True)
    files: list = []

    def fake_send_file(platform, chat, path, caption="",
                       name=""):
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
    adapters = {"whatsapp": wa if wa is not None else _FakeWA(),
                "telegram": tg if tg is not None else _FakeTG()}
    if dc is not None:
        adapters["discord"] = dc
    rt.gateway = SimpleNamespace(adapters=adapters,
                                 send_file=fake_send_file)
    rt._pair_personal_svc = {"registry": registry,
                             "personal": personal}
    fake_surface = surface if surface is not None else _FakeSurface()
    rt._group_surface = lambda: fake_surface
    return rt, personal, vault, files


DM = ChatRef(platform="telegram", chat_id="777",
             kind=ChatKind.DM, title="Owner", peer="777")


def _cmd(rt, kind, tail, chat=DM):
    msg = ChatMessage(chat=chat, incoming=True,
                      text=f"/{kind} {tail}".strip(),
                      sender="Owner", sender_id="777",
                      message_id="c1")
    return rt._control_chatops(kind, tail, msg)


def _seeded(tmp_path):
    """One of everything, with overlaps that must dedupe."""
    wa_chat = ChatRef(platform="whatsapp", chat_id=WA_GROUP,
                      kind=ChatKind.GROUP, title="WA Builders")
    tg_group = ChatRef(platform="telegram", chat_id=TG_GROUP,
                       kind=ChatKind.GROUP, title="Life Sim")
    dc_chat = ChatRef(platform="discord", chat_id=DC_CHAN,
                      kind=ChatKind.GROUP, title="dev-room")
    wa = _FakeWA(
        chats=[
            {"id": WA_GROUP, "title": "WA Builders",
             "kind": "group", "last_ts": T0},
            {"id": NL, "title": "WA Signals",
             "kind": "channel", "last_ts": T0},
            {"id": "2348012345678@s.whatsapp.net",
             "title": "Nina", "kind": "dm", "last_ts": T0},
        ],
        history_rows={WA_GROUP: [
            _msg("wa group hello", chat=wa_chat, sender="Ada",
                 sender_id="23480", mid="31"),
            _msg("wa group reply", chat=wa_chat, mid="32",
                 ts=T0 + 60, incoming=False),
        ]})
    tg = _FakeTG({TG_GROUP: [
        _msg("gm all", chat=tg_group, sender="Ada",
             sender_id="4242", mid="21"),
        _msg("gm Ada", chat=tg_group, mid="22", ts=T0 + 60,
             incoming=False),
    ]})
    dc = _FakeDC({DC_CHAN: [
        _msg("dc hello", chat=dc_chat, sender="Ada",
             sender_id="111", mid="41"),
    ]})
    surface = _FakeSurface(
        entries={
            f"discord:{DC_CHAN}": {"title": "dev-room"},
            f"telegram-bot:{TG_GROUP}": {"title": "Life Sim"},
        })
    db = _FakeDB({
        f"telegram:{TG_GROUP}": "Life Sim",
        f"telegram:{TG_CHAN}": "Gold Signals",
        "telegram:777": "Precious",
        f"whatsapp:{WA_GROUP}": "WA Builders",
        f"discord:{DC_CHAN}": "dev-room",
        "discord:555": "Ada",
    })
    rt, personal, vault, files = _runtime(
        tmp_path, wa=wa, tg=tg, dc=dc, db=db, surface=surface)
    personal.observe_channel_text(
        "telegram", channel_id=TG_CHAN,
        channel_name="Gold Signals", text="tg post one",
        source_id="11", ts=T0)
    personal.observe_channel_text(
        "telegram", channel_id=TG_CHAN,
        channel_name="Gold Signals", text="tg post two",
        source_id="12", ts=T0 + 60)
    personal.observe_channel_text(
        "whatsapp", channel_id=NL, channel_name="WA Signals",
        text="wa post one", source_id="21", ts=T0)
    return rt, personal, vault, files


def _picker_lines(out):
    return [ln for ln in out.text.splitlines()
            if ln[:2].rstrip(".").isdigit() and ". " in ln[:6]]


def _number_of(out, needle):
    for ln in _picker_lines(out):
        if needle in ln:
            return int(ln.split(".", 1)[0])
    raise AssertionError(f"{needle!r} not in picker:\n{out.text}")


def _callback_of(out, needle):
    for row in out.buttons:
        for label, data in row:
            if needle in label:
                return data
    raise AssertionError(f"no button for {needle!r}: {out.buttons}")


# ── the picker ───────────────────────────────────────────────


def test_plain_convtexts_lists_all_channels_and_groups(tmp_path):
    rt, _p, _v, files = _seeded(tmp_path)
    out = _cmd(rt, "convtexts", "")
    assert files == []  # listing pulls nothing
    text = out.text
    for needle in ("Gold Signals", "Life Sim", "WA Signals",
                   "WA Builders", "dev-room"):
        assert needle in text, needle
    # DMs are not channels/groups — never listed
    assert "Precious" not in text
    assert "Nina" not in text
    assert "Ada" not in text
    # platform + kind named per line; stored counts for channels
    assert "Telegram channel" in text
    assert "Telegram group" in text
    assert "WhatsApp channel" in text
    assert "WhatsApp group" in text
    assert "Discord group" in text
    assert "2 stored" in text
    # deduped: WA group arrives via chats+groups+title index,
    # TG group via title index + telegram-bot surface key
    assert text.count("WA Builders") == 1
    assert text.count("Life Sim") == 1
    # numbered lines + one dynamic button per entry, callbacks
    # inside Telegram's budget and carrying the same number
    lines = _picker_lines(out)
    flat = [pair for row in out.buttons for pair in row]
    assert len(lines) == len(flat) == 5
    for i, (label, data) in enumerate(flat, 1):
        assert label.startswith(f"{i}.")
        assert data.startswith("convtxt pick ")
        assert data.endswith(f" {i}")
        assert len(data.encode()) <= 47
    assert "Reply with a number" in text


def test_plain_convtxt_alias_lists_the_same_picker(tmp_path):
    rt, _p, _v, _f = _seeded(tmp_path)
    out = _cmd(rt, "convtxt", "")
    assert "Gold Signals" in out.text
    assert "WA Builders" in out.text
    assert out.buttons


def test_picker_arms_numbered_reply_state(tmp_path):
    rt, _p, _v, files = _seeded(tmp_path)
    out = _cmd(rt, "convtxt", "")
    n = _number_of(out, "Life Sim")
    # the bare-number store the runtime hook reads holds the
    # same command the button carries, for this chat+owner
    store = rt._button_pick_store_obj
    res = store.take_result(DM.key, n, owner_key="777")
    from nomorals.core.operations import PickStatus
    assert res.status is PickStatus.OK
    assert res.command == _callback_of(out, "Life Sim")
    # executing that command (what the hook dispatches) exports
    kind, _, tail = res.command.partition(" ")
    summary = _cmd(rt, kind, tail)
    assert len(files) == 1
    assert "2 message(s)" in summary
    assert "Read coverage:" in summary
    assert "gm all" in files[0]["body"]


def test_button_pick_group_exports_file_with_coverage(tmp_path):
    rt, _p, _v, files = _seeded(tmp_path)
    out = _cmd(rt, "convtxt", "")
    data = _callback_of(out, "WA Builders")
    kind, _, tail = data.partition(" ")
    summary = _cmd(rt, kind, tail)
    assert len(files) == 1
    assert files[0]["name"] == "wa-builders-texts.txt"
    assert "2 message(s)" in summary
    assert "Read coverage:" in summary
    assert "wa group hello" in files[0]["body"]


def test_button_pick_channel_uses_channeltexts_path(tmp_path):
    rt, _p, vault, files = _seeded(tmp_path)
    out = _cmd(rt, "convtxt", "")
    data = _callback_of(out, "Gold Signals")
    kind, _, tail = data.partition(" ")
    summary = _cmd(rt, kind, tail)
    assert len(files) == 1
    assert files[0]["name"] == "gold-signals-texts.txt"
    assert "2 post(s)" in summary
    assert "Stored coverage:" in summary
    assert "tg post one" in files[0]["body"]
    assert vault.journal(kind="channel_texts_exported")


def test_button_pick_whatsapp_channel_and_discord_group(tmp_path):
    rt, _p, _v, files = _seeded(tmp_path)
    out = _cmd(rt, "convtxt", "")
    for needle, body_bit in (("WA Signals", "wa post one"),
                             ("dev-room", "dc hello")):
        data = _callback_of(out, needle)
        kind, _, tail = data.partition(" ")
        summary = _cmd(rt, kind, tail)
        assert body_bit in files[-1]["body"], summary
    assert len(files) == 2


def test_typed_number_pick_and_options_carry(tmp_path):
    rt, _p, _v, files = _seeded(tmp_path)
    out = _cmd(rt, "convtxt", "--format csv")
    n = _number_of(out, "Life Sim")
    summary = _cmd(rt, "convtxt", str(n))
    assert len(files) == 1
    assert files[0]["name"].endswith(".csv")
    assert "2 message(s)" in summary


def test_named_convtxt_still_exports_named_chat(tmp_path):
    rt, _p, _v, files = _seeded(tmp_path)
    summary = _cmd(rt, "convtxt", "Life Sim")
    assert len(files) == 1
    assert "2 message(s)" in summary


def test_stale_pick_is_honest_and_pulls_nothing(tmp_path):
    rt, _p, _v, files = _seeded(tmp_path)
    out = _cmd(rt, "convtxt", "")
    data = _callback_of(out, "Life Sim")
    kind, _, tail = data.partition(" ")
    # a different chat cannot spend this chat's picker
    other = ChatRef(platform="telegram", chat_id="888",
                    kind=ChatKind.DM, title="Elsewhere",
                    peer="888")
    summary = _cmd(rt, kind, tail, chat=other)
    assert files == []
    assert "expired" in summary or "replaced" in summary
    # an unknown token answers the same honest way
    summary = _cmd(rt, "convtxt", "pick deadbeef 1")
    assert files == []
    assert "/convtxt" in summary


def test_empty_stores_answer_honestly(tmp_path):
    rt, _p, _v, files = _runtime(tmp_path)
    out = _cmd(rt, "convtxt", "")
    assert files == []
    text = out if isinstance(out, str) else out.text
    assert "no channels or groups" in text.lower()


# ── registry ─────────────────────────────────────────────────


def test_registry_convtxt_alias_kind():
    from nomorals.social.chat import control
    from nomorals.social.chat.chatops import CHATOPS_COMMANDS
    from tests.registry_census import CONTROL_COMMAND_CENSUS

    kind = "convtxt"
    assert kind in CHATOPS_COMMANDS
    assert kind in control.CONTROL_COMMANDS
    assert kind in control.COMMAND_DETAILS
    assert kind in control.LIST_ONELINERS
    assert any(kind in kinds
               for _t, kinds in control.LIST_GROUPS)
    assert kind not in control.PUBLIC_COMMANDS
    assert control.caller_may_run(kind, is_owner=True)
    assert not control.caller_may_run(kind, is_owner=False)
    parsed = control.parse_control("/convtxt")
    assert parsed is not None and parsed.kind == "convtxt"
    assert len(control.CONTROL_COMMANDS) == CONTROL_COMMAND_CENSUS
