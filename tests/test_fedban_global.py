"""Federation ban, global command, two tiers (``/fedban``).

The automatic federation already spreads a plain ``/ban`` — this
file pins the dedicated command the user asked for (2026-12-15):
its own command, two tiers, with the ownership record that makes
tier 2 real.

* owner tier: the bot owner bans across EVERY group/channel Devon
  is admin in;
* group-owner tier: a group owner bans across the groups THEY own
  where Devon is admin — never another owner's groups;
* plain group admins get neither tier;
* a ban that fails in a group is retried once, then handed back
  by name — never dropped silently;
* ``/fedban preview`` is a dry run: it lists exactly which groups
  would receive the ban and bans nobody;
* the scammer label stays warn-only: it never invents a ban.
"""

from __future__ import annotations

import argparse
import io
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.community.fedban_global import (
    TIER_GROUP_OWNER,
    TIER_NONE,
    TIER_OWNER,
    ScopeResolution,
    classify_tier,
    failed_groups,
    merge_outcomes,
    preview_groups,
    render_preview,
    render_scope,
    resolve_scope,
)
from nomorals.community.federations import FederationStore
from nomorals.community.welcome_moderation import BanList
from nomorals.social.chat.group_surface import (
    GroupStore,
    GroupSurface,
    default_surface,
)

KEY = "telegram-bot:-1001"
KEY2 = "telegram-bot:-1002"
KEY3 = "telegram-bot:-1003"
CHAN = "telegram-bot:-1009"
OWNER = "owner1"
GOWNER1 = "gowner1"  # owns KEY and KEY3
GOWNER2 = "gowner2"  # owns KEY2
ADMIN2 = "admin2"  # plain group admin, owns nothing

# (chat_id, user_id) -> platform status.  Default "administrator":
# an admin everywhere, an owner nowhere.
OWNERS = {
    ("-1001", GOWNER1): "creator",
    ("-1003", GOWNER1): "creator",
    ("-1002", GOWNER2): "creator",
}


class _Adapter:
    """Fake adapter: bans/unbans per chat, with a per-chat
    refusal map, a fail-first-once map (transient faults), and
    a per-user member-status map for the ownership probes."""

    def __init__(self, *, refuse=None, fail_first=None, owners=None):
        self.calls: list = []
        self.kinds: list = []
        self.refuse = dict(refuse or {})
        self.fail_first = set(fail_first or ())
        self.failed_once: set = set()
        self.owners = dict(owners if owners is not None else OWNERS)

    def _out(self, name, chat, user_id):
        chat_id = str(getattr(chat, "chat_id", "") or "")
        if not chat_id:
            chat_id = str(getattr(chat, "key", "") or "").split(":", 1)[-1]
        self.calls.append((name, chat_id, user_id))
        self.kinds.append((name, chat_id, getattr(chat, "kind", None)))
        if chat_id in self.fail_first and chat_id not in self.failed_once:
            self.failed_once.add(chat_id)
            return {"ok": False, "error": "Connection reset by peer"}
        err = self.refuse.get(chat_id)
        if err is not None:
            return {"ok": False, "error": err}
        return {"ok": True}

    def admin_member(self, chat, user_id):
        chat_id = str(getattr(chat, "chat_id", "") or "")
        return {"status": self.owners.get((chat_id, str(user_id)), "administrator")}

    def admin_restrict(self, chat, user_id, *, minutes=60):
        return {"ok": True}

    def admin_unrestrict(self, chat, user_id):
        return {"ok": True}

    def admin_ban(self, chat, user_id):
        return self._out("ban", chat, user_id)

    def admin_unban(self, chat, user_id):
        return self._out("unban", chat, user_id)


def _msg(*, sender_id="admin1", tail_text="", reply_to="", reply_sender=None, key=KEY):
    meta = {}
    if reply_sender:
        meta["reply_to_sender"] = reply_sender
    return SimpleNamespace(
        chat=SimpleNamespace(
            key=key,
            platform="telegram-bot",
            chat_id=key.split(":", 1)[1],
            kind="group",
            title="Builders",
        ),
        sender_id=sender_id,
        sender="Admin",
        sender_username="boss",
        text=tail_text,
        meta=meta,
        reply_to=reply_to,
        message_id="900",
    )


def _rig(tmp_path: Path, **adapter_kw):
    from nomorals.agents.partner.runtime_group import RuntimeGroupMixin

    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    adapter = _Adapter(**adapter_kw)
    mixin = RuntimeGroupMixin()
    mixin._group_surface = lambda: surface  # type: ignore[method-assign]
    mixin._group_adapter = lambda platform: adapter  # type: ignore[method-assign]
    return mixin, surface, adapter


def _rig_file(tmp_path: Path, **adapter_kw):
    """A rig whose stores live on disk, so a second surface
    built on the same paths is a restart."""
    from nomorals.agents.partner.runtime_group import RuntimeGroupMixin

    root = tmp_path / "data" / "social"
    surface = GroupSurface(
        GroupStore(root / "groups.json").load(),
        ban_list=BanList(root / "bans.json"),
        federations=FederationStore(root / "federations.json"),
    )
    adapter = _Adapter(**adapter_kw)
    mixin = RuntimeGroupMixin()
    mixin._group_surface = lambda: surface  # type: ignore[method-assign]
    mixin._group_adapter = lambda platform: adapter  # type: ignore[method-assign]
    return mixin, surface, adapter, root


def _owner(mixin, sender_id=OWNER):
    mixin._is_operator = lambda msg: (  # type: ignore[attr-defined]
        str(getattr(msg, "sender_id", "") or "") == sender_id
    )


def _seed(surface, key=KEY, user_id="777", username="loud"):
    surface.handle_message(key, user_id, username=username, text="hi")


def _text(out):
    return getattr(out, "text", out) or ""


def _ban_calls(adapter, name="ban"):
    return [c for c in adapter.calls if c[0] == name]


def _fedban(mixin, tail, sender_id, key=KEY):
    return _text(mixin._control_fedban(tail, _msg(sender_id=sender_id, key=key)))


# ── the ownership record ───────────────────────────────────────


def test_group_owner_record_persists_across_reload(tmp_path):
    feds = FederationStore(tmp_path / "feds.json")
    assert feds.record_group_owner(KEY, GOWNER1, by=GOWNER1) is True
    assert feds.record_group_owner(KEY, GOWNER1) is False  # no-op
    assert feds.record_group_owner(KEY, "") is False  # no wipe
    assert feds.group_owner(KEY) == GOWNER1
    assert feds.groups_owned_by(GOWNER1, [KEY, KEY2, KEY3]) == [KEY]
    assert feds.group_owner(KEY2) is None  # unknown, never guessed
    feds2 = FederationStore(tmp_path / "feds.json")
    assert feds2.group_owner(KEY) == GOWNER1
    assert feds2.groups_owned_by(GOWNER1, [KEY, KEY2, KEY3]) == [KEY]
    # Ownership changes hands; the new owner replaces the old.
    assert feds2.record_group_owner(KEY, GOWNER2) is True
    assert feds2.group_owner(KEY) == GOWNER2


# ── the pure service: tiers, scope, preview, retry ────────────


def test_classify_tier():
    assert classify_tier(is_operator=True, owns_issuing_group=False) == TIER_OWNER
    assert classify_tier(is_operator=False, owns_issuing_group=True) == TIER_GROUP_OWNER
    assert classify_tier(is_operator=False, owns_issuing_group=False) == TIER_NONE


def test_resolve_scope_owner_tier_is_the_whole_auto_fed(tmp_path):
    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    for key in (KEY, KEY2, KEY3):
        _seed(surface, key)
    scope = resolve_scope(surface, OWNER, TIER_OWNER)
    assert scope.tier == TIER_OWNER
    assert scope.groups == sorted([KEY, KEY2, KEY3])
    assert scope.unknown_owner == []


def test_resolve_scope_group_owner_uses_recorded_and_probed(tmp_path):
    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    for key in (KEY, KEY2, KEY3):
        _seed(surface, key)
    surface.feds.record_group_owner(KEY, GOWNER1, by=GOWNER1)
    # KEY2's owner is known to the probe as someone else;
    # KEY3's owner the probe cannot determine.
    answers = {KEY2: False, KEY3: None}

    def probe(group_key, user_id):
        return answers.get(group_key)

    scope = resolve_scope(surface, GOWNER1, TIER_GROUP_OWNER, probe=probe)
    assert scope.groups == [KEY]
    assert scope.unknown_owner == [KEY3]
    assert "could not determine" in " ".join(scope.notes)


def test_resolve_scope_disabled_fed_covers_nothing(tmp_path):
    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    _seed(surface)
    surface.feds.auto_fed().enabled = False
    scope = resolve_scope(surface, OWNER, TIER_OWNER)
    assert scope.groups == []
    assert "OFF" in " ".join(scope.notes)
    scope = resolve_scope(surface, GOWNER1, TIER_GROUP_OWNER)
    assert "Only the bot owner" in " ".join(scope.notes)


def test_preview_groups_rows(tmp_path):
    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    for key in (KEY, KEY2, KEY3):
        _seed(surface, key)
    surface.bans.ban("777", reason="spam", scope="global", fed_id="fed-auto", banned_by=OWNER)
    # KEY: Devon admin (recorded True). KEY2: not admin.
    # KEY3: unknown claim.
    surface.update_settings(KEY, system_claim={"designated": True, "bot_admin": True})
    surface.update_settings(KEY2, system_claim={"designated": True, "bot_admin": False})
    rows = preview_groups(surface, [KEY, KEY2, KEY3], "777")
    by_key = {r["group"]: r for r in rows}
    # 777 is already banned everywhere: that is what the
    # preview says, even where Devon's standing is unknown.
    assert by_key[KEY]["already_banned"] is True
    assert "already banned" in by_key[KEY]["verdict"]
    assert "already banned" in by_key[KEY3]["verdict"]
    # For a user who is NOT banned yet, the admin claim decides.
    rows = preview_groups(surface, [KEY, KEY2, KEY3], "888")
    by_key = {r["group"]: r for r in rows}
    assert by_key[KEY]["already_banned"] is False
    assert "would ban" in by_key[KEY]["verdict"]
    assert "not an admin" in by_key[KEY2]["verdict"]
    assert "unknown" in by_key[KEY3]["verdict"]


def test_merge_outcomes_replaces_only_retried_groups():
    from nomorals.community.fedban import FedGroupOutcome

    first = [
        FedGroupOutcome(KEY, "banned"),
        FedGroupOutcome(KEY2, "failed", "Connection reset by peer"),
        FedGroupOutcome(KEY3, "not_admin", "not an admin"),
    ]
    retry = [FedGroupOutcome(KEY2, "banned")]
    merged = merge_outcomes(first, retry)
    assert [o.group_key for o in merged] == [KEY, KEY2, KEY3]
    assert [o.status for o in merged] == ["banned", "banned", "not_admin"]
    assert failed_groups(first) == [KEY2]
    assert failed_groups(merged) == []


def test_render_scope_and_preview(tmp_path):
    res = ScopeResolution(
        tier=TIER_OWNER, groups=[KEY, KEY2], unknown_owner=[KEY3], notes=["a note"]
    )
    text = render_scope(res, label="federation scope")
    assert "bot owner" in text and KEY in text and "a note" in text
    rows = [
        {
            "group": KEY,
            "kind": "group",
            "bot_admin": True,
            "already_banned": False,
            "verdict": "would ban",
        }
    ]
    text = render_preview(rows, user_id="777", tier=TIER_OWNER)
    assert "777" in text and "would ban" in text
    assert "nothing banned yet" in text


# ── the chat command: spread on ban ────────────────────────────


def test_fedban_by_owner_spreads_to_every_known_group(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    for key in (KEY, KEY2, KEY3):
        _seed(surface, key)
    surface.note_channel_seen(CHAN, title="Announcements")
    out = _fedban(mixin, "@loud spamming", OWNER)
    assert "fed-banned" in out
    assert {c[1] for c in _ban_calls(adapter)} == {"-1001", "-1002", "-1003", "-1009"}
    fed_bans = [b for b in surface.bans.bans_for("777") if b.active and b.fed_id == "fed-auto"]
    assert len(fed_bans) == 1 and fed_bans[0].scope == "global"
    # The join gate declines in every other group.
    for key in (KEY2, KEY3):
        verdict = surface.acceptance_on_join(
            key, {"user_id": "777", "username": "loud", "name": "Loud", "is_bot": False}
        )
        assert verdict["verdict"] == "decline"
        assert {"kind": "ban", "user_id": "777", "rule": "fedban"} in verdict["actions"]


def test_fedban_by_owner_repeat_does_not_stack_records(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    _seed(surface)
    _fedban(mixin, "@loud spamming", OWNER)
    _fedban(mixin, "@loud still spamming", OWNER)
    fed_bans = [b for b in surface.bans.bans_for("777") if b.active and b.fed_id == "fed-auto"]
    assert len(fed_bans) == 1


def test_fedban_unban_spreads_and_clears_the_record(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    for key in (KEY, KEY2, KEY3):
        _seed(surface, key)
    _fedban(mixin, "@loud spamming", OWNER)
    adapter.calls.clear()
    out = _fedban(mixin, "unban @loud", OWNER)
    assert "fed-unbanned" in out
    assert {c[1] for c in _ban_calls(adapter, "unban")} == {"-1001", "-1002", "-1003"}
    assert surface.bans.is_banned("777", KEY2, fed_ids={"fed-auto"}) is None
    for key in (KEY2, KEY3):
        verdict = surface.acceptance_on_join(
            key, {"user_id": "777", "username": "loud", "name": "Loud", "is_bot": False}
        )
        assert verdict["verdict"] == "admit"


def test_fedban_unban_with_no_live_ban_says_so(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    _seed(surface)
    out = _fedban(mixin, "unban @loud", OWNER)
    assert "no live federation ban" in out
    assert _ban_calls(adapter, "unban") == []


# ── failure handling: named, retried once, handed back ────────


def test_fedban_failure_reported_by_name_and_not_retried(tmp_path):
    mixin, surface, adapter = _rig(tmp_path, refuse={"-1002": "bot is not an admin of the group"})
    _owner(mixin)
    for key in (KEY, KEY2):
        _seed(surface, key)
    out = _fedban(mixin, "@loud spamming", OWNER)
    assert "-1002" in out and "not an admin" in out
    # A verdict refusal is final: exactly one attempt.
    assert len([c for c in _ban_calls(adapter) if c[1] == "-1002"]) == 1
    # The record is still the durable truth: /fedsync repairs it.
    assert surface.bans.is_banned("777", KEY2, fed_ids={"fed-auto"}) is not None


def test_fedban_retries_transient_failure_once_then_succeeds(tmp_path):
    mixin, surface, adapter = _rig(tmp_path, fail_first={"-1002"})
    _owner(mixin)
    for key in (KEY, KEY2):
        _seed(surface, key)
    out = _fedban(mixin, "@loud spamming", OWNER)
    assert "retried 1" in out
    assert "handed back" not in out
    assert len([c for c in _ban_calls(adapter) if c[1] == "-1002"]) == 2
    events = [
        e
        for e in surface.feds.auto_fed().events
        if e.get("kind") == "fban" and e.get("via") == "fedban-retry"
    ]
    assert len(events) == 1
    assert surface.bans.is_banned("777", KEY2, fed_ids={"fed-auto"}) is not None


def test_fedban_retry_once_then_hands_back_by_name(tmp_path):
    mixin, surface, adapter = _rig(tmp_path, refuse={"-1002": "Connection reset by peer"})
    _owner(mixin)
    for key in (KEY, KEY2):
        _seed(surface, key)
    out = _fedban(mixin, "@loud spamming", OWNER)
    assert "handed back" in out
    assert "-1002" in out and "Connection reset" in out
    assert "/fedsync fed-auto" in out
    # Exactly two attempts: the first, plus the one retry.
    assert len([c for c in _ban_calls(adapter) if c[1] == "-1002"]) == 2


# ── preview: the dry run ───────────────────────────────────────


def test_fedban_preview_bans_nobody(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    for key in (KEY, KEY2, KEY3):
        _seed(surface, key)
    out = _fedban(mixin, "preview @loud", OWNER)
    assert "preview for 777" in out
    assert KEY in out and KEY2 in out and KEY3 in out
    assert "nothing banned yet" in out
    assert _ban_calls(adapter) == []
    assert not [b for b in surface.bans.bans_for("777") if b.active and b.fed_id == "fed-auto"]
    assert surface.feds.auto_fed().events == [
        e for e in surface.feds.auto_fed().events if e.get("kind") != "fban"
    ]


# ── surfaces: status, scope, on/off ────────────────────────────


def test_fedban_status_scope_and_on_off(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    for key in (KEY, KEY2):
        _seed(surface, key)
    out = _fedban(mixin, "status", OWNER)
    assert "fed-auto" in out and "ON" in out
    assert "bot owner" in out and "live federation bans: 0" in out
    out = _fedban(mixin, "scope", OWNER)
    assert KEY in out and KEY2 in out
    out = _fedban(mixin, "off", OWNER)
    assert "OFF" in out
    assert surface.feds.auto_fed().enabled is False
    out = _fedban(mixin, "@loud spamming", OWNER)
    assert "OFF" in out
    assert _ban_calls(adapter) == []
    out = _fedban(mixin, "on", OWNER)
    assert "ON" in out
    _fedban(mixin, "@loud spamming", OWNER)
    assert {c[1] for c in _ban_calls(adapter)} == {"-1001", "-1002"}


def test_fedban_off_stops_the_loop_for_group_owners_too(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    for key in (KEY, KEY2, KEY3):
        _seed(surface, key)
    _fedban(mixin, "off", OWNER)
    out = _fedban(mixin, "@loud spamming", GOWNER1, key=KEY)
    assert "OFF" in out and "Only the bot owner" in out
    assert _ban_calls(adapter) == []
    out = _fedban(mixin, "off", GOWNER1, key=KEY)
    assert "owner's call" in out
    assert surface.feds.auto_fed().enabled is False


def test_fedban_bare_usage_names_both_tiers(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    out = _fedban(mixin, "", ADMIN2)
    assert "group owner" in out and "plain" in out


# ── tier boundaries ────────────────────────────────────────────


def test_fedban_plain_group_admin_gets_neither_tier(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    for key in (KEY, KEY2):
        _seed(surface, key)
    out = _fedban(mixin, "@loud spamming", ADMIN2)
    assert "neither tier" in out
    assert _ban_calls(adapter) == []
    assert not [b for b in surface.bans.bans_for("777") if b.active and b.fed_id == "fed-auto"]
    out = _fedban(mixin, "status", ADMIN2)
    assert "neither tier" in out


def test_fedban_group_owner_spreads_only_their_groups(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    for key in (KEY, KEY2, KEY3):
        _seed(surface, key)
    out = _fedban(mixin, "@loud spamming", GOWNER1, key=KEY)
    assert "fed-banned" in out
    assert {c[1] for c in _ban_calls(adapter)} == {"-1001", "-1003"}
    # The record lives on GOWNER1's personal federation — not
    # on the automatic one — so the gate reads it only in
    # groups subscribed to that fed.
    fed_bans = [b for b in surface.bans.bans_for("777") if b.active and b.scope == "global"]
    assert len(fed_bans) == 1
    owner_fed = surface.feds.owner_fed(GOWNER1)
    assert owner_fed is not None
    assert fed_bans[0].fed_id == owner_fed.id
    assert surface.feds.owner_fed(GOWNER2) is None
    # The other owner's group never saw the ban.
    verdict = surface.acceptance_on_join(
        KEY2, {"user_id": "777", "username": "loud", "name": "Loud", "is_bot": False}
    )
    assert verdict["verdict"] == "admit"
    verdict = surface.acceptance_on_join(
        KEY3, {"user_id": "777", "username": "loud", "name": "Loud", "is_bot": False}
    )
    assert verdict["verdict"] == "decline"
    # Issuing from a group they own recorded that ownership.
    assert surface.feds.group_owner(KEY) == GOWNER1


def test_fedban_group_owner_cannot_touch_another_owners_groups(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    for key in (KEY, KEY2, KEY3):
        _seed(surface, key)
    # GOWNER2 owns KEY2 only: their ban reaches KEY2, never
    # GOWNER1's KEY or KEY3 — even though both owners exist.
    out = _fedban(mixin, "@loud spamming", GOWNER2, key=KEY2)
    assert "fed-banned" in out
    assert {c[1] for c in _ban_calls(adapter)} == {"-1002"}
    # The record is on GOWNER2's personal fed: it does not
    # reach GOWNER1's groups at the gate, and the automatic
    # federation carries no record for this user at all.
    assert surface.bans.is_banned("777", KEY, fed_ids={"fed-auto"}) is None
    assert not [b for b in surface.bans.bans_for("777") if b.active and b.fed_id == "fed-auto"]
    verdict = surface.acceptance_on_join(
        KEY, {"user_id": "777", "username": "loud", "name": "Loud", "is_bot": False}
    )
    assert verdict["verdict"] == "admit"
    verdict = surface.acceptance_on_join(
        KEY2, {"user_id": "777", "username": "loud", "name": "Loud", "is_bot": False}
    )
    assert verdict["verdict"] == "decline"


def test_fedban_group_owner_from_unowned_group_is_denied(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    for key in (KEY, KEY2):
        _seed(surface, key)
    # GOWNER1 owns KEY, not KEY2: issuing from KEY2 is a plain
    # admin's command, even though they own a group elsewhere.
    out = _fedban(mixin, "@loud spamming", GOWNER1, key=KEY2)
    assert "neither tier" in out
    assert _ban_calls(adapter) == []


def test_fedban_refresh_records_ownership(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    for key in (KEY, KEY2, KEY3):
        _seed(surface, key)
    assert surface.feds.group_owner(KEY) is None
    out = _fedban(mixin, "refresh", GOWNER1, key=KEY)
    assert "newly recorded as yours" in out
    # KEY was already recorded by the tier check on issuing;
    # KEY3 is the one refresh's probe newly records.
    assert "1 group newly recorded" in out
    assert surface.feds.group_owner(KEY) == GOWNER1
    assert surface.feds.group_owner(KEY3) == GOWNER1
    # KEY2 belongs to someone else: never recorded as GOWNER1's.
    assert surface.feds.group_owner(KEY2) is None


def test_owner_fed_membership_follows_ownership(tmp_path):
    feds = FederationStore(tmp_path / "feds.json")
    feds.ensure_auto_fed()
    feds.record_group_owner(KEY, GOWNER1, by=GOWNER1)
    fed1 = feds.owner_fed(GOWNER1)
    assert fed1 is not None
    assert fed1.groups == [KEY]
    assert feds.ensure_owner_fed(GOWNER1) is fed1  # idempotent
    feds.record_group_owner(KEY3, GOWNER1, by=GOWNER1)
    assert sorted(fed1.groups) == sorted([KEY, KEY3])
    # Ownership changes hands: the group moves feds.
    feds.record_group_owner(KEY, GOWNER2, by=GOWNER2)
    assert KEY not in feds.owner_fed(GOWNER1).groups
    assert KEY in feds.owner_fed(GOWNER2).groups
    assert feds.group_owner(KEY) == GOWNER2
    # And it survives a reload.
    feds2 = FederationStore(tmp_path / "feds.json")
    assert KEY in feds2.owner_fed(GOWNER2).groups
    assert KEY not in feds2.owner_fed(GOWNER1).groups


def test_owner_fed_cannot_be_deleted(tmp_path):
    feds = FederationStore(tmp_path / "feds.json")
    feds.record_group_owner(KEY, GOWNER1, by=GOWNER1)
    fed = feds.owner_fed(GOWNER1)
    assert fed is not None
    with pytest.raises(ValueError, match="can't be deleted"):
        feds.delete(fed.id, by=GOWNER1)
    assert feds.owner_fed(GOWNER1) is not None


def test_fedban_group_owner_unban_lifts_only_their_record(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    for key in (KEY, KEY2, KEY3):
        _seed(surface, key)
    _fedban(mixin, "@loud spamming", GOWNER1, key=KEY)
    out = _fedban(mixin, "unban @loud", GOWNER1, key=KEY)
    assert "fed-unbanned" in out
    assert surface.bans.is_banned("777", KEY3, fed_ids={surface.feds.owner_fed(GOWNER1).id}) is None
    verdict = surface.acceptance_on_join(
        KEY3, {"user_id": "777", "username": "loud", "name": "Loud", "is_bot": False}
    )
    assert verdict["verdict"] == "admit"


def test_fedban_group_owner_unban_cannot_lift_owner_global_ban(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    for key in (KEY, KEY2, KEY3):
        _seed(surface, key)
    _fedban(mixin, "@loud spamming", OWNER)
    out = _fedban(mixin, "unban @loud", GOWNER1, key=KEY)
    assert "bot owner's global ban still stands" in out
    assert surface.bans.is_banned("777", KEY2, fed_ids={"fed-auto"}) is not None
    assert _ban_calls(adapter, "unban") == []


def test_fedban_owner_unban_lifts_owner_fed_record_too(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _owner(mixin)
    for key in (KEY, KEY2, KEY3):
        _seed(surface, key)
    _fedban(mixin, "@loud spamming", GOWNER1, key=KEY)
    out = _fedban(mixin, "unban @loud", OWNER)
    assert "fed-unbanned" in out
    assert not [b for b in surface.bans.bans_for("777") if b.active and b.scope == "global"]
    verdict = surface.acceptance_on_join(
        KEY3, {"user_id": "777", "username": "loud", "name": "Loud", "is_bot": False}
    )
    assert verdict["verdict"] == "admit"


# ── the scammer label stays warn-only ──────────────────────────


def test_scammer_label_alone_never_bans(tmp_path):
    mixin, surface, adapter = _rig(tmp_path)
    _seed(surface)
    _seed(surface, KEY2)
    surface.reputation.add_record(
        person={"ids": {"telegram-bot": "777"}, "usernames": ["loud"]},
        category="scam",
        note="known scammer",
        source_group=KEY,
        source_platform="telegram-bot",
        confirmed_by=OWNER,
        confirmed_by_label="Owner",
    )
    check = surface.reputation_join_check(KEY, "777", username="loud")
    assert check["found"] is True
    # ...but no ban exists, no platform call was made, and the
    # join gate does not decline them for a fed ban.
    assert surface.bans.is_banned("777", KEY2, fed_ids={"fed-auto"}) is None
    assert not [b for b in surface.bans.bans_for("777") if b.active and b.fed_id == "fed-auto"]
    assert _ban_calls(adapter) == []
    verdict = surface.acceptance_on_join(
        KEY2, {"user_id": "777", "username": "loud", "name": "Loud", "is_bot": False}
    )
    assert not any(
        a.get("kind") == "ban" and a.get("rule") == "fedban" for a in verdict.get("actions") or []
    )


# ── persistence across a restart ───────────────────────────────


def test_fedban_persists_across_restart(tmp_path):
    mixin, surface, adapter, root = _rig_file(tmp_path)
    _owner(mixin)
    for key in (KEY, KEY2, KEY3):
        _seed(surface, key)
    _fedban(mixin, "@loud spamming", OWNER)
    _fedban(mixin, "refresh", GOWNER1, key=KEY)
    # A restart: fresh surface objects on the same files.
    surface2 = GroupSurface(
        GroupStore(root / "groups.json").load(),
        ban_list=BanList(root / "bans.json"),
        federations=FederationStore(root / "federations.json"),
    )
    assert surface2.bans.is_banned("777", KEY2, fed_ids={"fed-auto"}) is not None
    assert surface2.feds.group_owner(KEY) == GOWNER1
    assert surface2.feds.auto_fed() is not None
    assert surface2.feds.auto_fed().enabled is True
    # The personal federation survives too, with its groups.
    owner_fed = surface2.feds.owner_fed(GOWNER1)
    assert owner_fed is not None
    assert sorted(owner_fed.groups) == sorted([KEY, KEY3])
    verdict = surface2.acceptance_on_join(
        KEY3, {"user_id": "777", "username": "loud", "name": "Loud", "is_bot": False}
    )
    assert verdict["verdict"] == "decline"
    # And the unban clears the record across the restart too.
    from nomorals.agents.partner.runtime_group import RuntimeGroupMixin

    mixin2 = RuntimeGroupMixin()
    mixin2._group_surface = lambda: surface2  # type: ignore[method-assign]
    mixin2._group_adapter = lambda platform: adapter  # type: ignore[method-assign]
    _owner(mixin2)
    _fedban(mixin2, "unban @loud", OWNER)
    surface3 = GroupSurface(
        GroupStore(root / "groups.json").load(),
        ban_list=BanList(root / "bans.json"),
        federations=FederationStore(root / "federations.json"),
    )
    assert surface3.bans.is_banned("777", KEY2, fed_ids={"fed-auto"}) is None


# ── nm fedban: the console surface ─────────────────────────────


def _context(tmp_path):
    return SimpleNamespace(settings=SimpleNamespace(workspace_dir=str(tmp_path)))


def _run_nm(tmp_path, action, rest=None, as_json=False):
    from nomorals.cmdline.commands.fedban import _cmd_fedban

    args = argparse.Namespace(fedban_action=action, fedban_rest=list(rest or []), json=as_json)
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = _cmd_fedban(args, _context(tmp_path))
    return code, out.getvalue(), err.getvalue()


def test_nm_fedban_status_scope_preview(tmp_path):
    surface = default_surface(tmp_path)
    for key in (KEY, KEY2):
        _seed(surface, key)
    code, out, _ = _run_nm(tmp_path, "status")
    assert code == 0
    assert "ON" in out and KEY in out and KEY2 in out
    assert "live federation bans: 0" in out
    code, out, _ = _run_nm(tmp_path, "scope")
    assert code == 0 and KEY in out and KEY2 in out
    code, out, _ = _run_nm(tmp_path, "preview", ["777"])
    assert code == 0
    assert "preview for 777" in out and "nothing banned yet" in out
    # No ban was written by any of the read commands.
    surface2 = default_surface(tmp_path)
    assert not [b for b in surface2.bans.bans_for("777") if b.active and b.fed_id == "fed-auto"]


def test_nm_fedban_status_json(tmp_path):
    surface = default_surface(tmp_path)
    _seed(surface)
    code, out, _ = _run_nm(tmp_path, "status", as_json=True)
    assert code == 0
    import json as _json

    data = _json.loads(out)
    assert data["id"] == "fed-auto" and data["enabled"] is True
    assert data["groups"] == [KEY]


def test_nm_fedban_on_off_flips_the_switch(tmp_path):
    surface = default_surface(tmp_path)
    _seed(surface)
    code, out, _ = _run_nm(tmp_path, "off")
    assert code == 0 and "OFF" in out
    assert default_surface(tmp_path).feds.auto_fed().enabled is False
    code, out, _ = _run_nm(tmp_path, "on")
    assert code == 0 and "ON" in out
    assert default_surface(tmp_path).feds.auto_fed().enabled is True


def test_nm_fedban_ban_and_unban_are_refused(tmp_path):
    code, _out, err = _run_nm(tmp_path, "ban", ["777"])
    assert code == 2
    assert "/fedban" in err and "live chat" in err
    code, _out, err = _run_nm(tmp_path, "unban", ["777"])
    assert code == 2 and "/fedban unban" in err


# ── the fedban brain tool ──────────────────────────────────────


def _tool_fn(tmp_path):
    from nomorals.tools.fedban import register

    captured: dict = {}

    class _Registry:
        def __init__(self):
            self.context = _context(tmp_path)

        def register(self, name, **kwargs):
            def deco(fn):
                captured[name] = fn
                return fn

            return deco

    register(_Registry())
    return captured["fedban"]


def test_fedban_tool_scope_preview_and_refusals(tmp_path):
    surface = default_surface(tmp_path)
    for key in (KEY, KEY2):
        _seed(surface, key)
    fn = _tool_fn(tmp_path)
    res = fn(action="scope")
    assert res["ok"] is True
    assert KEY in res["text"] and KEY2 in res["text"]
    res = fn(action="preview", user="777")
    assert res["ok"] is True
    assert "preview for 777" in res["text"]
    assert "nothing banned yet" in res["text"]
    res = fn(action="ban", user="777")
    assert res["ok"] is True and "/fedban" in res["text"]
    res = fn(action="unban", user="777")
    assert res["ok"] is True and "/fedban unban" in res["text"]
    res = fn(action="preview")
    assert res["ok"] is False  # preview needs a user
    # The tool banned nobody.
    assert not [
        b
        for b in default_surface(tmp_path).bans.bans_for("777")
        if b.active and b.fed_id == "fed-auto"
    ]
