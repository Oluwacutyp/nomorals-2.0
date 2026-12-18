"""Rose build 3 — Phase 3: the ban/federation spine (SURVEY.md §6).

Federations on top of BanList global scope, /tban with a timed lift,
flood mode on the strike spine, /resetwarns.  Failing-first: every
test below fails on the unchanged tree (missing names), then passes
once the organ lands.
"""
from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace

from nomorals.community.welcome_moderation import (
    BanList,
    ModerationConfig,
    Moderator,
)
from nomorals.social.chat.group_surface import GroupStore, GroupSurface
from tests.registry_census import CONTROL_COMMAND_CENSUS, PUBLIC_COMMAND_CENSUS

KEY = "telegram-bot:-1001"
KEY2 = "telegram-bot:-1002"


class _Adapter:
    def __init__(self, *, admin: bool = True, refuse: bool = False):
        self.calls: list = []
        self._admin = admin
        self._refuse = refuse

    def _out(self, name, *args, **kw):
        self.calls.append((name, args, kw))
        return {"ok": not self._refuse,
                "error": "nope" if self._refuse else ""}

    def admin_member(self, chat, user_id):
        return {"status": "administrator" if self._admin
                else "member"}

    def admin_restrict(self, chat, user_id, *, minutes=60):
        return self._out("restrict", user_id, minutes=minutes)

    def admin_unrestrict(self, chat, user_id):
        return self._out("unrestrict", user_id)

    def admin_ban(self, chat, user_id):
        return self._out("ban", user_id)

    def admin_unban(self, chat, user_id):
        return self._out("unban", user_id)

    def admin_pin(self, chat, message_id):
        return self._out("pin", message_id)

    def admin_unpin(self, chat):
        return self._out("unpin")

    def admin_delete(self, chat, message_id):
        return self._out("delete", message_id)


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


def _seed_member(surface, user_id="777", username="loud"):
    surface.handle_message(KEY, user_id, username=username, text="hi")


def _text(out):
    """Unwrap an ActionableMessage (the _admin_reply return
    since the inline-buttons work) to its plain text."""
    return getattr(out, "text", out) or ""


def _set_flood(surface, key, **over):
    mod = dict(surface.store.settings(key)["moderation"])
    mod.update(over)
    surface.update_settings(key, moderation=mod)


# ── temp bans: expiry ──────────────────────────────────────────

def test_ban_expiry_is_enforced_and_swept(tmp_path):
    bans = BanList()
    past = bans.ban("u1", reason="old", group_id=KEY,
                    expires_at=time.time() - 10)
    future = bans.ban("u2", reason="new", group_id=KEY,
                      expires_at=time.time() + 3600)
    assert bans.is_banned("u1", KEY) is None
    assert bans.is_banned("u2", KEY) is future
    lifted = bans.sweep_expired()
    assert [b.id for b in lifted] == [past.id]
    assert past.lifted_at is not None
    assert bans.sweep_expired() == []


def test_expired_ban_cannot_be_appealed():
    bans = BanList()
    ban = bans.ban("u1", reason="old", group_id=KEY,
                   expires_at=time.time() - 10)
    try:
        bans.file_appeal("u1", ban.id, "please")
    except ValueError as exc:
        assert "expired" in str(exc)
    else:
        raise AssertionError("expired ban accepted an appeal")


# ── federations: store + scoping ───────────────────────────────

def test_federation_store_crud(tmp_path):
    from nomorals.community.federations import FederationStore

    store = FederationStore(tmp_path / "feds.json")
    fed = store.create("Spam Hunters", owner="admin1")
    assert fed.id.startswith("fed-")
    assert store.get(fed.id) is fed
    assert store.feds_for_owner("admin1") == [fed]
    assert store.feds_for_group(KEY) == []
    store.subscribe(fed.id, KEY, by="admin1")
    assert store.fed_ids_for_group(KEY) == {fed.id}
    assert store.feds_for_group(KEY) == [fed]
    store.add_admin(fed.id, "mod2", by="admin1")
    assert "mod2" in store.get(fed.id).admins
    assert store.feds_for_admin("mod2") == [fed]
    store.remove_admin(fed.id, "mod2", by="admin1")
    assert "mod2" not in store.get(fed.id).admins
    store.unsubscribe(fed.id, KEY, by="admin1")
    assert store.fed_ids_for_group(KEY) == set()
    assert store.delete(fed.id, by="admin1") is fed
    assert store.get(fed.id) is None


def test_federation_store_refuses_non_owner_admin_change(tmp_path):
    from nomorals.community.federations import FederationStore

    store = FederationStore(tmp_path / "feds.json")
    fed = store.create("Spam Hunters", owner="admin1")
    try:
        store.add_admin(fed.id, "mod2", by="someone-else")
    except ValueError as exc:
        assert "owner" in str(exc)
    else:
        raise AssertionError("non-owner added a fed admin")
    try:
        store.delete(fed.id, by="someone-else")
    except ValueError as exc:
        assert "owner" in str(exc)
    else:
        raise AssertionError("non-owner deleted a fed")


def test_fed_ban_scoped_to_subscribed_groups(tmp_path):
    from nomorals.community.federations import FederationStore

    feds = FederationStore(tmp_path / "feds.json")
    fed = feds.create("Spam Hunters", owner="admin1")
    feds.subscribe(fed.id, KEY, by="admin1")
    bans = BanList()
    bans.ban("u1", reason="spam", scope="global", fed_id=fed.id,
             banned_by="admin1")
    assert bans.is_banned("u1", KEY,
                          fed_ids=feds.fed_ids_for_group(KEY)) is not None
    assert bans.is_banned("u1", KEY2,
                          fed_ids=feds.fed_ids_for_group(KEY2)) is None
    # The owner's own global ban (no fed) still applies everywhere.
    bans.ban("u2", reason="owner ban", scope="global",
             banned_by="owner")
    assert bans.is_banned("u2", KEY2, fed_ids=set()) is not None


def test_fed_ban_blocks_join_only_in_subscribed_groups(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    fed = surface.feds.create("Spam Hunters", owner="admin1")
    surface.feds.subscribe(fed.id, KEY, by="admin1")
    surface.bans.ban("u1", reason="spam", scope="global",
                     fed_id=fed.id, banned_by="admin1")
    hit = surface.acceptance_previously_banned(KEY, "u1")
    assert hit is not None and hit["source"] == "ban_list"
    assert surface.acceptance_previously_banned(KEY2, "u1") is None


# ── flood mode ─────────────────────────────────────────────────

def test_flood_mode_ban_tban_and_invalid():
    mod = Moderator(config=ModerationConfig(
        flood_max=2, flood_window_s=60, flood_action="ban"))
    now = time.time()
    mod.check_message(KEY, "u", "one", ts=now)
    mod.check_message(KEY, "u", "two", ts=now + 1)
    acts = mod.check_message(KEY, "u", "three", ts=now + 2)
    assert [a.kind for a in acts] == ["ban"]
    mod2 = Moderator(config=ModerationConfig(
        flood_max=2, flood_window_s=60, flood_action="tban",
        flood_action_seconds=7200))
    mod2.check_message(KEY, "u", "one", ts=now)
    mod2.check_message(KEY, "u", "two", ts=now + 1)
    acts = mod2.check_message(KEY, "u", "three", ts=now + 2)
    assert [a.kind for a in acts] == ["tban"]
    assert acts[0].seconds == 7200
    mod3 = Moderator(config=ModerationConfig(
        flood_max=2, flood_window_s=60, flood_action="bogus"))
    mod3.check_message(KEY, "u", "one", ts=now)
    mod3.check_message(KEY, "u", "two", ts=now + 1)
    acts = mod3.check_message(KEY, "u", "three", ts=now + 2)
    assert [a.kind for a in acts] == ["mute"]


def test_flood_action_strikes_the_spine(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _set_flood(surface, KEY, flood_action="ban")
    # the flood ban fires the moment the window trips (message 7
    # of 9); later messages report the sender as already banned,
    # so the ban only appears in the burst's accumulated actions —
    # inspecting only the last message's actions misses it.
    seen: list[dict] = []
    for _ in range(9):
        out = surface.handle_message(KEY, "777", username="loud",
                                     text="spam spam")
        seen.extend(out["actions"])
    assert any(a.get("kind") == "ban" and a.get("rule") == "flood"
               for a in seen)
    member = surface.store.group(KEY)["members"]["777"]
    assert member.get("strikes"), "flood ban left no strike"


def test_flood_tban_executes_a_temp_record(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _set_flood(surface, KEY, flood_action="tban",
               flood_action_seconds=3600)
    # see the strike test above: the tban fires mid-burst (message
    # 7), not on the last message — accumulate the burst's actions.
    seen: list[dict] = []
    for _ in range(9):
        out = surface.handle_message(KEY, "777", username="loud",
                                     text="spam spam")
        seen.extend(out["actions"])
    action = next(a for a in seen if a.get("kind") == "tban")
    msg = _msg()
    assert mixin._execute_group_action(
        surface, KEY, adapter, msg, action) is True
    assert ("ban", "777") in [(c[0], c[1][0]) for c in adapter.calls]
    ban = surface.bans.is_banned("777", KEY)
    assert ban is not None and ban.expires_at is not None
    assert ban.expires_at - time.time() > 3000


# ── /tban ──────────────────────────────────────────────────────

def test_tban_command_records_expiry(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _seed_member(surface)
    before = time.time()
    out = mixin._control_tban("@loud 1d spamming", _msg())
    assert "1d" in _text(out)
    assert ("ban", "777") in [(c[0], c[1][0]) for c in adapter.calls]
    ban = surface.bans.is_banned("777", KEY)
    assert ban is not None
    assert 86300 < ban.expires_at - before < 86500
    assert ban.reason == "spamming"
    audit = surface.audit(KEY, limit=5)
    assert any(e["kind"] == "admin_action" and e["action"] == "tban"
               for e in audit)


def test_tban_needs_a_length_and_refuses_forever(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _seed_member(surface)
    out = mixin._control_tban("@loud", _msg())
    assert "1d" in out and adapter.calls == []
    out = mixin._control_tban("@loud inf", _msg())
    assert "/ban" in out and adapter.calls == []
    assert surface.bans.is_banned("777", KEY) is None


def test_tban_platform_refusal_keeps_no_record(tmp_path):
    mixin, surface, adapter = _rig(tmp_path, refuse=True)
    _seed_member(surface)
    out = mixin._control_tban("@loud 1d", _msg())
    assert "didn't go through" in out
    assert surface.bans.is_banned("777", KEY) is None


# ── /resetwarns ────────────────────────────────────────────────

def test_resetwarns_clears_spine(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _seed_member(surface)
    mixin._control_warn("@loud caps", _msg())
    mixin._control_warn("@loud caps", _msg())
    member = surface.store.group(KEY)["members"]["777"]
    assert member["warn_count"] == 2
    out = mixin._control_resetwarns("@loud", _msg())
    assert "clean slate" in out
    member = surface.store.group(KEY)["members"]["777"]
    assert member["warn_count"] == 0
    assert member["warns"] == []
    assert member["strikes"] == []
    audit = surface.audit(KEY, limit=5)
    assert any(e["kind"] == "warns_reset" for e in audit)


# ── federations: commands ──────────────────────────────────────

def _make_fed(mixin, surface, key=KEY):
    import re

    out = mixin._control_newfed("Spam Hunters", _msg(key=key))
    found = re.search(r"fed-\d+", out)
    assert found, f"newfed gave no fed id: {out!r}"
    return found.group(0)


def test_fed_lifecycle_commands(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    fed_id = _make_fed(mixin, surface)
    assert fed_id.startswith("fed-")
    out = mixin._control_fedjoin(fed_id, _msg())
    assert "subscribed" in out
    _seed_member(surface)
    out = mixin._control_fban(f"{fed_id} @loud spamming", _msg())
    assert "fed" in _text(out).lower() and "777" in str(adapter.calls)
    ban = surface.bans.is_banned(
        "777", KEY, fed_ids=surface.fed_ids_for_group(KEY))
    assert ban is not None and ban.fed_id == fed_id
    assert ban.scope == "global"
    out = mixin._control_fedinfo(fed_id, _msg())
    assert "Spam Hunters" in out and "777" in out or "1 ban" in out
    out = mixin._control_myfeds("", _msg())
    assert fed_id in out
    out = mixin._control_funban(f"{fed_id} @loud", _msg())
    assert "unbanned" in _text(out).lower()
    assert surface.bans.is_banned(
        "777", KEY, fed_ids=surface.fed_ids_for_group(KEY)) is None
    out = mixin._control_fedleave(fed_id, _msg())
    assert "unsubscribed" in out or "left" in out
    out = mixin._control_delfed(fed_id, _msg())
    assert "deleted" in out
    assert surface.feds.get(fed_id) is None


def test_fban_requires_fed_admin(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    fed_id = _make_fed(mixin, surface)
    surface.feds.subscribe(fed_id, KEY, by="admin1")
    _seed_member(surface)
    # admin1 is the fed owner, so this lands.
    out = mixin._control_fban(f"{fed_id} @loud", _msg())
    assert "banned" in _text(out).lower()
    # A different group admin who is NOT a fed admin is refused.
    out = mixin._control_fban(
        f"{fed_id} @loud", _msg(sender_id="admin2"))
    assert "fed admin" in out
    assert surface.bans.bans_for("777")[0].id  # one ban only


def test_delfed_by_non_owner_refused_and_lifts_fed_bans(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    fed_id = _make_fed(mixin, surface)
    surface.feds.subscribe(fed_id, KEY, by="admin1")
    _seed_member(surface)
    mixin._control_fban(f"{fed_id} @loud", _msg())
    out = mixin._control_delfed(fed_id, _msg(sender_id="admin2"))
    assert "owner" in out
    assert surface.feds.get(fed_id) is not None
    out = mixin._control_delfed(fed_id, _msg())
    assert "deleted" in out
    assert surface.bans.is_banned(
        "777", KEY, fed_ids={fed_id}) is None


def test_fedadmin_add_remove_owner_only(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    fed_id = _make_fed(mixin, surface)
    _seed_member(surface, "888", "mod2")
    out = mixin._control_fedadmin(f"{fed_id} add @mod2", _msg())
    assert "admin" in out.lower()
    assert "888" in surface.feds.get(fed_id).admins
    out = mixin._control_fedadmin(
        f"{fed_id} add @loud", _msg(sender_id="admin2"))
    assert "owner" in out
    out = mixin._control_fedadmin(f"{fed_id} remove @mod2", _msg())
    assert "888" not in surface.feds.get(fed_id).admins


def test_fban_bans_in_every_subscribed_group(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    fed_id = _make_fed(mixin, surface)
    surface.feds.subscribe(fed_id, KEY, by="admin1")
    surface.feds.subscribe(fed_id, KEY2, by="admin1")
    _seed_member(surface)
    out = mixin._control_fban(f"{fed_id} @loud", _msg())
    bans = [c for c in adapter.calls if c[0] == "ban"]
    assert len(bans) == 2, f"fban banned in {len(bans)} groups, want 2: {out}"
    assert "2 groups" in _text(out) or "both" in _text(out).lower()


def test_fed_ban_is_appealable(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    fed_id = _make_fed(mixin, surface)
    surface.feds.subscribe(fed_id, KEY, by="admin1")
    _seed_member(surface)
    mixin._control_fban(f"{fed_id} @loud spamming", _msg())
    ban = surface.bans.bans_for("777")[0]
    # The banned member lists it from DM and files an appeal.
    dm = _msg(sender_id="777", key="")
    dm.chat = SimpleNamespace(key="", platform="telegram-bot",
                              kind="dm", title="")
    listed = mixin._control_appeal("", dm)
    assert ban.id in listed
    out = mixin._control_appeal(f"{ban.id} I was added by a friend",
                                dm)
    assert "appeal filed" in out
    appeal = surface.bans.appeals(status="open")[0]
    out = mixin._control_appeal(f"ok {appeal.id}", _msg())
    assert "approved" in out
    assert surface.bans.is_banned(
        "777", KEY, fed_ids=surface.fed_ids_for_group(KEY)) is None


# ── gsettings flood grammar ────────────────────────────────────

def test_gsettings_flood_mode_and_duration(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    out = mixin._control_gsettings("flood mode tban", _msg())
    assert "tban" in out
    assert surface.store.settings(KEY)["moderation"][
        "flood_action"] == "tban"
    out = mixin._control_gsettings("flood mode bogus", _msg())
    assert "mute" in out and "ban" in out
    assert surface.store.settings(KEY)["moderation"][
        "flood_action"] == "tban"
    out = mixin._control_gsettings("flood duration 2h", _msg())
    assert "2h" in out
    assert surface.store.settings(KEY)["moderation"][
        "flood_action_seconds"] == 7200


# ── temp-ban sweep ─────────────────────────────────────────────

def test_tempban_sweep_audits_and_lifts(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    surface.bans.ban("777", reason="temp", group_id=KEY,
                     expires_at=time.time() - 5)
    lifted = surface.sweep_expired_bans(KEY)
    assert [b.user_id for b in lifted] == ["777"]
    assert surface.bans.is_banned("777", KEY) is None
    audit = surface.audit(KEY, limit=5)
    assert any(e["kind"] == "tempban_lifted" for e in audit)
    assert surface.sweep_expired_bans(KEY) == []


def test_tempban_sweep_rides_the_turn_throttled(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    surface.bans.ban("777", reason="temp", group_id=KEY,
                     expires_at=time.time() - 5)
    msg = _msg(sender_id="999", tail_text="hi")
    mixin._group_surface_turn(msg)
    unbans = [c for c in adapter.calls if c[0] == "unban"]
    assert len(unbans) == 1
    mixin._group_surface_turn(_msg(sender_id="999", tail_text="hi again"))
    unbans = [c for c in adapter.calls if c[0] == "unban"]
    assert len(unbans) == 1, "sweep fired twice in one beat"


# ── registration ───────────────────────────────────────────────

def test_registration():
    from nomorals.social.chat.control import (
        _HELP_GROUPS,
        COMMAND_DETAILS,
        CONTROL_COMMANDS,
        LIST_GROUPS,
        LIST_ONELINERS,
        PUBLIC_COMMANDS,
    )

    for kind in ("tban", "resetwarns", "newfed", "delfed", "fban",
                 "funban", "myfeds", "fedinfo", "fedjoin", "fedleave",
                 "fedadmin", "fedsync"):
        assert kind in PUBLIC_COMMANDS, kind
        assert kind in CONTROL_COMMANDS, kind
        assert kind in COMMAND_DETAILS, kind
        assert kind in LIST_ONELINERS, kind
        assert any(kind in kinds for _, kinds in _HELP_GROUPS), kind
        assert any(kind in kinds for _, kinds in LIST_GROUPS), kind
    assert len(PUBLIC_COMMANDS) == PUBLIC_COMMAND_CENSUS
    assert len(CONTROL_COMMANDS) == CONTROL_COMMAND_CENSUS
    # 303/711 were already stale on pristine 7b4649f (measured
    # 305/712 there); 306/713 = those + /fedsync, the one real
    # command added here.
