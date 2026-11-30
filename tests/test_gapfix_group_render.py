"""Group render lane (gapfix178): commands marked up, claim
replies tagged, flagship gang renamed.

Pins, in the brief's order:
- R1: ``cmd()`` wraps a command in a house-dialect code span;
  the heist targets card and the group help render every
  command inside backticks on WhatsApp (mono, copyable).
- R2: a claim-cap reply tags the claimer — the reply is an
  ActionableMessage whose text starts with ``@<local>`` AND
  whose ``mentions`` carries the sender's JID; the gateway
  forwards ``mentions`` only to adapters that declare it.
- R3: the flagship gang is "peacethefirst gang" — fresh seeds
  carry it, and a record seeded under the old name is healed
  (record + by_name index + local chapter gang dicts) on the
  next ensure. The footer stays "Powered by peacethefirst".

Rigs are copied from the files that own them (named in the
comments): test_group_conflict.py (_rig/_msg),
test_group_presentation.py (help render),
test_gateway_pass38.py (recording adapter),
test_group_gangs36.py (gang surface).
"""
from __future__ import annotations

import inspect
import re
import time
from pathlib import Path
from types import SimpleNamespace

from nomorals.agents.partner.runtime_group import RuntimeGroupMixin
from nomorals.core.branding import BRAND_TEXT
from nomorals.social.chat.base import ChatAdapter, ChatRef, SendResult
from nomorals.social.chat.gateway import ChatGateway
from nomorals.social.chat.group_surface import GroupStore, GroupSurface
from nomorals.social.chat.owner_system import OwnerRegistry
from nomorals.social.chat.tgbot_buttons import ActionableMessage
from nomorals.social.chat.typography import DEFAULT_STAMP_TEXT
from nomorals.social.chat.whatsapp import WhatsAppAdapter

try:  # the R1 helper itself: absent on base (failing-first)
    from nomorals.social.chat.typography import cmd as _cmd_fn
except ImportError:  # pragma: no cover - base only
    _cmd_fn = None


def cmd(text):  # the helper under test, resolved lazily
    assert _cmd_fn is not None, "cmd() is not implemented yet"
    return _cmd_fn(text)

KEY = "telegram-bot:-1001234567"      # a claimed bot room
WA_KEY = "whatsapp:120363012345678"   # a designated WA room
WA_JID = "2348012345678@s.whatsapp.net"
OWNER = "999"
OWNER_PERSON = "telegram:999"


# ── rigs ─────────────────────────────────────────────────────

class _Adapter:
    def admin_member(self, chat, user_id):
        return {"status": "administrator"}


def _rig(tmp_path: Path):
    """test_group_conflict.py's runtime rig."""
    class _RT(RuntimeGroupMixin):
        def _group_adapter(self, platform):
            return _Adapter()

        def _is_operator(self, message):
            return False

    rt = _RT()
    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    rt._group_surface_obj = surface
    rt.sent = []

    def _send(chat, text, **kw):
        rt.sent.append((str(text), kw.get("buttons")))
        return SimpleNamespace(ok=True, message_id="777")

    rt._send = _send
    return rt, surface


def _msg(*, platform="telegram-bot", key=KEY,
         sender_id="55", sender="Bola", username="bola"):
    return SimpleNamespace(
        chat=SimpleNamespace(key=key, platform=platform,
                             kind="group", title="Builders"),
        sender_id=sender_id, sender=sender,
        sender_username=username, text="", meta={},
        message_id="1")


def _text(out) -> str:
    return str(getattr(out, "text", out))


def _mode(surface: GroupSurface, key: str, mode: str) -> None:
    """test_group_conflict.py's conflict-mode setter."""
    cfg = dict(surface.store.settings(key)["conflict"])
    cfg["mode"] = mode
    surface.update_settings(key, conflict=cfg)


def _gang_surface(tmp_path: Path, *,
                  owner: bool = False) -> GroupSurface:
    """test_group_gangs36.py's surface builder."""
    reg = None
    if owner:
        reg = OwnerRegistry(tmp_path / "owner.json").load()
        reg.data["identities"] = {"telegram": [OWNER]}
    return GroupSurface(GroupStore(tmp_path / "g.json").load(),
                        owner_registry=reg)


class _Rng:
    """test_group_gangs36.py's stub dice."""

    def __init__(self, roll: float = 0.0) -> None:
        self.roll = roll

    def random(self) -> float:
        return self.roll

    def uniform(self, a: float, b: float) -> float:
        return 1.0

    def randint(self, a: int, b: int) -> int:
        return a

    def choice(self, seq):
        return list(seq)[0]


class _DeclaringAdapter(ChatAdapter):
    """A fake adapter whose send declares ``mentions``."""
    name = "whatsapp"

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[dict] = []

    def run(self, handler):  # pragma: no cover - unused
        pass

    def send(self, chat, text, *, mentions=None, **kw):
        self.calls.append({"text": text, "mentions": mentions})
        return SendResult(ok=True, platform=self.name,
                          message_id="t1")


class _PlainAdapter(ChatAdapter):
    """A fake adapter whose send does NOT declare ``mentions``."""
    name = "whatsapp"

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[dict] = []

    def run(self, handler):  # pragma: no cover - unused
        pass

    def send(self, chat, text, **kw):
        self.calls.append({"text": text, "kw": kw})
        return SendResult(ok=True, platform=self.name,
                          message_id="t1")


# ── R1: command markup ───────────────────────────────────────

def test_cmd_wraps_command_and_is_idempotent():
    assert cmd("/heist start convoy scoreb011dac91cca") == \
        "`/heist start convoy scoreb011dac91cca`"
    assert cmd("`/heist targets`") == "`/heist targets`"
    assert cmd("") == ""
    assert cmd("/glog") == "`/glog`"


def test_heist_targets_card_marks_start_command_whatsapp(tmp_path):
    rt, surface = _rig(tmp_path)
    out = {"treasury": {"available": 0, "defense": 20},
           "banks": [{"name": "Harbour View", "defense": 12}],
           "scores": [{"name": "Bullion van — The Heights",
                       "prize": 578, "defense": 20,
                       "kind": "convoy",
                       "id": "scoreb011dac91cca"}],
           "vaults": 0, "vault_total": 0, "lobby": None}
    msg = _msg(platform="whatsapp", key=WA_KEY,
               sender_id=WA_JID, sender="Bola")
    text = _text(rt._heist_targets_card(surface, WA_KEY, msg, out))
    # WhatsApp renders a house code span as triple-backtick mono.
    assert "```/heist start convoy scoreb011dac91cca```" in text
    assert "```/heist start vault @member```" in text
    stripped = re.sub(r"```.*?```", "", text, flags=re.S)
    assert re.search(r"/[a-z]", stripped) is None, stripped


def test_group_help_has_no_bare_commands(tmp_path):
    rt, surface = _rig(tmp_path)
    msg = _msg(platform="whatsapp", key=WA_KEY,
               sender_id=WA_JID, sender="Bola")
    out = rt._control_group_help(msg)
    text = _text(out)
    assert text.strip(), "help rendered empty"
    stripped = re.sub(r"```.*?```", "", text, flags=re.S)
    stripped = re.sub(r"`[^`\n]+`", "", stripped)
    bare = re.findall(r"(?<![\w`])/[a-z][a-z0-9_]*", stripped)
    assert bare == [], stripped


# ── R2: claim replies tag the claimer ────────────────────────

def test_claim_cap_reply_tags_claimer_whatsapp(tmp_path, monkeypatch):
    rt, surface = _rig(tmp_path)
    surface.set_designated(WA_KEY, True, by="owner")
    _mode(surface, WA_KEY, "crime")
    monkeypatch.setattr(
        surface, "sysdrop_claim",
        lambda key, uid, ref: {"ok": False, "reason": "cap"})
    msg = _msg(platform="whatsapp", key=WA_KEY,
               sender_id=WA_JID, sender="Bola")
    out = rt._control_claimdrop("drop1", msg)
    assert isinstance(out, ActionableMessage), out
    assert out.text.startswith("@2348012345678 "), out.text
    assert "your daily earn cap is full" in out.text
    assert list(out.mentions or []) == [WA_JID]


def test_claim_no_drop_reply_tags_claimer(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.set_designated(WA_KEY, True, by="owner")
    _mode(surface, WA_KEY, "crime")
    state = surface.conflict._load_state(WA_KEY)
    state["drops"] = {}
    surface.conflict._save_state(WA_KEY, state)
    msg = _msg(platform="whatsapp", key=WA_KEY,
               sender_id=WA_JID, sender="Bola")
    out = rt._control_claimdrop("", msg)
    assert isinstance(out, ActionableMessage), out
    assert out.text.startswith("@2348012345678 "), out.text
    assert "no single live drop" in out.text
    assert list(out.mentions or []) == [WA_JID]


def test_work_cap_reply_tags_claimer(tmp_path, monkeypatch):
    rt, surface = _rig(tmp_path)
    surface.set_designated(WA_KEY, True, by="owner")
    monkeypatch.setattr(
        surface, "work_shift",
        lambda key, uid, **kw: {"ok": False, "reason": "cap"})
    msg = _msg(platform="whatsapp", key=WA_KEY,
               sender_id=WA_JID, sender="Bola")
    out = rt._control_work(msg)
    assert isinstance(out, ActionableMessage), out
    assert out.text.startswith("@2348012345678 "), out.text
    assert "daily earn cap is hit" in out.text
    assert list(out.mentions or []) == [WA_JID]


def test_tagged_reply_telegram_uses_username_text(tmp_path):
    rt, surface = _rig(tmp_path)
    surface.handle_message(KEY, "55", username="bola",
                           name="Bola", text="hi")
    msg = _msg()
    text, mentions = rt._mention_for(msg, "55")
    assert text == "@bola"
    assert mentions == []


def test_gateway_forwards_mentions_to_declaring_adapter():
    adapter = _DeclaringAdapter()
    gw = ChatGateway({"whatsapp": adapter})
    chat = ChatRef(platform="whatsapp", chat_id="120363012345678",
                   kind="group")
    result = gw.send("whatsapp", chat, "hi @2348012345678",
                     mentions=[WA_JID])
    assert result.ok
    assert adapter.calls and \
        adapter.calls[0]["mentions"] == [WA_JID]


def test_gateway_skips_mentions_for_undeclaring_adapter():
    adapter = _PlainAdapter()
    gw = ChatGateway({"whatsapp": adapter})
    chat = ChatRef(platform="whatsapp", chat_id="120363012345678",
                   kind="group")
    result = gw.send("whatsapp", chat, "hi @2348012345678",
                     mentions=[WA_JID])
    assert result.ok
    assert adapter.calls and \
        adapter.calls[0]["text"] == "hi @2348012345678"


def test_whatsapp_adapter_declares_mentions():
    # Pin: the real WhatsApp send already takes the payload
    # the gateway forwards (chatops tagall rides it live).
    assert "mentions" in inspect.signature(
        WhatsAppAdapter.send).parameters


# ── R3: flagship gang renamed ────────────────────────────────

def test_flagship_seeds_as_peacethefirst_gang(tmp_path):
    surface = _gang_surface(tmp_path, owner=True)
    _mode(surface, KEY, "off")
    surface.conflict_cycle(KEY, rng=_Rng(), now=time.time())
    state = surface.conflict._load_state(KEY)
    gangs = list(state["gangs"].values())
    assert len(gangs) == 1
    assert gangs[0]["name"] == "peacethefirst gang"
    record = surface.gangs.flagship()
    assert record is not None
    assert record["name"] == "peacethefirst gang"
    assert record["flagship"] is True


def test_flagship_rename_heals_old_record(tmp_path):
    surface = _gang_surface(tmp_path, owner=True)
    now = time.time()
    # Seed under the OLD name, the way the record was created
    # before the owner renamed the gang.
    out = surface.gangs.ensure_flagship(
        KEY, owner_person=OWNER_PERSON, owner_local_id=OWNER,
        now=now, cfg={"flagship_name": "Peacethefirst"})
    assert out["ok"], out
    assert surface.gangs.flagship()["name"] == "Peacethefirst"
    # A later contact under the new default heals the record,
    # the by_name index and the local chapter gang dicts.
    out = surface.gangs.ensure_flagship(
        KEY, owner_person=OWNER_PERSON, owner_local_id=OWNER,
        now=now + 60)
    assert out["ok"], out
    record = surface.gangs.flagship()
    assert record["name"] == "peacethefirst gang"
    assert surface.gangs.gang_by_name(
        "peacethefirst gang") is not None
    assert surface.gangs.gang_by_name("Peacethefirst") is None
    state = surface.conflict._load_state(KEY)
    chapter = next(
        g for g in state["gangs"].values()
        if g.get("global") == record["id"])
    assert chapter["name"] == "peacethefirst gang"
    # The old name frees, exactly as a restyle frees it: a
    # gang named Peacethefirst can register now.
    _mode(surface, "telegram-bot:-1007654321", "warfare")
    made = surface.conflict.create_gang(
        "telegram-bot:-1007654321", "77", "Peacethefirst",
        "street", now=now)
    assert made["ok"], made
    reg = surface.gangs.register_local_gang(
        "telegram-bot:-1007654321",
        str(made["gang"]["id"]), now=now)
    assert reg["ok"], reg


# ── guard: the footer does not move ──────────────────────────

def test_footer_stays_powered_by_peacethefirst():
    # Owner correction 2026-11-29: the footer is NOT renamed —
    # only the gang is. This pins the footer exactly as it is.
    assert DEFAULT_STAMP_TEXT == "Powered by peacethefirst"
    assert BRAND_TEXT == "Powered by peacethefirst"
