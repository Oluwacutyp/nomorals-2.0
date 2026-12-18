"""Federation ban fan-out: one ban, every group, honestly.

The gap this file pins: ``/fban`` already fanned out at command
time, but a plain ``/ban`` in a federated group stayed local, a
fed-banned member could walk into a subscribed group when the
group never switched the "banned" acceptance criterion on, a
group that joined a fed after the ban never got it, a plain
``/unban`` silently lifted fed-ban records without unbanning
anywhere, and nothing ever re-applied a fed ban that failed
once.  Every test below fails on the unchanged tree.
"""
from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

from nomorals.community.federations import FederationStore
from nomorals.community.welcome_moderation import BanList
from nomorals.social.chat.group_surface import GroupStore, GroupSurface

KEY = "telegram-bot:-1001"
KEY2 = "telegram-bot:-1002"
WA_KEY = "whatsapp:+15551234567"


class _Adapter:
    """Fake adapter: bans/unbans per chat, with a per-chat
    refusal map so one group's failure can be simulated."""

    def __init__(self, *, refuse: dict | None = None):
        self.calls: list = []
        self.refuse = dict(refuse or {})

    def _out(self, name, chat, user_id):
        # The rig's _msg chat is a SimpleNamespace with a key,
        # not a ChatRef: read the id off the key when chat_id
        # is absent.
        chat_id = str(getattr(chat, "chat_id", "") or "")
        if not chat_id:
            chat_id = str(getattr(chat, "key", "") or "") \
                .split(":", 1)[-1]
        self.calls.append((name, chat_id, user_id))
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


def _seed_member(surface, key=KEY, user_id="777", username="loud"):
    surface.handle_message(key, user_id, username=username, text="hi")


def _text(out):
    """Unwrap an ActionableMessage (the _admin_reply return
    since the inline-buttons work) to its plain text."""
    return getattr(out, "text", out) or ""


def _make_fed(mixin, surface, key=KEY):
    out = mixin._control_newfed("Spam Hunters", _msg(key=key))
    found = re.search(r"fed-\d+", out)
    assert found, f"newfed gave no fed id: {out!r}"
    return found.group(0)


def _ban_calls(adapter, name="ban"):
    return [c for c in adapter.calls if c[0] == name]


# ── the engine: classification + fan-out ───────────────────────

def test_classify_error_names_the_reason():
    from nomorals.community.fedban import classify_error

    assert classify_error("bot is not an admin of the group")[0] \
        == "not_admin"
    assert classify_error("CHAT_ADMIN_REQUIRED")[0] == "not_admin"
    assert classify_error("member not in the group roster")[0] \
        == "not_member"
    assert classify_error("user is already banned")[0] == "already"
    assert classify_error(
        "unsupported: WhatsApp has no per-member mute")[0] \
        == "unsupported"
    assert classify_error("boom")[0] == "failed"
    assert classify_error("")[0] == "failed"


def test_fan_out_attempts_every_group_and_reports_each():
    from nomorals.community.fedban import fan_out

    seen: list[str] = []

    def call(group_key, user_id, unban):
        seen.append(group_key)
        if group_key == "g2":
            return False, "bot is not an admin of the group"
        if group_key == "g3":
            raise RuntimeError("bridge down")
        return True, ""

    outcomes = fan_out(call, ["g1", "g2", "g3"], "u1")
    assert seen == ["g1", "g2", "g3"], "a failure must not stop the rest"
    by_key = {o.group_key: o for o in outcomes}
    assert by_key["g1"].status == "banned"
    assert by_key["g2"].status == "not_admin"
    assert "not an admin" in by_key["g2"].detail
    assert by_key["g3"].status == "failed"
    assert "bridge down" in by_key["g3"].detail


def test_fan_out_excludes_and_unbans():
    from nomorals.community.fedban import fan_out

    outcomes = fan_out(lambda g, u, un: (True, ""),
                       ["g1", "g2"], "u1", unban=True,
                       exclude={"g1"})
    assert [o.group_key for o in outcomes] == ["g2"]
    assert outcomes[0].status == "unbanned"


def test_render_outcomes_names_refusals():
    from nomorals.community.fedban import (
        FedGroupOutcome,
        render_outcomes,
    )

    text = render_outcomes([
        FedGroupOutcome("g1", "banned"),
        FedGroupOutcome("g2", "not_admin",
                        "bot is not an admin of the group"),
        FedGroupOutcome("g3", "already"),
    ])
    assert "banned in 1 group" in text
    assert "g2" in text and "not an admin" in text
    assert "already" in text


# ── plain /ban fans out to the federation ──────────────────────

def test_ban_fans_out_where_actor_runs_the_fed(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    fed_id = _make_fed(mixin, surface)
    surface.feds.subscribe(fed_id, KEY, by="admin1")
    surface.feds.subscribe(fed_id, KEY2, by="admin1")
    _seed_member(surface)
    out = _text(mixin._control_ban("@loud spamming", _msg()))
    assert "fed-banned" in out
    assert "Spam Hunters" in out
    bans = [c for c in _ban_calls(adapter)]
    assert {c[1] for c in bans} == {"-1001", "-1002"}, \
        f"ban reached {bans}, want both groups"
    fed_bans = [b for b in surface.bans.bans_for("777")
                if b.active and b.fed_id == fed_id]
    assert len(fed_bans) == 1 and fed_bans[0].scope == "global"


def test_ban_stays_local_for_non_fed_admin(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    fed_id = _make_fed(mixin, surface)
    surface.feds.subscribe(fed_id, KEY, by="admin1")
    surface.feds.subscribe(fed_id, KEY2, by="admin1")
    _seed_member(surface)
    out = _text(mixin._control_ban("@loud spamming",
                             _msg(sender_id="admin2")))
    assert "not a fed admin" in out
    assert {c[1] for c in _ban_calls(adapter)} == {"-1001"}
    assert not [b for b in surface.bans.bans_for("777")
                if b.active and b.fed_id == fed_id]


def test_ban_reports_a_refusing_group_with_its_reason(tmp_path):
    mixin, surface, adapter = _rig(
        tmp_path, refuse={"-1002": "bot is not an admin of the group"})
    fed_id = _make_fed(mixin, surface)
    surface.feds.subscribe(fed_id, KEY, by="admin1")
    surface.feds.subscribe(fed_id, KEY2, by="admin1")
    _seed_member(surface)
    out = _text(mixin._control_ban("@loud spamming", _msg()))
    assert "-1002" in out and "not an admin" in out
    # The record is still the durable truth: the platform ban
    # failed, the fed ban stands, and /fedsync can repair it.
    assert surface.bans.is_banned(
        "777", KEY2, fed_ids={fed_id}) is not None


def test_repeat_ban_does_not_stack_fed_records(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    fed_id = _make_fed(mixin, surface)
    surface.feds.subscribe(fed_id, KEY, by="admin1")
    _seed_member(surface)
    mixin._control_ban("@loud spamming", _msg())
    mixin._control_ban("@loud still spamming", _msg())
    fed_bans = [b for b in surface.bans.bans_for("777")
                if b.active and b.fed_id == fed_id]
    assert len(fed_bans) == 1


# ── /fban / /funban with per-group outcomes ────────────────────

def test_fban_names_refusing_group_with_reason(tmp_path):
    mixin, surface, adapter = _rig(
        tmp_path, refuse={"-1002": "bot is not an admin of the group"})
    fed_id = _make_fed(mixin, surface)
    surface.feds.subscribe(fed_id, KEY, by="admin1")
    surface.feds.subscribe(fed_id, KEY2, by="admin1")
    _seed_member(surface)
    out = _text(mixin._control_fban(f"{fed_id} @loud spamming", _msg()))
    assert "banned in 1 group" in out
    assert "-1002" in out and "not an admin" in out


def test_funban_propagates_unban_to_every_group(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    fed_id = _make_fed(mixin, surface)
    surface.feds.subscribe(fed_id, KEY, by="admin1")
    surface.feds.subscribe(fed_id, KEY2, by="admin1")
    _seed_member(surface)
    mixin._control_fban(f"{fed_id} @loud spamming", _msg())
    adapter.calls.clear()
    out = _text(mixin._control_funban(f"{fed_id} @loud", _msg()))
    assert "unbanned in 2 groups" in out
    assert {c[1] for c in _ban_calls(adapter, "unban")} \
        == {"-1001", "-1002"}
    assert surface.bans.is_banned(
        "777", KEY, fed_ids={fed_id}) is None


def test_fban_never_reaches_a_protected_target(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    mixin._bot_account_ids = lambda: {"999"}  # type: ignore[attr-defined]
    fed_id = _make_fed(mixin, surface)
    surface.feds.subscribe(fed_id, KEY, by="admin1")
    surface.feds.subscribe(fed_id, KEY2, by="admin1")
    _seed_member(surface, user_id="999", username="devon")
    out = _text(mixin._control_fban(f"{fed_id} @devon", _msg()))
    assert "didn't go through" in out
    assert not _ban_calls(adapter)
    assert not surface.bans.bans_for("999")
    # Even a direct fan-out call refuses protected targets.
    outcomes = mixin._fed_platform(
        surface, surface.feds.get(fed_id), "999", "admin1")
    assert all(o.status == "protected" for o in outcomes)
    assert not _ban_calls(adapter)


# ── /unban no longer silently lifts fed bans ───────────────────

def test_unban_keeps_fed_ban_for_non_fed_admin(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    fed_id = _make_fed(mixin, surface)
    surface.feds.subscribe(fed_id, KEY, by="admin1")
    surface.feds.subscribe(fed_id, KEY2, by="admin1")
    _seed_member(surface)
    mixin._control_fban(f"{fed_id} @loud spamming", _msg())
    out = _text(mixin._control_unban("@loud", _msg(sender_id="admin2")))
    assert "fed ban" in out and "stays" in out
    assert surface.bans.is_banned(
        "777", KEY, fed_ids={fed_id}) is not None
    # The platform unban still lands in the group the command
    # ran in — that is what /unban means there — but it does
    # NOT fan out: KEY2 keeps its platform ban, and the record
    # still blocks the member at the join gate everywhere.
    assert {c[1] for c in _ban_calls(adapter, "unban")} == {"-1001"}


def test_unban_by_fed_admin_lifts_and_fans_out(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    fed_id = _make_fed(mixin, surface)
    surface.feds.subscribe(fed_id, KEY, by="admin1")
    surface.feds.subscribe(fed_id, KEY2, by="admin1")
    _seed_member(surface)
    mixin._control_fban(f"{fed_id} @loud spamming", _msg())
    adapter.calls.clear()
    out = _text(mixin._control_unban("@loud", _msg()))
    assert "unbanned across" in out and "Spam Hunters" in out
    assert {c[1] for c in _ban_calls(adapter, "unban")} \
        == {"-1001", "-1002"}
    assert surface.bans.is_banned(
        "777", KEY, fed_ids={fed_id}) is None


# ── Slice 75: split-cmd() spans keep the whole command ────────

def test_ban_not_fed_admin_hint_keeps_whole_fban(tmp_path):
    # Slice 75: the "you're not a fed admin" line used to
    # backtick only "/fban" and leave "fed-auto @member"
    # outside the span.
    mixin, surface, _adapter = _rig(tmp_path)
    _seed_member(surface, user_id="1", username="one")
    out = _text(mixin._control_ban("1", _msg(sender_id="admin1")))
    assert "`/fban fed-auto @member`" in out
    assert "`/fban` fed-auto" not in out


def test_unban_fed_stays_hint_keeps_whole_funban(tmp_path):
    # Slice 75: the fed-ban-stays line used to backtick only
    # "/funban" and leave "{fed.id} @member" outside the span.
    mixin, surface, _adapter = _rig(tmp_path)
    fed_id = _make_fed(mixin, surface)
    _seed_member(surface, user_id="1", username="one")
    mixin._control_fban(f"{fed_id} 1", _msg(sender_id="admin1"))
    out = _text(mixin._control_unban("1", _msg(sender_id="admin2")))
    assert f"`/funban {fed_id} @member`" in out
    assert "`/funban` fed-" not in out


def test_newfed_created_line_keeps_whole_commands(tmp_path):
    # Slice 75: the creation line used to backtick only
    # "/fedjoin" and "/fedadmin" and leave the fed id and the
    # "add @member" tail outside each span.
    mixin, surface, _adapter = _rig(tmp_path)
    out = _text(mixin._control_newfed("Spam Hunters", _msg()))
    assert "`/fedjoin fed-000001`" in out
    assert "`/fedjoin` fed-" not in out
    assert "`/fedadmin fed-000001 add @member`" in out
    assert "`/fedadmin` fed-" not in out


def test_fban_no_target_keeps_whole_command(tmp_path):
    # Slice 75: the who-prompt used to backtick only "/fban".
    mixin, surface, _adapter = _rig(tmp_path)
    fed_id = _make_fed(mixin, surface)
    out = _text(mixin._control_fban(fed_id, _msg()))
    assert f"`/fban {fed_id} @member [reason]`" in out
    assert "`/fban` fed-" not in out


def test_funban_no_target_keeps_whole_command(tmp_path):
    # Slice 75: the who-prompt used to backtick only "/funban".
    mixin, surface, _adapter = _rig(tmp_path)
    fed_id = _make_fed(mixin, surface)
    out = _text(mixin._control_funban(fed_id, _msg()))
    assert f"`/funban {fed_id} @member`" in out
    assert "`/funban` fed-" not in out


def test_fedadmin_no_target_keeps_whole_command(tmp_path):
    # Slice 75: the who-prompt used to backtick only "/fedadmin".
    # "2h" looks like a duration, so the resolver finds no
    # named target and the prompt fires.
    mixin, surface, _adapter = _rig(tmp_path)
    fed_id = _make_fed(mixin, surface)
    out = _text(mixin._control_fedadmin(f"{fed_id} add 2h", _msg()))
    assert f"`/fedadmin {fed_id} add|remove @member`" in out
    assert "`/fedadmin` fed-" not in out


def test_fedauto_status_keeps_whole_fedleave(tmp_path):
    # Slice 75: the status line used to backtick only
    # "/fedleave" and leave the fed id outside the span.
    mixin, surface, _adapter = _rig(tmp_path)
    mixin._is_operator = lambda message: True
    dm = SimpleNamespace(
        chat=SimpleNamespace(key="telegram-bot:admin1",
                             platform="telegram-bot", kind="dm",
                             title=""),
        sender_id="admin1", sender="Admin", sender_username="boss",
        text="", meta={}, reply_to="", message_id="900")
    out = _text(mixin._control_fedauto("", dm))
    assert "`/fedleave fed-auto`" in out
    assert "`/fedleave` fed-" not in out


# ── the join gate: fed bans block even with criteria off ──────

def test_fed_ban_blocks_join_without_the_criterion(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    fed_id = _make_fed(mixin, surface)
    surface.feds.subscribe(fed_id, KEY, by="admin1")
    surface.bans.ban("u1", reason="spam", scope="global",
                     fed_id=fed_id, banned_by="admin1")
    # The group's "banned" acceptance criterion is off (the
    # default): the ban must still block the join.
    cfg = surface.store.settings(KEY).get("acceptance") or {}
    assert not (cfg.get("criteria") or {}).get("banned")
    out = surface.acceptance_on_join(
        KEY, {"user_id": "u1", "username": "spammer",
              "name": "Spammer", "is_bot": False})
    assert out["verdict"] == "decline"
    assert {"kind": "ban", "user_id": "u1",
            "rule": "fedban"} in out["actions"]
    # The same user walks into a group that never subscribed.
    out2 = surface.acceptance_on_join(
        KEY2, {"user_id": "u1", "username": "spammer",
               "name": "Spammer", "is_bot": False})
    assert out2["verdict"] == "admit" and out2["welcome"]


def test_fed_ban_declines_join_requests_too(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    fed_id = _make_fed(mixin, surface)
    surface.feds.subscribe(fed_id, KEY, by="admin1")
    surface.bans.ban("u1", reason="spam", scope="global",
                     fed_id=fed_id, banned_by="admin1")
    out = surface.acceptance_on_request(
        KEY, {"user_id": "u1", "username": "spammer",
              "name": "Spammer", "is_bot": False})
    assert out["verdict"] == "decline"
    assert "banned" in out["missing"]


def test_owner_global_ban_blocks_join_everywhere(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    surface.bans.ban("u1", reason="owner ban", scope="global",
                     banned_by="owner")
    out = surface.acceptance_on_join(
        KEY2, {"user_id": "u1", "username": "x",
               "name": "X", "is_bot": False})
    assert out["verdict"] == "decline"


# ── fedjoin backfill + fedsync drift repair ────────────────────

def test_fedjoin_backfills_live_bans_into_the_group(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    fed_id = _make_fed(mixin, surface)
    surface.feds.subscribe(fed_id, KEY, by="admin1")
    _seed_member(surface)
    mixin._control_fban(f"{fed_id} @loud spamming", _msg())
    adapter.calls.clear()
    out = mixin._control_fedjoin(fed_id, _msg(key=KEY2))
    assert "subscribed" in out
    assert "Applied 1 live fed ban" in out
    bans = [c for c in _ban_calls(adapter)]
    assert ("ban", "-1002", "777") in bans


def test_fedsync_repairs_drift(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    fed_id = _make_fed(mixin, surface)
    surface.feds.subscribe(fed_id, KEY, by="admin1")
    surface.feds.subscribe(fed_id, KEY2, by="admin1")
    # The record exists but the platform ban never landed in
    # either group (e.g. an earlier fan-out refused, or the
    # record was written another way).
    surface.bans.ban("777", reason="spam", scope="global",
                     fed_id=fed_id, banned_by="admin1")
    assert not _ban_calls(adapter)
    out = mixin._control_fedsync(fed_id, _msg())
    assert "synced" in out.lower() and "2 applied" in out
    assert {c[1] for c in _ban_calls(adapter)} == {"-1001", "-1002"}


def test_fedsync_is_idempotent_and_needs_a_fed_admin(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    fed_id = _make_fed(mixin, surface)
    surface.feds.subscribe(fed_id, KEY, by="admin1")
    out = mixin._control_fedsync(fed_id, _msg())
    assert "no live bans" in out
    out = mixin._control_fedsync(
        fed_id, _msg(sender_id="admin2"))
    assert "fed admin" in out


def test_fedleave_stops_future_bans_but_keeps_existing(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    fed_id = _make_fed(mixin, surface)
    surface.feds.subscribe(fed_id, KEY, by="admin1")
    surface.feds.subscribe(fed_id, KEY2, by="admin1")
    _seed_member(surface)
    mixin._control_fban(f"{fed_id} @loud spamming", _msg())
    out = mixin._control_fedleave(fed_id, _msg(key=KEY2))
    assert "unsubscribed" in out
    # The platform ban already on the member in KEY2 stays
    # until lifted — leaving stops FUTURE fed bans there.  The
    # record no longer reaches KEY2 because the group left the
    # fed, while it still reaches KEY.
    assert surface.bans.is_banned(
        "777", KEY2,
        fed_ids=surface.fed_ids_for_group(KEY2)) is None
    assert surface.bans.is_banned(
        "777", KEY, fed_ids={fed_id}) is not None


# ── durability: the record survives a reload ───────────────────

def test_fed_ban_record_survives_reload(tmp_path):
    bans = BanList(tmp_path / "bans.json")
    feds = FederationStore(tmp_path / "feds.json")
    fed = feds.create("Spam Hunters", owner="admin1")
    feds.subscribe(fed.id, KEY, by="admin1")
    bans.ban("u1", reason="spam", scope="global", fed_id=fed.id,
             banned_by="admin1")
    bans2 = BanList(tmp_path / "bans.json")
    feds2 = FederationStore(tmp_path / "feds.json")
    assert feds2.get(fed.id) is not None
    assert fed.id in feds2.fed_ids_for_group(KEY)
    assert bans2.is_banned("u1", KEY, fed_ids={fed.id}) is not None
    assert bans2.is_banned("u1", KEY2, fed_ids=set()) is None


# ── registration: the new command is dispatchable ──────────────

def test_fedsync_is_registered():
    from nomorals.social.chat.control import (
        COMMAND_DETAILS,
        CONTROL_COMMANDS,
        LIST_GROUPS,
        LIST_ONELINERS,
        PUBLIC_COMMANDS,
        _HELP_GROUPS,
    )

    for registry in (PUBLIC_COMMANDS, CONTROL_COMMANDS,
                     COMMAND_DETAILS, LIST_ONELINERS):
        assert "fedsync" in registry
    assert any("fedsync" in kinds for _, kinds in _HELP_GROUPS)
    assert any("fedsync" in kinds for _, kinds in LIST_GROUPS)