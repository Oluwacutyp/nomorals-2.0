"""Wave-17 N: MTProto roster sync — bot-token primary, companion
fallback, identity-ledger identity layer.

Pins the corrected platform truth: the HTTP Bot API cannot list
members (bot-only tracking starts when Devon is added, inactive
= last seen by the bot, pre-existing silent members invisible),
but a bot-token MTProto session can ``channels.getParticipants``
where the bot is admin and receives ``updateUserName`` /
``updateUserStatus`` peer updates.  That route is primary and
public (api_id/api_hash provisioned once by the bot operator);
the companion userbot is owner-consented fallback only.  Hidden
members stay unknown, identity history is per-group opt-in /
per-user opt-out with announcements only into common groups,
flood-waits are honoured, and no route needs any particular
human in the group.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from nomorals.community.companion_sync import (
    BotMtprotoProvisioning,
    BotMtprotoSyncEngine,
    CallableBotParticipantSource,
    CallableCompanionSource,
    CompanionSyncConfig,
    CompanionSyncEngine,
    ConsentError,
    ConsentStore,
    FloodWaitError,
    GroupSyncPolicyStore,
    IdentityLedger,
    RosterSyncRouter,
    normalize_last_seen_class,
    render_coverage,
    sanitize_participant,
)
from nomorals.community.member_registry import BotApiLimitedRosterAdapter, MemberRegistry

NOW = 1_800_000_000.0
DAY = 86400.0
G = "telegram:-100123"
G2 = "telegram:-100999"
OWNER = "900"
COMPANION = "777"
BOT = "555"

# Pre-existing silent member: in the group long before Devon,
# never texted.  Only an MTProto enumeration can discover her.
SILENT = {"id": 11, "first_name": "Quiet", "last_name": "Quinn",
          "username": "quinn", "phone": "+15550102030",
          "access_hash": 424242, "bio": "private",
          "status": "UserStatusLastMonth",
          "was_online": NOW - 40 * DAY, "joined_at": NOW - 300 * DAY}
SPEAKER = {"id": 12, "first_name": "Loud", "username": "loud",
           "status": "UserStatusRecently"}
GROUP_OWNER = {"id": 900, "first_name": "Olive", "role": "creator",
               "status": "UserStatusOnline"}
ROSTER = [GROUP_OWNER, SILENT, SPEAKER]


class FakeClock:
    def __init__(self, now=NOW):
        self.now = now
        self.sleeps = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def _config(**kw):
    kw.setdefault("min_page_interval_s", 0)
    kw.setdefault("min_sync_interval_s", 3600)
    return CompanionSyncConfig(**kw)


class SimulatedBotSource:
    """Simulated bot-token MTProto session: getParticipants
    offset paging + bot standing.  Counts every call; a
    dialog-list verb exists only to prove it is never used."""

    def __init__(self, roster=ROSTER, *, present=True, admin=True,
                 hidden=False, count=None, page_size=None,
                 flood_on_page=None, flood_seconds=30):
        self.roster = list(roster)
        self.present, self.admin = present, admin
        self.hidden, self.count = hidden, count
        self.page_size = page_size
        self.flood_on_page = flood_on_page
        self.flood_seconds = flood_seconds
        self.status_calls = 0
        self.page_calls = []
        self.dialog_calls = 0
        self.send_calls = 0

    def bot_status(self, group_key):
        self.status_calls += 1
        return {"present": self.present, "user_id": BOT,
                "is_admin": self.admin, "is_bot": True,
                "username": "devonbot",
                "participants_hidden": self.hidden}

    def fetch_participants_page(self, group_key, *, offset=0,
                                limit=200, filter="recent"):
        self.page_calls.append((group_key, offset, limit))
        if self.flood_on_page is not None and \
                len(self.page_calls) == self.flood_on_page:
            self.flood_on_page = None
            raise FloodWaitError(self.flood_seconds)
        size = self.page_size or limit
        rows = self.roster[offset:offset + size]
        nxt = offset + len(rows)
        return {"participants": rows,
                "count": self.count if self.count is not None
                else len(self.roster),
                "hidden_members": self.hidden,
                "next_offset": nxt if nxt < len(self.roster)
                else None}

    def list_dialogs(self):  # must never be called
        self.dialog_calls += 1
        return [G, G2]

    def send_message(self, *a):  # must never be called
        self.send_calls += 1


class SimulatedCompanionSource:
    """Simulated companion MTProto participant source."""

    def __init__(self, roster=ROSTER, *, present=True, admin=True,
                 user_id=COMPANION, page_size=None,
                 flood_on_page=None, flood_seconds=30,
                 on_page=None):
        self.roster = list(roster)
        self.present, self.admin = present, admin
        self.user_id = user_id
        self.page_size = page_size
        self.flood_on_page = flood_on_page
        self.flood_seconds = flood_seconds
        self.on_page = on_page
        self.status_calls = 0
        self.page_calls = []
        self.dialog_calls = 0
        self.send_calls = 0

    def companion_status(self, group_key):
        self.status_calls += 1
        return {"present": self.present, "user_id": self.user_id,
                "is_admin": self.admin, "is_bot": False,
                "username": "devon_companion"}

    def fetch_participants(self, group_key, *, cursor=None,
                           limit=200):
        self.page_calls.append((group_key, cursor, limit))
        if self.on_page:
            self.on_page(len(self.page_calls))
        if self.flood_on_page is not None and \
                len(self.page_calls) == self.flood_on_page:
            self.flood_on_page = None
            raise FloodWaitError(self.flood_seconds)
        offset = cursor or 0
        size = self.page_size or limit
        rows = self.roster[offset:offset + size]
        nxt = offset + len(rows)
        return {"participants": rows,
                "roster_total": len(self.roster),
                "next_cursor": nxt if nxt < len(self.roster)
                else None}

    def list_dialogs(self):
        self.dialog_calls += 1
        return [G, G2]

    def send_message(self, *a):
        self.send_calls += 1


def _store(tmp_path, clock):
    return ConsentStore(data_dir=tmp_path, clock=clock)


def _provisioning(**kw):
    kw.setdefault("api_id", 123456)
    kw.setdefault("api_hash_secret_ref", "vault:telegram/api_hash")
    kw.setdefault("bot_token_secret_ref", "vault:telegram/bot")
    kw.setdefault("expected_bot_user_id", BOT)
    return BotMtprotoProvisioning(**kw)


def _bot_engine(tmp_path, clock, source=None, **kw):
    return BotMtprotoSyncEngine(
        source or SimulatedBotSource(), _provisioning(**kw.pop(
            "provisioning", {})),
        _store(tmp_path, clock), config=_config(**kw),
        clock=clock, sleeper=clock.sleep)


def _companion_engine(tmp_path, clock, source=None, store=None,
                      **kw):
    return CompanionSyncEngine(
        source or SimulatedCompanionSource(),
        store or _store(tmp_path, clock), config=_config(**kw),
        clock=clock, sleeper=clock.sleep)


def _grant(store, group=G, **kw):
    kw.setdefault("granted_by", OWNER)
    kw.setdefault("granted_by_role", "owner")
    kw.setdefault("companion_user_id", COMPANION)
    kw.setdefault("companion_invited_and_admin_ack", True)
    return store.grant(group, **kw)


def _registry(tmp_path):
    return MemberRegistry(data_dir=tmp_path / "reg")


# -- primary route: bot-token MTProto -------------------------------

def test_bot_mtproto_discovers_silent_preexisting(tmp_path):
    clock = FakeClock()
    reg = _registry(tmp_path)
    # HTTP bot-only first: speaker known, silent invisible,
    # unknown count unknown (never 0).
    reg.observe_activity(G, platform="telegram", user_id="12",
                         name="Loud", kind="message", at=NOW)
    reg.reconcile_with_adapter(G, BotApiLimitedRosterAdapter(),
                               platform="telegram", at=NOW)
    cov = reg.coverage(G)
    assert cov["known"] == 1 and cov["unknown_count"] is None
    assert [m["label"] for m in reg.members(G)] == ["Loud"]

    engine = _bot_engine(tmp_path, clock)
    out = engine.sync_into_registry(reg, G)
    assert out["sync"]["outcome"] == "synced"
    assert out["sync"]["route"] == "bot_mtproto"
    labels = {m["label"] for m in reg.members(G)}
    assert labels == {"Olive", "Quiet Quinn", "Loud"}
    quiet = [m for m in reg.members(G)
             if m["label"] == "Quiet Quinn"][0]
    assert quiet["silent_never_texted"] is True
    assert quiet["account_last_seen_class"] == "last_month"
    assert quiet["account_last_seen_at"] is None  # class only
    assert quiet["joined_at"] == NOW - 300 * DAY
    cov = out["coverage"]
    assert cov["mode"] == "bot_mtproto" and cov["complete"]
    assert cov["unknown_count"] == 0 and cov["known"] == 3


def test_bot_route_needs_admin_and_provisioning(tmp_path):
    clock = FakeClock()
    # Not admin: no enumeration, remedy names group's admins.
    src = SimulatedBotSource(admin=False)
    engine = _bot_engine(tmp_path, clock, src)
    result = engine.sync_group(G)
    assert result.outcome == "bot_not_admin"
    assert src.page_calls == [] and result.rows == []
    assert "promote" in result.remedy
    # Not provisioned: no source call at all.
    src2 = SimulatedBotSource()
    engine2 = BotMtprotoSyncEngine(
        src2, BotMtprotoProvisioning(), _store(tmp_path, clock),
        config=_config(), clock=clock, sleeper=clock.sleep)
    result2 = engine2.sync_group(G)
    assert result2.outcome == "not_provisioned"
    assert "api_id" in result2.error
    assert src2.status_calls == 0 and src2.page_calls == []
    # Provisioning status never renders credential material.
    status = _provisioning().to_dict()
    assert status["ready"] and "vault" not in str(status)
    env = BotMtprotoProvisioning.from_env_presence(
        {"TELEGRAM_API_ID": "42", "TELEGRAM_API_HASH": "secret",
         "TELEGRAM_BOT_TOKEN": "secret2"})
    assert env.ready and "secret" not in str(env.to_dict())


def test_hidden_members_coverage_honesty(tmp_path):
    clock = FakeClock()
    reg = _registry(tmp_path)
    # Platform count says 10, rows show 3, list flagged hidden.
    src = SimulatedBotSource(hidden=True, count=10)
    engine = _bot_engine(tmp_path, clock, src)
    out = engine.sync_into_registry(reg, G)
    assert out["sync"]["outcome"] == "truncated"
    assert out["sync"]["complete"] is False
    cov = out["coverage"]
    assert cov["known"] == 3 and cov["roster_total"] == 10
    assert cov["unknown_count"] == 7  # hidden are unknown
    assert "hides some members" in out["sync"]["limitation"]
    text = render_coverage(cov)
    assert "unknown members: 7" in text
    # Count mismatch alone (no hidden flag) is also partial.
    clock2 = FakeClock()
    src2 = SimulatedBotSource(count=5)
    result = _bot_engine(tmp_path / "b", clock2, src2) \
        .sync_group(G)
    assert result.complete is False
    assert "count exceeds" in result.limitation


def test_bot_route_paging_rate_limit_and_flood(tmp_path):
    clock = FakeClock()
    src = SimulatedBotSource(page_size=2)
    engine = _bot_engine(tmp_path, clock, src)
    result = engine.sync_group(G)
    assert result.outcome == "synced" and result.pages == 2
    assert len(result.rows) == 3
    # Per-group interval: immediate re-sync refused, no calls.
    calls = len(src.page_calls)
    again = engine.sync_group(G)
    assert again.outcome == "rate_limited"
    assert again.retry_at == NOW + 3600
    assert len(src.page_calls) == calls
    # Flood-wait honoured in full, then same page retried.
    clock2 = FakeClock()
    src2 = SimulatedBotSource(flood_on_page=1, flood_seconds=45)
    engine2 = _bot_engine(tmp_path / "f", clock2, src2)
    result2 = engine2.sync_group(G)
    assert result2.outcome == "synced"
    assert clock2.sleeps == [45]
    assert result2.flood_waits_honoured_s == 45
    # Long flood defers instead of parking the lane / retrying.
    clock3 = FakeClock()
    src3 = SimulatedBotSource(flood_on_page=1,
                              flood_seconds=9999)
    engine3 = _bot_engine(tmp_path / "g", clock3, src3)
    result3 = engine3.sync_group(G)
    assert result3.outcome == "flood_wait"
    assert result3.retry_at == NOW + 9999 and result3.rows == []
    assert clock3.sleeps == []
    # Gate persists: next attempt makes no source call.
    status_calls = src3.status_calls
    assert engine3.sync_group(G).outcome == "flood_wait"
    assert src3.status_calls == status_calls


def test_roster_sync_can_be_disabled_by_group_admins(tmp_path):
    clock = FakeClock()
    src = SimulatedBotSource()
    engine = _bot_engine(tmp_path, clock, src)
    engine.policies.set_policy(G, actor="901",
                               actor_role="admin",
                               roster_sync_enabled=False)
    result = engine.sync_group(G)
    assert result.outcome == "roster_sync_disabled"
    assert src.status_calls == 0
    with pytest.raises(ConsentError):
        engine.policies.set_policy(G, actor="12",
                                   actor_role="member",
                                   roster_sync_enabled=True)


# -- identity ledger: identity-ledger layer, privacy gates ------------------

def _identity_setup(tmp_path, clock):
    """Two groups sharing user 11; history+announce on in G,
    history only in G2.  Baseline via bot roster syncs."""
    policies = GroupSyncPolicyStore(data_dir=tmp_path,
                                    clock=clock)
    ledger = IdentityLedger(policies, clock=clock)
    for group, announce in ((G, True), (G2, False)):
        policies.set_policy(
            group, actor=OWNER, actor_role="owner",
            identity_history_enabled=True,
            announce_name_changes=announce)
        ledger.record_roster(group, [
            {"user_id": "11", "name": "Quiet Quinn",
             "username": "quinn", "role": "member",
             "account_last_seen_class": "last_month"},
            {"user_id": "12", "name": "Loud",
             "username": "loud", "role": "member"}],
            complete=True, at=NOW)
    return policies, ledger


def test_name_change_announces_common_groups_only(tmp_path):
    clock = FakeClock()
    policies, ledger = _identity_setup(tmp_path, clock)
    out = ledger.observe_peer_update(
        {"_": "updateUserName", "user_id": 11,
         "first_name": "Quinn", "last_name": "Newname",
         "usernames": [{"username": "quinn_new"}]}, at=NOW + DAY)
    assert out["recorded"] and len(out["changes"]) == 2
    # Announced only where enabled (G), though user is in both.
    assert {a["group_key"] for a in out["announcements"]} == {G}
    assert len(out["announcements"]) == 2  # name + username
    assert "Quiet Quinn → Quinn Newname" in \
        out["announcements"][0]["text"]
    # History visible from a common opted-in group...
    hist = ledger.history_for("11", requesting_group=G2)
    assert hist["ok"] and len(hist["events"]) == 2
    # ...never from a group the user is not in.
    stranger = ledger.history_for("11",
                                  requesting_group="telegram:-1")
    assert not stranger["ok"] and "common group" in \
        stranger["reason"]
    # No-change update logs nothing.
    again = ledger.observe_peer_update(
        {"_": "updateUserName", "user_id": 11,
         "first_name": "Quinn", "last_name": "Newname"}, at=NOW)
    assert again["changes"] == []


def test_identity_optout_per_group_and_global(tmp_path):
    clock = FakeClock()
    policies, ledger = _identity_setup(tmp_path, clock)
    # Opt out in G: announce stops there, history refused there,
    # G2 (history on, announce off) still records.
    policies.set_user_optout(G, "11", actor="11")
    out = ledger.observe_peer_update(
        {"_": "updateUserName", "user_id": 11,
         "first_name": "Hidden", "last_name": "Now"},
        at=NOW + DAY)
    assert out["announcements"] == []
    assert not ledger.history_for("11", requesting_group=G)["ok"]
    assert ledger.history_for("11", requesting_group=G2)["ok"]
    # Global opt-out: nothing recorded at all.
    policies.set_user_optout("*", "11", actor="11")
    out2 = ledger.observe_peer_update(
        {"_": "updateUserName", "user_id": 11,
         "first_name": "Never", "last_name": "Stored"},
        at=NOW + 2 * DAY)
    assert out2["recorded"] is False
    # Global opt-out also gates history reads everywhere.
    assert not ledger.history_for("11",
                                  requesting_group=G2)["ok"]
    policies.set_user_optout("*", "11", actor="11",
                             opted_out=False)
    hist = ledger.history_for("11", requesting_group=G2)
    assert all(e["new_value"] != "Never Stored"
               for e in hist["events"])
    # Nobody can opt someone else out globally.
    with pytest.raises(ConsentError):
        policies.set_user_optout("*", "12", actor="11")


def test_identity_history_default_off_and_status_class_only(
        tmp_path):
    clock = FakeClock()
    policies = GroupSyncPolicyStore(data_dir=tmp_path,
                                    clock=clock)
    ledger = IdentityLedger(policies, clock=clock)
    # Default policy: history off -> observation stores nothing.
    ledger.record_roster(G, [{"user_id": "11", "name": "Quinn",
                              "role": "member"}],
                         complete=True, at=NOW)
    out = ledger.observe_peer_update(
        {"_": "updateUserName", "user_id": 11,
         "first_name": "Changed"}, at=NOW + DAY)
    assert out["recorded"] is False
    assert not ledger.history_for("11", requesting_group=G)["ok"]
    # Enable, baseline, then status update: class only logged,
    # exact was_online bucketed+dropped, no announce by default.
    policies.set_policy(G, actor=OWNER, actor_role="owner",
                        identity_history_enabled=True,
                        announce_name_changes=True)
    ledger.observe_identity("11", display_name="Quinn",
                            status_class="last_month", at=NOW)
    out2 = ledger.observe_peer_update(
        {"_": "updateUserStatus", "user_id": 11,
         "status": "UserStatusOffline",
         "was_online": NOW + DAY - 3600}, at=NOW + DAY)
    assert [c["kind"] for c in out2["changes"]] == ["status_change"]
    assert out2["changes"][0]["new_value"] == "recently"
    assert out2["announcements"] == []
    assert str(int(NOW)) not in str(out2)


def test_roster_diff_join_admin_leave_after_baseline(tmp_path):
    clock = FakeClock()
    policies = GroupSyncPolicyStore(data_dir=tmp_path,
                                    clock=clock)
    policies.set_policy(G, actor=OWNER, actor_role="owner",
                        identity_history_enabled=True,
                        announce_name_changes=True,
                        announce_roster_changes=True)
    ledger = IdentityLedger(policies, clock=clock)
    base = [{"user_id": "11", "name": "Quinn", "role": "member"},
            {"user_id": "12", "name": "Loud", "role": "member"}]
    first = ledger.record_roster(G, base, complete=True, at=NOW)
    assert first["baseline"] and first["announcements"] == []
    nxt = [{"user_id": "11", "name": "Quinn", "role": "admin"},
           {"user_id": "13", "name": "New", "role": "member"}]
    second = ledger.record_roster(G, nxt, complete=True,
                                  at=NOW + DAY)
    kinds = {c["kind"] for c in second["changes"]}
    assert kinds == {"join", "leave", "admin_change"}
    texts = " | ".join(a["text"]
                       for a in second["announcements"])
    assert "New joined" in texts and "Loud left" in texts
    assert "now admin" in texts
    # Incomplete enumeration never infers leaves.
    third = ledger.record_roster(G, nxt[:1], complete=False,
                                 at=NOW + 2 * DAY)
    assert all(c["kind"] != "leave" for c in third["changes"])


# -- companion fallback: consent law ---------------------------------

def test_companion_consent_absent_means_no_sync_no_probe(
        tmp_path):
    clock = FakeClock()
    src = SimulatedCompanionSource()
    engine = _companion_engine(tmp_path, clock, src)
    result = engine.sync_group(G)
    assert result.outcome == "no_consent" and result.rows == []
    assert src.status_calls == 0 and src.page_calls == []
    assert src.dialog_calls == 0 and src.send_calls == 0
    assert "group's owner" in result.remedy


def test_companion_grant_law_owner_only_scoped_ack(tmp_path):
    clock = FakeClock()
    store = _store(tmp_path, clock)
    with pytest.raises(ConsentError):  # admin cannot grant
        _grant(store, granted_by="901", granted_by_role="admin")
    with pytest.raises(ConsentError):  # no invite/admin ack
        _grant(store, companion_invited_and_admin_ack=False)
    with pytest.raises(ConsentError):  # owner's own account
        _grant(store, companion_user_id=OWNER)
    with pytest.raises(ConsentError):  # mass-DM scope refused
        _grant(store, scope=("roster", "mass_dm"))
    record = _grant(store)
    assert record.state(NOW) == "active"
    assert store.consented_groups(at=NOW) == [G]
    events = store.consent_events(G)
    assert events[0]["event"] == "granted"
    assert events[0]["actor_role"] == "owner"


def test_companion_revoked_stops_and_mid_sync_discards(tmp_path):
    clock = FakeClock()
    store = _store(tmp_path, clock)
    _grant(store)
    src = SimulatedCompanionSource()
    engine = _companion_engine(tmp_path, clock, src, store=store)
    assert engine.sync_group(G).outcome == "synced"
    # Admin revokes: stopping is easy; sync + probe stop.
    store.revoke(G, revoked_by="901", revoked_by_role="admin")
    clock.now += 7200
    calls = (src.status_calls, len(src.page_calls))
    result = engine.sync_group(G)
    assert result.outcome == "consent_revoked"
    assert (src.status_calls, len(src.page_calls)) == calls
    # Revocation mid-pagination discards fetched rows.
    store2 = _store(tmp_path / "m", clock)
    _grant(store2)

    def revoke_on_page_two(n):
        if n == 2:
            store2.revoke(G, revoked_by=OWNER,
                          revoked_by_role="owner")

    src2 = SimulatedCompanionSource(page_size=1,
                                    on_page=revoke_on_page_two)
    engine2 = _companion_engine(tmp_path / "m", clock, src2,
                                store=store2)
    result2 = engine2.sync_group(G)
    assert result2.outcome == "aborted_consent_revoked"
    assert result2.rows == []


def test_companion_presence_admin_and_identity_verified(
        tmp_path):
    clock = FakeClock()
    for kwargs, outcome in (
            ({"present": False}, "companion_absent"),
            ({"admin": False}, "companion_not_admin"),
            ({"user_id": "999"}, "companion_mismatch")):
        sub = tmp_path / outcome
        store = _store(sub, clock)
        _grant(store)
        src = SimulatedCompanionSource(**kwargs)
        engine = _companion_engine(sub, clock, src, store=store)
        result = engine.sync_group(G)
        assert result.outcome == outcome, kwargs
        assert src.page_calls == [] and result.rows == []
        assert result.remedy  # names group's owner/admins


def test_companion_flood_wait_backoff(tmp_path):
    clock = FakeClock()
    store = _store(tmp_path, clock)
    _grant(store)
    src = SimulatedCompanionSource(flood_on_page=1,
                                   flood_seconds=20)
    engine = _companion_engine(tmp_path, clock, src, store=store)
    result = engine.sync_group(G)
    assert result.outcome == "synced"
    assert clock.sleeps == [20]
    # Long flood: defer, discard, gate persists account-wide.
    clock2 = FakeClock()
    store2 = _store(tmp_path / "x", clock2)
    _grant(store2)
    _grant(store2, group=G2)
    src2 = SimulatedCompanionSource(flood_on_page=1,
                                    flood_seconds=5000)
    engine2 = _companion_engine(tmp_path / "x", clock2, src2,
                                store=store2)
    assert engine2.sync_group(G).outcome == "flood_wait"
    calls = src2.status_calls
    assert engine2.sync_group(G2).outcome == "flood_wait"
    assert src2.status_calls == calls  # gate is account-level


# -- router: primary first, fallback only, bot-only honesty ----------

def test_router_prefers_bot_and_falls_back_to_companion(
        tmp_path):
    clock = FakeClock()
    reg = _registry(tmp_path)
    store = _store(tmp_path, clock)
    bot_src = SimulatedBotSource()
    bot = BotMtprotoSyncEngine(bot_src, _provisioning(), store,
                               config=_config(), clock=clock,
                               sleeper=clock.sleep)
    comp_src = SimulatedCompanionSource()
    companion = CompanionSyncEngine(comp_src, store,
                                    config=_config(), clock=clock,
                                    sleeper=clock.sleep)
    router = RosterSyncRouter(bot, companion)
    out = router.sync_into_registry(reg, G)
    assert out["route"] == "bot_mtproto"
    assert comp_src.status_calls == 0  # fallback untouched
    assert {m["label"] for m in reg.members(G)} == \
        {"Olive", "Quiet Quinn", "Loud"}

    # Bot demoted + owner consented to companion: fallback runs.
    clock2 = FakeClock()
    reg2 = _registry(tmp_path / "r2")
    store2 = _store(tmp_path / "r2", clock2)
    _grant(store2)
    bot2 = BotMtprotoSyncEngine(
        SimulatedBotSource(admin=False), _provisioning(), store2,
        config=_config(), clock=clock2, sleeper=clock2.sleep)
    comp2 = CompanionSyncEngine(
        SimulatedCompanionSource(), store2, config=_config(),
        clock=clock2, sleeper=clock2.sleep)
    out2 = RosterSyncRouter(bot2, comp2) \
        .sync_into_registry(reg2, G)
    assert out2["route"] == "companion"
    assert {m["label"] for m in reg2.members(G)} == \
        {"Olive", "Quiet Quinn", "Loud"}
    assert out2["coverage"]["mode"] == "companion"


def test_bot_only_fallback_coverage_unchanged(tmp_path):
    clock = FakeClock()
    reg = _registry(tmp_path)
    reg.observe_activity(G, platform="telegram", user_id="12",
                         name="Loud", kind="message", at=NOW)
    reg.reconcile_with_adapter(G, BotApiLimitedRosterAdapter(),
                               platform="telegram", at=NOW)
    before = reg.coverage(G)
    store = _store(tmp_path, clock)
    bot = BotMtprotoSyncEngine(
        SimulatedBotSource(admin=False), _provisioning(), store,
        config=_config(), clock=clock, sleeper=clock.sleep)
    companion = CompanionSyncEngine(
        SimulatedCompanionSource(), store, config=_config(),
        clock=clock, sleeper=clock.sleep)
    router = RosterSyncRouter(bot, companion)
    out = router.sync_into_registry(reg, G)
    assert out["route"] == "bot_only"
    assert "reconcile" not in out
    # Registry coverage byte-identical; report annotates mode,
    # unknown count and the inactive basis honestly.
    assert reg.coverage(G) == before
    cov = out["coverage"]
    assert cov["mode"] == "bot_only"
    assert cov["unknown_count"] is None
    assert "last seen by the bot" in cov["inactive_basis"]
    assert "pre-existing silent" in cov["limitation"]
    text = render_coverage(cov)
    assert "unknown members: unknown" in text
    assert "15550102030" not in text


def test_silent_discovered_only_via_mtproto_routes(tmp_path):
    clock = FakeClock()
    reg = _registry(tmp_path)
    reg.observe_activity(G, platform="telegram", user_id="12",
                         name="Loud", kind="message", at=NOW)
    # Companion without consent discovers nobody.
    store = _store(tmp_path, clock)
    companion = CompanionSyncEngine(
        SimulatedCompanionSource(), store, config=_config(),
        clock=clock, sleeper=clock.sleep)
    companion.sync_into_registry(reg, G)
    assert [m["label"] for m in reg.members(G)] == ["Loud"]
    # With owner consent (fallback), silent member appears.
    _grant(store)
    companion.sync_into_registry(reg, G)
    assert "Quiet Quinn" in {m["label"] for m in reg.members(G)}


# -- privacy: allow-listed rows, class only, tenant scope ------------

def test_sanitize_drops_phone_and_exact_last_seen():
    row, dropped = sanitize_participant(SILENT, now=NOW)
    assert dropped >= 3  # phone, access_hash, bio/was_online
    assert "phone" not in row and "access_hash" not in row
    assert "was_online" not in row
    assert "15550102030" not in str(row)
    assert row["account_last_seen_class"] == "last_month"
    # Hidden status stays unknown; exact timestamps bucket.
    hidden, _ = sanitize_participant(
        {"id": 1, "status": "UserStatusEmpty"}, now=NOW)
    assert "account_last_seen_class" not in hidden
    assert normalize_last_seen_class(
        None, now=NOW, was_online=NOW - 3600) == "recently"
    assert normalize_last_seen_class(
        None, now=NOW, was_online=NOW - 90 * DAY) == "long_ago"
    assert normalize_last_seen_class("hidden", now=NOW) == ""
    # Nested participant+user (getParticipants bridge shape).
    nested, _ = sanitize_participant(
        {"participant": {"user_id": 5, "date": NOW - DAY},
         "user": {"id": 5, "first_name": "Nia",
                  "phone": "+15550001111",
                  "status": "UserStatusLastWeek"}}, now=NOW)
    assert nested["name"] == "Nia"
    assert nested["joined_at"] == NOW - DAY
    assert nested["account_last_seen_class"] == "last_week"
    assert "15550001111" not in str(nested)


def test_tenant_scope_and_no_cross_group_leak(tmp_path):
    clock = FakeClock()
    store = _store(tmp_path, clock)
    _grant(store, group=G)
    engine = _companion_engine(tmp_path, clock, store=store)
    # Consented sweep touches G only, never G2/dialogs.
    out = engine.sync_consented_groups()
    assert list(out["groups"]) == [G]
    assert store.consent(G2) is None
    # Status renders no grantor/companion ids, no phone.
    status = engine.status(G)
    assert status["consent"] == "active"
    assert OWNER not in str(status["coverage"])
    assert "15550102030" not in str(status)
    # Doctor is aggregate only.
    assert store.doctor(at=NOW)["consents"]["active"] == 1


def test_callable_sources_seam(tmp_path):
    clock = FakeClock()
    bot_src = CallableBotParticipantSource(
        lambda g: {"present": True, "user_id": BOT,
                   "is_admin": True},
        lambda g, offset=0, limit=200, filter="recent":
        {"participants": ROSTER, "count": len(ROSTER)})
    engine = BotMtprotoSyncEngine(
        bot_src, _provisioning(), _store(tmp_path, clock),
        config=_config(), clock=clock, sleeper=clock.sleep)
    assert engine.sync_group(G).outcome == "synced"
    store = _store(tmp_path / "c", clock)
    _grant(store)
    comp_src = CallableCompanionSource(
        lambda g: {"present": True, "user_id": COMPANION,
                   "is_admin": True},
        lambda g, cursor=None, limit=200:
        {"participants": ROSTER, "roster_total": len(ROSTER)})
    companion = CompanionSyncEngine(
        comp_src, store, config=_config(), clock=clock,
        sleeper=clock.sleep)
    assert companion.sync_group(G).outcome == "synced"
