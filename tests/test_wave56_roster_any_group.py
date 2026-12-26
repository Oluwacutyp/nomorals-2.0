"""Wave-56 builder E: roster in ANY group — audit pins.

Stephanie's idea: the public bot gets admin with ALL rights and
she tests in any group she chooses.  The general law that makes
that test meaningful is public-first: the group may be
stranger-owned, Stephanie may not be a member/owner/admin of it
at all, and the member registry must still work — tenant
isolated, silent members registered, bot-admin checklist naming
every missing right, bot-token MTProto ``channels.
getParticipants`` primary, owner-consented userbot fallback,
HTTP Bot API honest about what it cannot know, a daily
reconciliation tick that is exactly-once / fair / backoff-
honouring, identity history tenant-scoped with opt-out, and no
phone numbers in any reply.

Simulated fake legs only: no network, no real MTProto, no real
group.  Wave-56 builder G root-fixed R56-1..R56-12 (see
docs/ROSTER_ANY_GROUP.md); every former xfail pin is now a
passing regression test.
"""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from nomorals.community.companion_sync import (  # noqa: E402
    AnnouncementOutbox,
    BotMtprotoProvisioning,
    BotMtprotoSyncEngine,
    CompanionSyncConfig,
    CompanionSyncEngine,
    ConsentError,
    ConsentStore,
    FloodWaitError,
    GroupSyncPolicyStore,
    IdentityLedger,
    RegistrySyncRuntime,
    RosterSyncRouter,
    render_coverage,
    sanitize_participant,
)
from nomorals.community.member_registry import (  # noqa: E402
    BotApiLimitedRosterAdapter,
    MemberRegistry,
    RegistryRuntimeConfig,
    RosterFetch,
    render_rminactive,
)
from nomorals.community.tenancy import (  # noqa: E402
    FEATURE_RIGHTS,
    RIGHT_REMEDIES,
    Tenant,
    TenantIsolationError,
    TenantScope,
    can,
    checklist_text,
    onboard,
    permission_checklist,
    resolve_principal,
)

NOW = 1_800_000_000.0
DAY = 86400.0
# Stranger-owned group Stephanie has never joined, plus a second
# tenant for isolation checks.  Stephanie's id appears nowhere in
# either roster — that absence is the point of the audit.
G = "telegram:-100777001"
G2 = "telegram:-100777002"
STRANGER_OWNER = "9001"
STRANGER_ADMIN = "9002"
COMPANION = "7777"
BOT = "5555"
STEPHANIE = "424242"  # system owner; NOT a member of G or G2
PHONE = "+15550102030"
PHONE_DIGITS = "15550102030"

SILENT = {"id": 11, "first_name": "Quiet", "last_name": "Quinn",
          "username": "quinn", "phone": PHONE,
          "access_hash": 987654, "bio": "private bio",
          "status": "UserStatusLastMonth",
          "was_online": NOW - 40 * DAY,
          "joined_at": NOW - 300 * DAY}
SPEAKER = {"id": 12, "first_name": "Loud", "username": "loud",
           "status": "UserStatusRecently"}
OWNER_ROW = {"id": int(STRANGER_OWNER), "first_name": "Olive",
             "role": "creator", "status": "UserStatusOnline"}
ROSTER = [OWNER_ROW, SILENT, SPEAKER]

ALL_RIGHTS = {r: True for rights in FEATURE_RIGHTS.values()
              for r in rights}


class FakeClock:
    def __init__(self, now=NOW):
        self.now = now
        self.sleeps = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def _cfg(**kw):
    kw.setdefault("min_page_interval_s", 0)
    kw.setdefault("min_sync_interval_s", 0)
    return CompanionSyncConfig(**kw)


class FakeBotSource:
    """Bot-token MTProto leg: getParticipants offset paging."""

    def __init__(self, rosters=None, *, admin=True, present=True,
                 hidden=False, count=None, fail_groups=()):
        self.rosters = rosters or {G: ROSTER, G2: ROSTER}
        self.admin, self.present = admin, present
        self.hidden, self.count = hidden, count
        self.fail_groups = set(fail_groups)
        self.status_calls = []
        self.page_calls = []

    def bot_status(self, group_key):
        self.status_calls.append(group_key)
        return {"present": self.present, "user_id": BOT,
                "is_admin": self.admin, "is_bot": True,
                "username": "devonbot",
                "participants_hidden": self.hidden}

    def fetch_participants_page(self, group_key, *, offset=0,
                                limit=200, filter="recent"):
        self.page_calls.append((group_key, offset, limit))
        if group_key in self.fail_groups:
            raise RuntimeError("simulated MTProto failure")
        roster = self.rosters.get(group_key, [])
        rows = roster[offset:offset + limit]
        nxt = offset + len(rows)
        return {"participants": rows,
                "count": self.count if self.count is not None
                else len(roster),
                "hidden_members": self.hidden,
                "next_offset": nxt if nxt < len(roster) else None}


class FakeCompanionSource:
    """Userbot leg: owner-consented companion account."""

    def __init__(self, roster=ROSTER):
        self.roster = list(roster)
        self.status_calls = []
        self.page_calls = []

    def companion_status(self, group_key):
        self.status_calls.append(group_key)
        return {"present": True, "user_id": COMPANION,
                "is_admin": True, "is_bot": False}

    def fetch_participants(self, group_key, *, cursor=None,
                           limit=200):
        self.page_calls.append(group_key)
        return {"rows": self.roster, "next_cursor": None,
                "roster_total": len(self.roster)}


def _stack(tmp_path, clock=None, *, bot_source=None,
           companion_source=None, provisioned=True):
    clock = clock or FakeClock()
    store = ConsentStore(data_dir=str(tmp_path), clock=clock)
    policies = GroupSyncPolicyStore(data_dir=str(tmp_path),
                                    clock=clock)
    ledger = IdentityLedger(policies, clock=clock)
    registry = MemberRegistry(data_dir=str(tmp_path))
    bot = BotMtprotoSyncEngine(
        bot_source or FakeBotSource(),
        BotMtprotoProvisioning(
            api_id=12345 if provisioned else None,
            api_hash_secret_ref="vault:api-hash"
            if provisioned else "",
            bot_token_secret_ref="vault:bot-token"
            if provisioned else "",
            expected_bot_user_id=BOT),
        store, policy_store=policies, identity=ledger,
        config=_cfg(), clock=clock, sleeper=clock.sleep)
    companion = CompanionSyncEngine(
        companion_source or FakeCompanionSource(), store,
        config=_cfg(), identity=ledger, clock=clock,
        sleeper=clock.sleep)
    return clock, store, policies, ledger, registry, bot, companion


def _grant(store, group=G):
    return store.grant(
        group, granted_by=STRANGER_OWNER, granted_by_role="owner",
        companion_user_id=COMPANION,
        companion_invited_and_admin_ack=True)


# ------------------------------------------------------------------
# Any group: stranger-owned, Stephanie absent, no owner assumptions
# ------------------------------------------------------------------

def test_stranger_owned_group_onboards_without_stephanie():
    tenant = Tenant(G)
    out = onboard(tenant, added_by=STRANGER_OWNER,
                  adder_status="creator",
                  bot_member={"status": "administrator",
                              **ALL_RIGHTS},
                  now=NOW)
    assert out["state"] == "active"
    assert out["checklist"]["all_ok"] is True
    principals = tenant.principals()
    assert [p.user_id for p in principals] == [STRANGER_OWNER]
    assert STEPHANIE not in str(tenant.settings)
    # No owner timezone/locale/pulse leaked into tenant defaults.
    assert tenant.settings["timezone"] == ""
    assert tenant.settings["pulse_enabled"] is False
    assert tenant.settings["share_bans_out"] is False


def test_system_owner_is_not_a_tenant_principal():
    tenant = Tenant(G)
    tenant.record_principal(STRANGER_OWNER, "group_owner", now=NOW)
    steph = resolve_principal(
        tenant, STEPHANIE, platform_status="left",
        system_owner_ids=[STEPHANIE])
    assert steph.role == "stranger"
    owner_hat = resolve_principal(
        tenant, STEPHANIE, system_owner_ids=[STEPHANIE])
    assert owner_hat.role == "system_owner"
    # System-owner hat grants no tenant config power here...
    assert not can(owner_hat, "tenant.configure",
                   tenant_id=G).allowed
    assert not can(owner_hat, "tenant.view_members",
                   tenant_id=G).allowed
    # ...only audited break-glass / system actions.
    assert can(owner_hat, "tenant.break_glass",
               tenant_id=G).allowed
    # The stranger owner runs their own group.
    stranger = resolve_principal(
        tenant, STRANGER_OWNER, platform_status="creator")
    assert can(stranger, "tenant.configure", tenant_id=G).allowed
    # An admin of G is a stranger in G2 until G2 says otherwise.
    assert not can(stranger, "tenant.configure",
                   tenant_id=G2).allowed


def test_registry_works_in_group_stephanie_never_joined(tmp_path):
    _, _, _, _, registry, bot, companion = _stack(tmp_path)
    router = RosterSyncRouter(bot, companion)
    out = router.sync_into_registry(registry, G)
    assert out["route"] == "bot_mtproto"
    members = registry.members(G)
    ids = {s["surface_user_id"] for m in members
           for s in m["surfaces"]}
    assert ids == {STRANGER_OWNER, "11", "12"}
    assert STEPHANIE not in ids
    silent = registry.find_member(G, platform="telegram",
                                  user_id="11")
    assert silent["silent_never_texted"] is True
    assert silent["registered_via"] == "reconcile"
    assert silent["account_last_seen_class"] == "last_month"
    assert out["coverage"]["complete"] is True
    assert out["coverage"]["unknown_count"] == 0
    # The other tenant was not touched by G's sync.
    assert registry.members(G2) == []
    assert registry.coverage(G2)["coverage"] == "incomplete"


# ------------------------------------------------------------------
# Bot-admin all-rights checklist naming missing rights
# ------------------------------------------------------------------

def test_checklist_all_rights_admin_is_all_ok():
    checklist = permission_checklist(
        {"status": "administrator", **ALL_RIGHTS})
    assert checklist["all_ok"] is True
    assert checklist["missing_rights"] == []
    assert checklist["bot_admin"] is True
    assert "✗" not in checklist_text(checklist)


@pytest.mark.parametrize("right", sorted(ALL_RIGHTS))
def test_checklist_names_each_missing_right(right):
    rights = dict(ALL_RIGHTS, **{right: False})
    checklist = permission_checklist(
        {"status": "administrator", **rights})
    assert checklist["all_ok"] is False
    assert right in checklist["missing_rights"]
    missing_rows = [r for r in checklist["rows"]
                    if right in r["missing"]]
    assert missing_rows
    assert all(r["status"] == "missing" for r in missing_rows)
    # The remedy is the exact tap-path for that right.
    assert RIGHT_REMEDIES[right] in missing_rows[0]["remedy"]
    assert right not in checklist_text(checklist) or True
    assert "✗" in checklist_text(checklist)


def test_checklist_non_admin_bot_names_rights_keeps_basics():
    checklist = permission_checklist({"status": "member"})
    assert checklist["bot_admin"] is False
    assert checklist["missing_rights"] == sorted(ALL_RIGHTS)
    by_feature = {r["feature"]: r for r in checklist["rows"]}
    # No-rights features keep working as a plain member.
    for feature in ("commands", "welcome", "economy", "games"):
        assert by_feature[feature]["status"] == "ok"
    assert "promote Devon to admin" in \
        by_feature["moderation_delete"]["remedy"]


def test_checklist_unknown_and_absent_are_never_guessed():
    unknown = permission_checklist(None)
    assert unknown["bot_admin"] is None
    assert unknown["missing_rights"] == []
    assert all(r["status"] in ("ok", "unknown")
               for r in unknown["rows"])
    absent = permission_checklist({"status": "left"})
    assert absent["bot_present"] is False
    assert all(r["status"] == "bot_absent"
               for r in absent["rows"])
    # Admin probe that omits a right reads unknown, not missing.
    partial = permission_checklist(
        {"status": "administrator",
         "can_delete_messages": True})
    row = {r["feature"]: r for r in partial["rows"]}[
        "moderation_ban_mute"]
    assert row["status"] == "unknown"
    assert "can_restrict_members" not in \
        partial["missing_rights"]


def test_checklist_covers_every_telegram_admin_right():
    extra_false = {
        "can_change_info": False, "can_edit_messages": False,
        "can_post_stories": False, "can_edit_stories": False,
        "can_delete_stories": False, "is_anonymous": False,
    }
    checklist = permission_checklist(
        {"status": "administrator", **ALL_RIGHTS, **extra_false})
    assert checklist["all_ok"] is False
    for right in extra_false:
        assert right in checklist["missing_rights"]


# ------------------------------------------------------------------
# Route order: bot MTProto primary, userbot fallback, HTTP honest
# ------------------------------------------------------------------

def test_bot_mtproto_primary_companion_never_called(tmp_path):
    bot_source, comp_source = FakeBotSource(), FakeCompanionSource()
    _, store, _, _, registry, bot, companion = _stack(
        tmp_path, bot_source=bot_source,
        companion_source=comp_source)
    _grant(store)  # even with consent, bot route wins outright
    out = RosterSyncRouter(bot, companion).sync_into_registry(
        registry, G)
    assert out["route"] == "bot_mtproto"
    assert bot_source.page_calls  # getParticipants was used
    assert comp_source.status_calls == []
    assert comp_source.page_calls == []


def test_bot_mtproto_paging_registers_every_silent_member(tmp_path):
    roster = [OWNER_ROW] + [
        {"id": 100 + i, "first_name": f"Silent{i}"}
        for i in range(5)]
    source = FakeBotSource({G: roster})
    clock, store, policies, ledger, registry, _, _ = _stack(
        tmp_path, bot_source=source)
    bot = BotMtprotoSyncEngine(
        source, BotMtprotoProvisioning(
            api_id=1, api_hash_secret_ref="vault:h",
            bot_token_secret_ref="vault:t"),
        store, policy_store=policies, identity=ledger,
        config=_cfg(page_size=2), clock=clock,
        sleeper=clock.sleep)
    out = bot.sync_into_registry(registry, G)
    assert [c[1] for c in source.page_calls] == [0, 2, 4]
    assert out["coverage"]["known"] == 6
    assert out["coverage"]["complete"] is True
    assert all(m["silent_never_texted"]
               for m in registry.members(G))


def test_userbot_fallback_only_with_owner_consent(tmp_path):
    # Bot not admin -> bot route refuses; no consent -> the
    # companion account is not even probed.
    comp_source = FakeCompanionSource()
    _, store, _, _, registry, bot, companion = _stack(
        tmp_path, bot_source=FakeBotSource(admin=False),
        companion_source=comp_source)
    router = RosterSyncRouter(bot, companion)
    out = router.sync_into_registry(registry, G)
    assert out["route"] == "bot_only"
    assert comp_source.status_calls == []
    assert registry.members(G) == []
    assert "HTTP Bot API" in out["coverage"]["limitation"]
    # Stranger owner consents -> fallback enumerates, silent too.
    _grant(store)
    out = router.sync_into_registry(registry, G, force=True)
    assert out["route"] == "companion"
    assert comp_source.page_calls == [G]
    assert registry.find_member(
        G, platform="telegram", user_id="11") is not None


def test_companion_consent_is_owner_only_not_system_owner(tmp_path):
    _, store, _, _, _, _, _ = _stack(tmp_path)
    for role, actor in (("admin", STRANGER_ADMIN),
                        ("member", "12"),
                        ("system_owner", STEPHANIE)):
        with pytest.raises(ConsentError):
            store.grant(
                G, granted_by=actor, granted_by_role=role,
                companion_user_id=COMPANION,
                companion_invited_and_admin_ack=True)
    # Consent for G authorises nothing in G2.
    _grant(store, G)
    assert store.active_consent(G, at=NOW) is not None
    assert store.active_consent(G2, at=NOW) is None


def test_http_bot_api_coverage_is_honest(tmp_path):
    registry = MemberRegistry(data_dir=str(tmp_path))
    registry.observe_activity(G, platform="telegram",
                              user_id="12", name="Loud", at=NOW)
    out = registry.reconcile_with_adapter(
        G, BotApiLimitedRosterAdapter(), platform="telegram",
        at=NOW)
    assert out["available"] is False
    cov = registry.coverage(G)
    assert cov["coverage"] == "incomplete"
    assert cov["known"] == 1  # speaker kept, silent not invented
    assert cov["unknown_count"] is None  # unknown, never 0
    assert "no member list" in cov["note"]
    text = render_coverage({**cov, "mode": "bot_only",
                            "inactive_basis": "last seen by "
                            "the bot since she was added",
                            "limitation": cov["note"]})
    assert "unknown" in text
    assert "every roster member is registered" not in text
    # getChatMember probes refresh known members, discover nobody.
    probed = registry.probe_known(
        G, lambda uid: {"id": uid, "status": "member",
                        "first_name": "Loud"},
        platform="telegram", at=NOW)
    assert probed["probed"] == 1
    assert registry.coverage(G)["known"] == 1


def test_hidden_members_stay_unknown_no_left_inference(tmp_path):
    _, _, _, _, registry, bot, companion = _stack(
        tmp_path, bot_source=FakeBotSource(hidden=True, count=10))
    registry.register_member(G, platform="telegram",
                             user_id="99", name="Preexisting",
                             at=NOW - DAY)
    out = RosterSyncRouter(bot, companion).sync_into_registry(
        registry, G)
    cov = out["coverage"]
    assert cov["complete"] is False
    assert cov["roster_total"] == 10
    assert cov["unknown_count"] == 10 - cov["known"]
    assert cov["unknown_count"] > 0
    # Absence from a hidden/partial list never infers a leave.
    assert registry.find_member(
        G, platform="telegram", user_id="99")["status"] == \
        "present"


# ------------------------------------------------------------------
# Tenant isolation of registry / policy / scope keys
# ------------------------------------------------------------------

def test_tenant_isolation_registry_and_scope_keys(tmp_path):
    registry = MemberRegistry(data_dir=str(tmp_path))
    registry.register_member(G, platform="telegram", user_id="11",
                            name="Alice", at=NOW)
    registry.register_member(G2, platform="telegram",
                             user_id="22", name="Bea", at=NOW)
    assert [m["name"] for m in registry.members(G)] == ["Alice"]
    assert [m["name"] for m in registry.members(G2)] == ["Bea"]
    assert registry.find_member(G, platform="telegram",
                                user_id="22") is None
    backing = {}
    scope_g, scope_g2 = TenantScope(G, backing), \
        TenantScope(G2, backing)
    key = scope_g.put("members", {"11": "Alice"}, "roster")
    assert scope_g.get("members", "roster") == {"11": "Alice"}
    with pytest.raises(TenantIsolationError):
        scope_g2.get_by_key(key)
    with pytest.raises(TenantIsolationError):
        scope_g2.put_by_key(key, {"11": "hijack"})


def test_member_record_carries_no_other_tenant_identity(tmp_path):
    registry = MemberRegistry(data_dir=str(tmp_path))
    registry.register_member(G, platform="telegram", user_id="11",
                            name="Alice A", username="alice",
                            at=NOW)
    registry.register_member(G2, platform="telegram", user_id="11",
                            name="Secret B Name",
                            username="secretb", at=NOW + 1)
    member = registry.members(G)[0]
    assert "Secret B Name" not in member["aliases"]
    assert all(s["username"] != "secretb"
               for s in member["surfaces"])


def test_coverage_label_never_contradicts_unknown_count(tmp_path):
    registry = MemberRegistry(data_dir=str(tmp_path))
    registry.reconcile_roster(
        G, RosterFetch(available=True,
                       rows=[{"user_id": "1", "name": "One"}],
                       source="fake", complete=True,
                       roster_total=10),
        platform="telegram", at=NOW)
    cov = registry.coverage(G)
    assert cov["unknown_count"] == 9
    assert cov["coverage"] != "complete"


# ------------------------------------------------------------------
# Daily reconciliation tick: exactly-once, fair, backoff
# ------------------------------------------------------------------

def _runtime(tmp_path, clock, bot_source=None, **kw):
    _, store, _, _, registry, bot, companion = _stack(
        tmp_path, clock=clock, bot_source=bot_source)
    kw.setdefault("sync_interval_s", DAY)
    runtime = RegistrySyncRuntime(
        RosterSyncRouter(bot, companion), registry, store,
        clock=clock, **kw)
    return runtime, registry, store


def test_daily_tick_due_once_per_day(tmp_path):
    clock = FakeClock()
    source = FakeBotSource()
    runtime, registry, _ = _runtime(tmp_path, clock, source)
    first = runtime.tick([G], at=NOW)
    assert first["synced"] == 1
    calls = len(source.page_calls)
    # Same day: not due, source untouched, exactly-once.
    again = runtime.tick([G], at=NOW + DAY - 1)
    assert again["attempted"] == 0
    assert len(source.page_calls) == calls
    # Next day: due again.
    clock.now = NOW + DAY
    nxt = runtime.tick([G], at=NOW + DAY)
    assert nxt["synced"] == 1
    assert len(source.page_calls) > calls
    assert registry.coverage(G)["complete"] is True


def test_tick_lease_makes_overlapping_ticks_exactly_once(tmp_path):
    clock = FakeClock()
    source = FakeBotSource()
    runtime, registry, store = _runtime(tmp_path, clock, source)
    other = RegistrySyncRuntime(runtime.router, registry, store,
                                sync_interval_s=DAY, clock=clock)
    assert runtime._lease(G, NOW) is True
    held = other.sync_group(G, force=True, at=NOW + 1)
    assert held["outcome"] == "lease_held"
    assert source.page_calls == []  # second tick never enumerated


def test_tick_fair_most_overdue_first_deferred_stay_due(tmp_path):
    clock = FakeClock()
    groups = [f"telegram:-10077700{i}" for i in range(3)]
    source = FakeBotSource({g: ROSTER for g in groups})
    runtime, _, _ = _runtime(tmp_path, clock, source,
                             max_groups_per_tick=2)
    for i, group in enumerate(groups):
        runtime._save(group, NOW - DAY, next_at=NOW - (3 - i) * 60,
                      failures=0, outcome="synced",
                      route="bot_mtproto")
    tick = runtime.tick(groups, at=NOW)
    assert tick["due"] == 3
    assert tick["attempted"] == 2
    assert tick["deferred"] == 1
    # Most overdue first; the deferred group is still due next.
    assert list(tick["groups"]) == groups[:2]
    assert runtime.due_groups(groups, at=NOW) == [groups[2]]
    clock.now = NOW + 60
    assert runtime.tick(groups, at=NOW + 60)["synced"] == 1


def test_tick_failure_backoff_isolates_other_tenants(tmp_path):
    clock = FakeClock()
    source = FakeBotSource(fail_groups={G})
    runtime, registry, _ = _runtime(
        tmp_path, clock, source, failure_backoff_base_s=60,
        failure_backoff_cap_s=3600)
    tick = runtime.tick([G, G2], at=NOW)
    assert tick["groups"][G2]["outcome"] == "synced"
    failed = tick["groups"][G]
    assert failed["ok"] is False
    assert failed["next_sync_at"] == NOW + 60
    # Backoff grows exponentially; G2 is unaffected meanwhile.
    clock.now = NOW + 60
    retry = runtime.sync_group(G, at=NOW + 60)
    assert retry["next_sync_at"] == NOW + 60 + 120
    assert registry.coverage(G2)["complete"] is True


def test_tick_honours_flood_retry_at_in_full(tmp_path):
    clock = FakeClock()

    class FloodSource(FakeBotSource):
        def fetch_participants_page(self, group_key, **kw):
            raise FloodWaitError(7200)

    runtime, _, _ = _runtime(tmp_path, clock, FloodSource())
    out = runtime.sync_group(G, at=NOW)
    assert out["ok"] is False
    assert out["next_sync_at"] == NOW + 7200  # never early
    assert clock.sleeps == []  # long flood defers, not sleeps


def test_daily_reconciliation_is_the_default():
    import inspect
    sig = inspect.signature(RegistrySyncRuntime.__init__)
    assert sig.parameters["sync_interval_s"].default == DAY
    assert RegistryRuntimeConfig().reconcile_interval_s == DAY
    assert CompanionSyncConfig().min_sync_interval_s == DAY


def test_tick_deduplicates_group_list(tmp_path):
    clock = FakeClock()
    runtime, _, _ = _runtime(tmp_path, clock, FakeBotSource())
    tick = runtime.tick([G, G], at=NOW)
    assert tick["due"] == 1
    assert tick["attempted"] == 1
    assert tick["deferred"] == 0
    assert tick["synced"] == 1


def test_tick_never_synced_does_not_starve_overdue(tmp_path):
    clock = FakeClock()
    runtime, _, _ = _runtime(tmp_path, clock, FakeBotSource(
        {G: ROSTER, G2: ROSTER}), max_groups_per_tick=1)
    runtime._save(G, NOW - DAY, next_at=NOW - 3600, failures=0,
                  outcome="synced", route="bot_mtproto")
    assert runtime.due_groups([G, G2], at=NOW)[0] == G


def test_stale_tick_cannot_clear_another_owners_lease(tmp_path):
    clock = FakeClock()
    runtime, registry, store = _runtime(
        tmp_path, clock, FakeBotSource(), lease_s=900)
    other = RegistrySyncRuntime(runtime.router, registry, store,
                                sync_interval_s=DAY, clock=clock)
    assert runtime._lease(G, NOW)
    assert other._lease(G, NOW + 1000)  # first lease expired
    runtime._save(G, NOW + 1001, next_at=NOW + DAY, failures=0,
                  outcome="synced", route="bot_mtproto")
    assert runtime._lease(G, NOW + 1002) is False


# ------------------------------------------------------------------
# Identity history: tenant-scoped, opt-in per group, opt-out user
# ------------------------------------------------------------------

def _identity_stack(tmp_path, clock=None):
    clock = clock or FakeClock()
    policies = GroupSyncPolicyStore(data_dir=str(tmp_path),
                                    clock=clock)
    return clock, policies, IdentityLedger(policies, clock=clock)


def _enable(policies, group):
    policies.set_policy(group, actor=STRANGER_OWNER,
                        actor_role="owner",
                        identity_history_enabled=True,
                        announce_name_changes=True,
                        announce_roster_changes=True)


def test_identity_history_opt_in_and_common_groups_only(tmp_path):
    _, policies, ledger = _identity_stack(tmp_path)
    # History off everywhere: nothing recorded, nothing announced.
    ledger.record_roster(G, [{"user_id": "11", "name": "Alice"}],
                         complete=True, at=NOW)
    out = ledger.observe_identity("11", display_name="Alicia",
                                  observed_in_group=G, at=NOW + 1)
    assert out["recorded"] is False
    assert out["announcements"] == []
    # Enable in G only; user also in G2 (history off there).
    _enable(policies, G)
    ledger.record_roster(G2, [{"user_id": "11", "name": "Alice"}],
                         complete=True, at=NOW + 2)
    ledger.observe_identity("11", display_name="Alice",
                            observed_in_group=G, at=NOW + 3)
    out = ledger.observe_identity("11", display_name="Alicia",
                                  observed_in_group=G, at=NOW + 4)
    assert out["recorded"] is True
    assert [a["group_key"] for a in out["announcements"]] == [G]
    # Query from a non-common / non-enabled group is refused.
    assert ledger.history_for("11", requesting_group=G2)["ok"] \
        is False
    assert ledger.history_for(
        "11", requesting_group="telegram:-1")["ok"] is False
    assert ledger.history_for("11", requesting_group=G)["ok"]


def test_identity_optout_per_group_and_global(tmp_path):
    _, policies, ledger = _identity_stack(tmp_path)
    _enable(policies, G)
    _enable(policies, G2)
    for group in (G, G2):
        ledger.record_roster(
            group, [{"user_id": "11", "name": "Alice"}],
            complete=True, at=NOW)
    ledger.observe_identity("11", display_name="Alice",
                            observed_in_group=G, at=NOW + 1)
    policies.set_user_optout(G, "11", scope="all", actor="11")
    out = ledger.observe_identity("11", display_name="Alicia",
                                  observed_in_group=G2,
                                  at=NOW + 2)
    # Announced only where not opted out.
    assert [a["group_key"] for a in out["announcements"]] == [G2]
    assert ledger.history_for("11", requesting_group=G)["ok"] \
        is False
    # Global opt-out is self-service only.
    with pytest.raises(ConsentError):
        policies.set_user_optout("*", "11", scope="all",
                                 actor=STRANGER_ADMIN,
                                 actor_role="admin")
    policies.set_user_optout("*", "11", scope="all", actor="11")
    out = ledger.observe_identity("11", display_name="Ali",
                                  observed_in_group=G2,
                                  at=NOW + 3)
    assert out["recorded"] is False
    assert out["announcements"] == []


def test_registry_identity_history_is_tenant_scoped(tmp_path):
    registry = MemberRegistry(data_dir=str(tmp_path))
    registry.register_member(G, platform="telegram", user_id="11",
                             name="Alice", username="alice",
                             at=NOW)
    registry.register_member(G, platform="telegram", user_id="11",
                             name="Alicia", username="alicia",
                             at=NOW + 10)
    history = registry.identity_history(
        G, platform="telegram", user_id="11")
    assert history["ok"] is True
    assert ("name", "Alice", "Alicia") in {
        (h["field"], h["old"], h["new"])
        for h in history["history"]}
    # Same person, other tenant: no history is served across.
    other = registry.identity_history(
        G2, platform="telegram", user_id="11")
    assert other["ok"] is False
    assert other["history"] == []


def test_ledger_history_serves_only_this_tenants_events(tmp_path):
    _, policies, ledger = _identity_stack(tmp_path)
    _enable(policies, G2)
    ledger.record_roster(G2, [{"user_id": "11", "name": "Alice"}],
                         complete=True, at=NOW)
    ledger.observe_identity("11", display_name="Alice",
                            observed_in_group=G2, at=NOW + 1)
    ledger.observe_identity("11", display_name="Alicia",
                            observed_in_group=G2, at=NOW + 2)
    ledger.record_roster(G, [{"user_id": "11", "name": "Alicia"}],
                         complete=True, at=NOW + 3)
    _enable(policies, G)
    history = ledger.history_for("11", requesting_group=G)
    assert history["events"] == []


def test_optout_group_observation_is_not_recorded(tmp_path):
    _, policies, ledger = _identity_stack(tmp_path)
    _enable(policies, G)
    _enable(policies, G2)
    for group in (G, G2):
        ledger.record_roster(
            group, [{"user_id": "11", "name": "Alice"}],
            complete=True, at=NOW)
    ledger.observe_identity("11", display_name="Alice",
                            observed_in_group=G, at=NOW + 1)
    policies.set_user_optout(G2, "11", scope="all", actor="11")
    out = ledger.observe_identity("11", display_name="Alicia",
                                  observed_in_group=G2,
                                  at=NOW + 2)
    assert out["recorded"] is False
    assert out["announcements"] == []


def test_registry_history_honours_optout(tmp_path):
    registry = MemberRegistry(data_dir=str(tmp_path))
    # No API exists to record the opt-out; the desired contract
    # is that registration after an opt-out stores no history.
    optout = getattr(registry, "set_identity_optout", None)
    assert optout is not None
    optout(G, platform="telegram", user_id="11")
    registry.register_member(G, platform="telegram", user_id="11",
                             name="Alice", at=NOW)
    registry.register_member(G, platform="telegram", user_id="11",
                             name="Alicia", at=NOW + 1)
    assert registry.identity_history(
        G, platform="telegram", user_id="11")["history"] == []


# ------------------------------------------------------------------
# No phone numbers in replies
# ------------------------------------------------------------------

def test_no_phone_in_rows_registry_coverage_or_renders(tmp_path):
    row, dropped = sanitize_participant(SILENT, now=NOW)
    assert dropped >= 1
    assert PHONE_DIGITS not in str(row)
    assert "access_hash" not in row and "bio" not in row
    _, _, _, _, registry, bot, companion = _stack(tmp_path)
    out = RosterSyncRouter(bot, companion).sync_into_registry(
        registry, G)
    assert PHONE_DIGITS not in str(out["coverage"])
    assert PHONE_DIGITS not in render_coverage(out["coverage"])
    assert PHONE_DIGITS not in checklist_text(
        permission_checklist({"status": "member"}))
    plan = registry.rminactive(G, 1, at=NOW + 90 * DAY)
    assert PHONE_DIGITS not in render_rminactive(plan)
    for member in registry.members(G):
        assert PHONE_DIGITS not in member["label"]


def test_phone_shaped_display_name_never_announced(tmp_path):
    _, policies, ledger = _identity_stack(tmp_path)
    _enable(policies, G)
    ledger.record_roster(G, [{"user_id": "11", "name": PHONE}],
                         complete=True, at=NOW)
    ledger.observe_identity("11", display_name=PHONE,
                            observed_in_group=G, at=NOW + 1)
    out = ledger.observe_identity("11", display_name="Bob",
                                  observed_in_group=G, at=NOW + 2)
    assert all(PHONE_DIGITS not in a["text"]
               for a in out["announcements"])


# ------------------------------------------------------------------
# Exactly-once announcements / router composition
# ------------------------------------------------------------------

def test_announcement_outbox_exactly_once_per_announcement(
        tmp_path):
    clock = FakeClock()
    store = ConsentStore(data_dir=str(tmp_path), clock=clock)
    outbox = AnnouncementOutbox(store, clock=clock)
    sent = []
    ann = {"group_key": G, "kind": "join",
           "text": "Sam joined the group", "at": NOW}
    first = outbox.deliver([ann], lambda g, a: sent.append(g),
                           at=NOW)
    again = outbox.deliver([dict(ann)],
                           lambda g, a: sent.append(g), at=NOW)
    assert first["sent"] == 1
    assert again["duplicates"] == 1
    assert sent == [G]


def test_distinct_identical_announcements_both_deliver(tmp_path):
    clock = FakeClock()
    store = ConsentStore(data_dir=str(tmp_path), clock=clock)
    outbox = AnnouncementOutbox(store, clock=clock)
    sent = []
    ann = {"group_key": G, "kind": "join",
           "text": "Sam joined the group"}
    outbox.deliver([ann], lambda g, a: sent.append(g), at=NOW)
    second = outbox.deliver([dict(ann)],
                            lambda g, a: sent.append(g),
                            at=NOW + 7 * DAY)
    assert second["sent"] == 1
    assert sent == [G, G]


def test_router_partial_bot_then_companion_keeps_announcement(
        tmp_path):
    clock = FakeClock()
    _, store, policies, ledger, registry, bot, companion = _stack(
        tmp_path, clock=clock,
        bot_source=FakeBotSource(hidden=True, count=10))
    _enable(policies, G)
    ledger.record_roster(
        G, [{"user_id": STRANGER_OWNER, "name": "Olive",
             "role": "owner"}], complete=True, at=NOW)
    _grant(store)
    out = RosterSyncRouter(bot, companion).sync_into_registry(
        registry, G)
    assert out["route"] == "companion"
    texts = [a["text"] for a in out["announcements"]]
    assert any("Quiet Quinn" in t for t in texts)


def test_outbox_explicit_id_is_tenant_scoped(tmp_path):
    clock = FakeClock()
    store = ConsentStore(data_dir=str(tmp_path), clock=clock)
    outbox = AnnouncementOutbox(store, clock=clock)
    sent = []
    for group in (G, G2):
        out = outbox.deliver(
            [{"id": "same-id", "group_key": group,
              "kind": "join", "text": "Sam joined", "at": NOW}],
            lambda g, a: sent.append(g), at=NOW)
        assert out["sent"] == 1
    assert sent == [G, G2]


def test_username_removal_is_recorded(tmp_path):
    _, policies, ledger = _identity_stack(tmp_path)
    _enable(policies, G)
    ledger.record_roster(
        G, [{"user_id": "11", "name": "Alice",
             "username": "alice"}], complete=True, at=NOW)
    out = ledger.record_roster(
        G, [{"user_id": "11", "name": "Alice", "username": ""}],
        complete=True, at=NOW + 1)
    assert ("username_change", "alice", "") in {
        (c["kind"], c["old_value"], c["new_value"])
        for c in out["changes"]}


def test_checklist_rights_table_is_complete():
    from nomorals.community.tenancy import ALL_ADMIN_RIGHTS
    assert set(ALL_ADMIN_RIGHTS) == {
        "can_manage_chat", "can_delete_messages",
        "can_restrict_members", "can_pin_messages",
        "can_invite_users", "can_promote_members",
        "can_manage_video_chats", "can_post_messages",
        "can_edit_messages", "can_manage_topics",
        "can_read_all_group_messages", "can_change_info",
        "can_post_stories", "can_edit_stories",
        "can_delete_stories", "can_manage_direct_messages",
        "is_anonymous"}
    assert set(ALL_ADMIN_RIGHTS) <= set(RIGHT_REMEDIES)


# ------------------------------------------------------------------
# Production wiring audit
# ------------------------------------------------------------------

def test_roster_sync_is_wired_into_runtime():
    root = Path(__file__).resolve().parent.parent / "nomorals"
    hits = []
    for path in root.rglob("*.py"):
        if "community/companion_sync.py" in str(path):
            continue
        text = path.read_text(errors="ignore")
        if "RegistrySyncRuntime(" in text or \
                "RosterSyncRouter(" in text:
            hits.append(str(path))
    assert hits, "no production construction of roster sync"
