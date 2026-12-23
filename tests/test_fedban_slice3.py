"""Federation ban spread, slice 3: the automatic federation.

The fed-ban round built fan-out inside explicitly-created
federations — but the user rule (2026-12-10) is unconditional:
a ban in one group where Devon is admin must reach ALL the
user's other groups/channels where Devon is admin, and an
unban spreads the same way, with no /newfed + /fedjoin setup.
This file pins the slice that closes that gap, plus the
holes the probe found alongside it:

* the auto fed (``fed-auto``) covers every known group/channel
  by default; a plain /ban by the owner spreads everywhere;
* /tban spreads, and its expiry fans the unban back out;
* an approved appeal fans the unban out (it used to lift only
  the record, leaving the platform bans in place);
* a channel in a fed gets a channel ban, not a forced GROUP;
* /fedinfo shows the per-group ban state (enforced / refused /
  unknown), including the group the command ran in.
"""
from __future__ import annotations

import argparse
import re
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.community.federations import FederationStore
from nomorals.community.welcome_moderation import BanList
from nomorals.social.chat.group_surface import GroupStore, GroupSurface

KEY = "telegram-bot:-1001"
KEY2 = "telegram-bot:-1002"
KEY3 = "telegram-bot:-1003"
CHAN = "telegram-bot:-1009"
OWNER = "owner1"


class _Adapter:
    """Fake adapter: bans/unbans per chat, with a per-chat
    refusal map so one group's failure can be simulated.
    Records the ChatRef kind each call saw."""

    def __init__(self, *, refuse: dict | None = None):
        self.calls: list = []
        self.kinds: list = []
        self.refuse = dict(refuse or {})

    def _out(self, name, chat, user_id):
        chat_id = str(getattr(chat, "chat_id", "") or "")
        if not chat_id:
            chat_id = str(getattr(chat, "key", "") or "") \
                .split(":", 1)[-1]
        self.calls.append((name, chat_id, user_id))
        self.kinds.append((name, chat_id,
                           getattr(chat, "kind", None)))
        err = self.refuse.get(chat_id)
        if err is not None:
            return {"ok": False, "error": err}
        return {"ok": True}

    def admin_member(self, chat, user_id):
        return {"status": "administrator"}

    def admin_restrict(self, chat, user_id, *, minutes=60):
        return {"ok": True}

    def admin_unrestrict(self, chat, user_id):
        return {"ok": True}

    def admin_ban(self, chat, user_id):
        return self._out("ban", chat, user_id)

    def admin_unban(self, chat, user_id):
        return self._out("unban", chat, user_id)


def _msg(*, sender_id="admin1", tail_text="", reply_to="",
         reply_sender=None, key=KEY):
    meta = {}
    if reply_sender:
        meta["reply_to_sender"] = reply_sender
    return SimpleNamespace(
        chat=SimpleNamespace(key=key, platform="telegram-bot",
                             kind="group", title="Builders"),
        sender_id=sender_id, sender="Admin", sender_username="boss",
        text=tail_text, meta=meta, reply_to=reply_to,
        message_id="900")


def _rig(tmp_path: Path, **adapter_kw):
    from nomorals.agents.partner.runtime_group import RuntimeGroupMixin

    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    adapter = _Adapter(**adapter_kw)
    mixin = RuntimeGroupMixin()
    mixin._group_surface = lambda: surface  # type: ignore[method-assign]
    mixin._group_adapter = lambda platform: adapter  # type: ignore[method-assign]
    return mixin, surface, adapter


def _owner(mixin, sender_id=OWNER):
    mixin._is_operator = lambda msg: (  # type: ignore[attr-defined]
        str(getattr(msg, "sender_id", "") or "") == sender_id)


def _seed(surface, key=KEY, user_id="777", username="loud"):
    surface.handle_message(key, user_id, username=username, text="hi")


def _text(out):
    return getattr(out, "text", out) or ""


def _ban_calls(adapter, name="ban"):
    return [c for c in adapter.calls if c[0] == name]


def _make_fed(mixin, surface, key=KEY):
    out = mixin._control_newfed("Spam Hunters", _msg(key=key))
    found = re.search(r"fed-\d+", out)
    assert found, f"newfed gave no fed id: {out!r}"
    return found.group(0)


# ── the store: the automatic federation ────────────────────────

def test_auto_fed_exists_from_first_boot(tmp_path):
    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    auto = surface.feds.auto_fed()
    assert auto is not None
    assert auto.id == "fed-auto"
    assert auto.auto is True
    assert auto.enabled is True


def test_auto_fed_covers_known_groups_minus_opt_outs(tmp_path):
    feds = FederationStore()
    auto = feds.ensure_auto_fed()
    assert feds.ensure_auto_fed() is auto, "idempotent"
    known = [KEY, KEY2, CHAN]
    assert feds.effective_groups(auto, known) == sorted(known)
    feds.unsubscribe(auto.id, KEY2, by="owner1")
    assert feds.effective_groups(auto, known) == sorted([KEY, CHAN])
    assert not auto.subscribes(KEY2)
    assert auto.subscribes(KEY)
    feds.subscribe(auto.id, KEY2, by="owner1")
    assert feds.effective_groups(auto, known) == sorted(known)
    # Disabled: covers nothing, subscribes nothing.
    auto.enabled = False
    assert feds.effective_groups(auto, known) == []
    assert not auto.subscribes(KEY)


def test_auto_fed_cannot_be_deleted(tmp_path):
    feds = FederationStore()
    feds.ensure_auto_fed()
    with pytest.raises(ValueError, match="can't be deleted"):
        feds.delete("fed-auto", by="owner1")


def test_auto_fed_survives_reload(tmp_path):
    feds = FederationStore(tmp_path / "feds.json")
    feds.ensure_auto_fed()
    feds.unsubscribe("fed-auto", KEY2, by="owner1")
    feds2 = FederationStore(tmp_path / "feds.json")
    auto = feds2.auto_fed()
    assert auto is not None and auto.auto is True
    assert KEY2 in [str(g) for g in auto.excluded]
    assert auto.subscribes(KEY)
    assert not auto.subscribes(KEY2)


def test_fed_event_log_is_unbounded_by_default(tmp_path):
    """Slice-3 finish: the old hard ``_EVENT_CAP = 200`` silently
    forgot older bans' enforcement state — ``latest_outcomes``
    reads only this log, so a busy fed reported its older bans
    "unknown" even though they were enforced.  The default is
    unlimited now (the user rule: no hard caps)."""
    from nomorals.community.fedban import latest_outcomes

    feds = FederationStore()
    fed = feds.ensure_auto_fed()
    for i in range(250):
        feds.log_event(fed.id, "fban", user_id=f"u{i}", via="fban",
                       outcomes=[{"group": KEY, "status": "banned",
                                  "detail": ""}])
    # 250 fan-outs + the "created" event — nothing trimmed.
    assert len(fed.events) == 251
    state = latest_outcomes(fed.events)
    assert state[("u0", KEY)]["status"] == "banned"
    assert state[("u249", KEY)]["status"] == "banned"


def test_fed_event_cap_is_configurable(tmp_path):
    """The same log, bounded — only when the caller asks for a
    bound: ``event_cap=N`` keeps the N newest events."""
    feds = FederationStore(event_cap=3)
    fed = feds.ensure_auto_fed()
    for i in range(5):
        feds.log_event(fed.id, "fban", user_id=f"u{i}")
    assert len(fed.events) == 3
    assert [e["user_id"] for e in fed.events] == ["u2", "u3", "u4"]


# ── /ban spreads by default ────────────────────────────────────

def test_ban_by_owner_spreads_to_every_known_group(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    for key in (KEY, KEY2, KEY3):
        _seed(surface, key)
    out = _text(mixin._control_ban("@loud spamming",
                                   _msg(sender_id=OWNER)))
    assert "fed-banned in All my groups" in out
    assert {c[1] for c in _ban_calls(adapter)} == {
        "-1001", "-1002", "-1003"}
    fed_bans = [b for b in surface.bans.bans_for("777")
                if b.active and b.fed_id == "fed-auto"]
    assert len(fed_bans) == 1 and fed_bans[0].scope == "global"


def test_ban_repeat_does_not_stack_auto_records(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    _seed(surface)
    mixin._control_ban("@loud spamming", _msg(sender_id=OWNER))
    mixin._control_ban("@loud still spamming",
                       _msg(sender_id=OWNER))
    fed_bans = [b for b in surface.bans.bans_for("777")
                if b.active and b.fed_id == "fed-auto"]
    assert len(fed_bans) == 1


def test_ban_by_plain_group_admin_stays_local_and_says_so(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    for key in (KEY, KEY2):
        _seed(surface, key)
    out = _text(mixin._control_ban("@loud spamming",
                                   _msg(sender_id="admin2")))
    assert "not fed-banned in All my groups" in out
    assert {c[1] for c in _ban_calls(adapter)} == {"-1001"}
    assert not [b for b in surface.bans.bans_for("777")
                if b.active and b.fed_id == "fed-auto"]


def test_ban_names_a_refusing_group_with_its_reason(tmp_path):
    mixin, surface, adapter = _rig(
        tmp_path, refuse={"-1002": "bot is not an admin of the group"})
    _owner(mixin)
    for key in (KEY, KEY2):
        _seed(surface, key)
    out = _text(mixin._control_ban("@loud spamming",
                                   _msg(sender_id=OWNER)))
    assert "-1002" in out and "not an admin" in out
    # The record is still the durable truth: /fedsync repairs it.
    assert surface.bans.is_banned(
        "777", KEY2, fed_ids={"fed-auto"}) is not None


def test_ban_spread_any_mode_lets_a_group_admin_spread(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    for key in (KEY, KEY2):
        _seed(surface, key)
    out = _text(mixin._control_fedauto(
        "spread any", _msg(sender_id=OWNER)))
    assert "any group admin" in out
    out = _text(mixin._control_ban("@loud spamming",
                                   _msg(sender_id="admin2")))
    assert "fed-banned in All my groups" in out
    assert {c[1] for c in _ban_calls(adapter)} == {"-1001", "-1002"}


# ── /unban spreads the same way ────────────────────────────────

def test_unban_by_owner_fans_out_and_lifts_the_record(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    for key in (KEY, KEY2):
        _seed(surface, key)
    mixin._control_ban("@loud spamming", _msg(sender_id=OWNER))
    adapter.calls.clear()
    out = _text(mixin._control_unban("@loud", _msg(sender_id=OWNER)))
    assert "unbanned across All my groups" in out
    assert {c[1] for c in _ban_calls(adapter, "unban")} == {
        "-1001", "-1002"}
    assert surface.bans.is_banned(
        "777", KEY2, fed_ids={"fed-auto"}) is None
    # And the origin group is unbanned exactly once, not twice.
    assert len([c for c in adapter.calls
                if c == ("unban", "-1001", "777")]) == 1


def test_unban_by_plain_group_admin_keeps_the_auto_ban(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    for key in (KEY, KEY2):
        _seed(surface, key)
    mixin._control_ban("@loud spamming", _msg(sender_id=OWNER))
    out = _text(mixin._control_unban("@loud",
                                     _msg(sender_id="admin2")))
    assert "fed ban" in out and "stays" in out
    assert surface.bans.is_banned(
        "777", KEY2, fed_ids={"fed-auto"}) is not None
    assert {c[1] for c in _ban_calls(adapter, "unban")} == {"-1001"}


# ── the join gate: the auto fed reaches every group ────────────

def test_global_ban_wins_over_group_ban_in_is_banned(tmp_path):
    """Regression: a plain /ban writes a group record AND a fed
    record; the group record used to shadow the fed one in
    dict order, so the join gate read a fed-banned member as
    merely group-banned and admitted them in the very group
    the ban started in."""
    bans = BanList(tmp_path / "bans.json")
    bans.ban("u1", reason="spam", group_id=KEY, banned_by="owner1")
    bans.ban("u1", reason="spam", scope="global", fed_id="fed-auto",
             banned_by="owner1")
    hit = bans.is_banned("u1", KEY, fed_ids={"fed-auto"})
    assert hit is not None and hit.scope == "global"
    assert hit.fed_id == "fed-auto"
    # A group that left the fed still sees the group ban only
    # when asked about that group — and nothing for another.
    assert bans.is_banned("u1", KEY, fed_ids=set()) is not None
    assert bans.is_banned("u1", KEY2, fed_ids=set()) is None


def test_auto_ban_blocks_join_in_a_never_subscribed_group(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    _seed(surface)
    _seed(surface, KEY2)
    mixin._control_ban("@loud spamming", _msg(sender_id=OWNER))
    out = surface.acceptance_on_join(
        KEY2, {"user_id": "777", "username": "loud",
               "name": "Loud", "is_bot": False})
    assert out["verdict"] == "decline"
    assert {"kind": "ban", "user_id": "777",
            "rule": "fedban"} in out["actions"]


def test_fedleave_opts_a_group_out_of_the_auto_fed(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    for key in (KEY, KEY2):
        _seed(surface, key)
    mixin._control_ban("@loud spamming", _msg(sender_id=OWNER))
    out = mixin._control_fedleave("fed-auto", _msg(key=KEY2))
    assert "unsubscribed" in out
    # The record no longer reaches KEY2: the member walks in.
    out2 = surface.acceptance_on_join(
        KEY2, {"user_id": "777", "username": "loud",
               "name": "Loud", "is_bot": False})
    assert out2["verdict"] == "admit"
    # ...but KEY still blocks them.
    out3 = surface.acceptance_on_join(
        KEY, {"user_id": "777", "username": "loud",
              "name": "Loud", "is_bot": False})
    assert out3["verdict"] == "decline"
    # Re-joining backfills the live ban into KEY2 again.
    adapter.calls.clear()
    out = mixin._control_fedjoin("fed-auto", _msg(key=KEY2))
    assert "Applied 1 live fed ban" in out
    assert ("ban", "-1002", "777") in _ban_calls(adapter)


# ── /fedauto: the switch ───────────────────────────────────────

def test_fedauto_off_makes_bans_local_again(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    for key in (KEY, KEY2):
        _seed(surface, key)
    out = _text(mixin._control_fedauto("off", _msg(sender_id=OWNER)))
    assert "OFF" in out
    out = _text(mixin._control_ban("@loud spamming",
                                   _msg(sender_id=OWNER)))
    assert "fed-banned" not in out
    assert {c[1] for c in _ban_calls(adapter)} == {"-1001"}
    out = _text(mixin._control_fedauto("on", _msg(sender_id=OWNER)))
    assert "ON" in out
    adapter.calls.clear()
    mixin._control_ban("@loud again", _msg(sender_id=OWNER))
    assert {c[1] for c in _ban_calls(adapter)} == {"-1001", "-1002"}


def test_fedauto_is_owner_only(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    out = _text(mixin._control_fedauto("off", _msg()))
    assert "owner" in out.lower()
    assert surface.feds.auto_fed().enabled is True


def test_fedauto_status_names_coverage_and_spread(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    _seed(surface)
    _seed(surface, KEY2)
    out = _text(mixin._control_fedauto("", _msg(sender_id=OWNER)))
    assert "fed-auto" in out and "ON" in out
    assert "2 groups" in out
    assert "fed admins + owner" in out


def test_delfed_refuses_the_auto_fed(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    _seed(surface)
    out = mixin._control_delfed("fed-auto", _msg(sender_id=OWNER))
    assert "can't be deleted" in out
    assert surface.feds.auto_fed() is not None


def test_fedadmin_on_auto_fed_by_operator(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    _seed(surface)
    _seed(surface, KEY, user_id="888", username="mod")
    out = _text(mixin._control_fedadmin(
        "fed-auto add @mod", _msg(sender_id=OWNER)))
    assert "is now a fed admin" in out
    assert surface.feds.auto_fed().is_admin("888")


def test_myfeds_shows_the_auto_fed_to_the_operator(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    _seed(surface)
    out = mixin._control_myfeds("", _msg(sender_id=OWNER))
    assert "fed-auto" in out and "owner (automatic)" in out


# ── channels ───────────────────────────────────────────────────

def test_channel_gets_a_channel_ban_in_the_fan_out(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    _seed(surface)
    _seed(surface, KEY2)
    surface.note_channel_seen(CHAN, title="Announcements")
    out = _text(mixin._control_ban("@loud spamming",
                                   _msg(sender_id=OWNER)))
    assert "fed-banned in All my groups" in out
    kinds = {c[1]: c[2] for c in adapter.kinds if c[0] == "ban"}
    assert kinds.get("-1009") == "channel", kinds
    assert kinds.get("-1001") == "group"
    assert kinds.get("-1002") == "group"


def test_fedinfo_marks_channels(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    _seed(surface)
    surface.note_channel_seen(CHAN, title="Announcements")
    out = mixin._control_fedinfo("fed-auto", _msg(sender_id=OWNER))
    assert "(channel)" in out


# ── /tban spreads, and its expiry fans the unban out ──────────

def test_tban_fans_out_to_the_auto_fed(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    for key in (KEY, KEY2):
        _seed(surface, key)
    out = _text(mixin._control_tban("@loud 1d spamming",
                                    _msg(sender_id=OWNER)))
    assert "fed-banned in All my groups" in out
    assert {c[1] for c in _ban_calls(adapter)} == {"-1001", "-1002"}
    fed_tbans = [b for b in surface.bans.bans_for("777")
                 if b.active and b.fed_id == "fed-auto"]
    assert len(fed_tbans) == 1
    assert fed_tbans[0].expires_at is not None


def test_tban_by_plain_admin_stays_local(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    for key in (KEY, KEY2):
        _seed(surface, key)
    out = _text(mixin._control_tban("@loud 1d spamming",
                                    _msg(sender_id="admin2")))
    assert "not fed-banned" in out
    assert {c[1] for c in _ban_calls(adapter)} == {"-1001"}
    assert not [b for b in surface.bans.bans_for("777")
                if b.active and b.fed_id == "fed-auto"]


def test_tban_expiry_unbans_every_fed_group(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    for key in (KEY, KEY2):
        _seed(surface, key)
    mixin._control_tban("@loud 1d spamming", _msg(sender_id=OWNER))
    # Time runs out on the fed temp-ban record.
    for ban in surface.bans.bans_for("777"):
        if ban.active and ban.fed_id == "fed-auto":
            ban.expires_at = time.time() - 1
    adapter.calls.clear()
    mixin._tempban_sweep_beat(surface, KEY, adapter,
                              _msg(sender_id=OWNER, key=KEY))
    unbans = {c[1] for c in _ban_calls(adapter, "unban")}
    assert unbans == {"-1001", "-1002"}, \
        f"expiry unbanned {unbans}, want both groups"
    # A later beat in the second group finds nothing left to
    # lift — and must not unban twice.
    mixin._tempban_sweep_beat(surface, KEY2, adapter,
                              _msg(sender_id=OWNER, key=KEY2))
    assert len([c for c in adapter.calls
                if c[0] == "unban"]) == 2


# ── appeals: approval fans the unban out ───────────────────────

def test_appeal_approval_fans_out_the_unban(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    for key in (KEY, KEY2):
        _seed(surface, key)
    mixin._control_ban("@loud spamming", _msg(sender_id=OWNER))
    ban = next(b for b in surface.bans.bans_for("777")
               if b.active and b.fed_id == "fed-auto")
    appeal = surface.bans.file_appeal("777", ban.id, "sorry")
    adapter.calls.clear()
    out = mixin._appeal_decide_console(
        surface, KEY, appeal.id, approve=True, by=OWNER)
    assert "approved" in out
    assert {c[1] for c in _ban_calls(adapter, "unban")} == {
        "-1001", "-1002"}
    assert surface.bans.is_banned(
        "777", KEY2, fed_ids={"fed-auto"}) is None


def test_appeal_stays_open_when_no_group_unbans(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    mixin._group_adapter = lambda platform: _Adapter(  # type: ignore[method-assign]
        refuse={"-1001": "bot is not an admin of the group",
                "-1002": "bot is not an admin of the group"})
    _owner(mixin)
    for key in (KEY, KEY2):
        _seed(surface, key)
    # The ban itself must land: use a clean adapter for it.
    mixin._group_adapter = lambda platform: adapter  # type: ignore[method-assign]
    mixin._control_ban("@loud spamming", _msg(sender_id=OWNER))
    ban = next(b for b in surface.bans.bans_for("777")
               if b.active and b.fed_id == "fed-auto")
    appeal = surface.bans.file_appeal("777", ban.id, "sorry")
    mixin._group_adapter = lambda platform: _Adapter(  # type: ignore[method-assign]
        refuse={"-1001": "bot is not an admin of the group",
                "-1002": "bot is not an admin of the group"})
    out = mixin._appeal_decide_console(
        surface, KEY, appeal.id, approve=True, by=OWNER)
    assert "stays open" in out
    assert surface.bans.get_appeal(appeal.id).status == "open"
    assert surface.bans.is_banned(
        "777", KEY2, fed_ids={"fed-auto"}) is not None


# ── /fedinfo: per-group ban state ──────────────────────────────

def test_fedinfo_shows_enforced_refused_and_unknown(tmp_path):
    mixin, surface, adapter = _rig(
        tmp_path, refuse={"-1002": "bot is not an admin of the group"})
    _owner(mixin)
    for key in (KEY, KEY2, KEY3):
        _seed(surface, key)
    mixin._control_ban("@loud spamming", _msg(sender_id=OWNER))
    out = mixin._control_fedinfo("fed-auto", _msg(sender_id=OWNER))
    # KEY: enforced (applied by the calling command).
    # KEY2: refused, with the reason.  KEY3: the ban never
    # reached it in this rig's event log? No — the fan-out
    # attempted every group, so KEY3 is enforced too.
    assert "telegram-bot:-1001: 777: enforced" in out
    assert "telegram-bot:-1002: 777: refused" in out
    assert "not an admin" in out
    assert "telegram-bot:-1003: 777: enforced" in out


def test_fedinfo_unknown_when_no_event_named_the_pair(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    _seed(surface)
    _seed(surface, KEY2)
    # A record with no fan-out event behind it: the state is
    # unknown, never guessed as enforced.
    surface.bans.ban("777", reason="spam", scope="global",
                     fed_id="fed-auto", banned_by=OWNER)
    out = mixin._control_fedinfo("fed-auto", _msg(sender_id=OWNER))
    assert "unknown" in out and "/fedsync fed-auto" in out


def test_fedinfo_temp_ban_shows_its_lift_time(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    _seed(surface)
    mixin._control_tban("@loud 1d spamming", _msg(sender_id=OWNER))
    out = mixin._control_fedinfo("fed-auto", _msg(sender_id=OWNER))
    assert "temp, lifts" in out


# ── /fedsync on the auto fed ───────────────────────────────────

def test_fedsync_on_auto_fed_repairs_drift(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    for key in (KEY, KEY2):
        _seed(surface, key)
    surface.bans.ban("777", reason="spam", scope="global",
                     fed_id="fed-auto", banned_by=OWNER)
    assert not _ban_calls(adapter)
    out = mixin._control_fedsync("fed-auto", _msg(sender_id=OWNER))
    assert "synced" in out.lower() and "2 applied" in out
    assert {c[1] for c in _ban_calls(adapter)} == {"-1001", "-1002"}


# ── the shared status data ─────────────────────────────────────

def test_fed_status_data_matches_the_render(tmp_path):
    from nomorals.community.fedban import (
        fed_status_data,
        render_fed_status,
    )

    mixin, surface, adapter = _rig(
        tmp_path, refuse={"-1002": "bot is not an admin of the group"})
    _owner(mixin)
    for key in (KEY, KEY2):
        _seed(surface, key)
    mixin._control_ban("@loud spamming", _msg(sender_id=OWNER))
    fed = surface.feds.auto_fed()
    data = fed_status_data(surface, fed)
    assert data["id"] == "fed-auto" and data["auto"] is True
    assert data["per_group"][KEY]["bans"]["777"]["status"] \
        == "enforced"
    assert data["per_group"][KEY2]["bans"]["777"]["status"] \
        == "refused"
    assert "not an admin" in data["per_group"][KEY2]["bans"]["777"]["detail"]
    text = render_fed_status(surface, fed)
    assert "enforced" in text and "refused" in text


def test_latest_outcomes_reads_the_newest_event(tmp_path):
    from nomorals.community.fedban import latest_outcomes

    events = [
        {"kind": "fban", "user_id": "u1", "via": "fban",
         "outcomes": [{"group": "g1", "status": "failed",
                       "detail": "boom"}]},
        {"kind": "fban", "user_id": "u1", "via": "fedsync",
         "outcomes": [{"group": "g1", "status": "banned",
                       "detail": ""}]},
    ]
    out = latest_outcomes(events)
    assert out[("u1", "g1")]["status"] == "banned"
    assert out[("u1", "g1")]["via"] == "fedsync"
    assert ("u1", "g2") not in out


# ── brain tool + CLI + registration ────────────────────────────

def _fake_registry():
    seen = {}

    class _Reg:
        context = SimpleNamespace(
            settings=SimpleNamespace(workspace_dir="."))

        def register(self, name, **kwargs):
            def deco(fn):
                seen[name] = (kwargs, fn)
                return fn
            return deco

    return _Reg(), seen


def test_fedban_brain_tool_status_and_info(tmp_path):
    from nomorals.tools.fedban import register

    registry, seen = _fake_registry()
    # Point the tool at this rig's surface, not the default.
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    _seed(surface)
    _seed(surface, KEY2)
    mixin._control_ban("@loud spamming", _msg(sender_id=OWNER))
    import nomorals.tools.fedban as _tool_mod

    _tool_mod._surface = lambda context: surface  # type: ignore[assignment]
    try:
        register(registry)
        tool = seen["fedban"][1]
        out = tool(action="status")
        assert out["ok"] and "fed-auto" in out["text"]
        out = tool(action="info", fed="fed-auto")
        assert out["ok"] and "per-group ban state" in out["text"]
        assert "enforced" in out["text"]
        out = tool(action="info", fed="nope")
        assert "no federation matches" in out["text"]
        out = tool(action="sync", fed="fed-auto")
        assert "run /fedsync" in out["text"]
        out = tool(action="bogus")
        assert out["ok"] is False
    finally:
        import importlib

        importlib.reload(_tool_mod)


def test_nm_fed_cli_lists_and_shows(tmp_path, capsys):
    from nomorals.cmdline.commands.fed import _cmd_fed
    from nomorals.social.chat.group_surface import default_surface

    ws = tmp_path / "ws"
    surface = default_surface(ws)
    surface.handle_message(KEY, "777", username="loud", text="hi")
    surface.handle_message(KEY2, "777", username="loud", text="hi")
    surface.bans.ban("777", reason="spam", scope="global",
                     fed_id="fed-auto", banned_by=OWNER)
    context = SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=str(ws)))

    def run(*argv, as_json=False):
        ns = argparse.Namespace(
            fed_action=argv[0] if argv else None,
            fed_rest=list(argv[1:]), json=as_json)
        assert _cmd_fed(ns, context) == 0
        return capsys.readouterr().out

    out = run("list")
    assert "fed-auto" in out and "All my groups" in out
    out = run("info", "fed-auto")
    assert "per-group ban state" in out
    assert "unknown" in out  # no fan-out event behind the record
    out = run("info", "fed-auto", as_json=True)
    import json as _json

    data = _json.loads(out)
    assert data["id"] == "fed-auto"
    assert data["per_group"][KEY]["bans"]["777"]["status"] \
        == "unknown"
    ns = argparse.Namespace(fed_action="sync", fed_rest=["fed-auto"],
                            json=False)
    assert _cmd_fed(ns, context) == 2
    err = capsys.readouterr().err
    assert "/fedsync" in err


def test_fedauto_is_registered():
    from nomorals.social.chat.control import (
        _HELP_GROUPS,
        COMMAND_DETAILS,
        CONTROL_COMMANDS,
        LIST_GROUPS,
        LIST_ONELINERS,
        PUBLIC_COMMANDS,
    )

    # Scope audit 2026-12-22: fedauto is owner-only, so it is
    # personal scope — registered everywhere EXCEPT the public set
    # (listing it public promised strangers a command that refuses
    # them and refused the owner on the public bot).
    assert "fedauto" not in PUBLIC_COMMANDS
    for registry in (CONTROL_COMMANDS,
                     COMMAND_DETAILS, LIST_ONELINERS):
        assert "fedauto" in registry
    assert any("fedauto" in kinds for _, kinds in _HELP_GROUPS)
    assert any("fedauto" in kinds for _, kinds in LIST_GROUPS)


def test_fedban_tool_is_in_the_builtins_list():
    text = (Path(__file__).resolve().parents[1]
            / "nomorals" / "tools" / "registry.py").read_text()
    assert '"fedban"' in text


def test_nm_fed_is_registered():
    from nomorals.cmdline.dispatch import _COMMANDS
    from nomorals.cmdline.parser import _parser

    assert "fed" in _COMMANDS
    ns = _parser().parse_args(["fed", "info", "fed-auto"])
    assert ns.fed_action == "info"
    assert ns.fed_rest == ["fed-auto"]
