"""Wave-19 A: registry observe/reconcile runtime wiring +
MTProto session lifecycle.

Pins the seam the runtime actually calls: every group event
through ``MemberRegistryRuntime.observe_event`` (exactly-once
across Bot-API/MTProto redelivery, tenant-isolated, never
raising on the hot path), periodic reconcile/sync ticks with
leases, fairness and persisted backoff, and an injected-client
MTProto session lifecycle (lazy single-flight start, async or
sync clients, flood classification, auth-dead stop, idempotent
stop/restart) feeding the bot-primary/companion-fallback
router.  Hidden members stay unknown; announcements deliver
exactly once; no real traffic, no credentials anywhere.
"""
import os
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from nomorals.community.companion_sync import (
    AnnouncementOutbox,
    BotMtprotoProvisioning,
    BotMtprotoSyncEngine,
    CompanionSyncConfig,
    ConsentStore,
    FloodWaitError,
    GroupSyncPolicyStore,
    IdentityLedger,
    MtprotoSessionConfig,
    MtprotoSessionSource,
    RegistrySyncRuntime,
    RosterSyncRouter,
    classify_mtproto_error,
)
from nomorals.community.member_registry import (
    CallableRosterAdapter,
    MemberRegistry,
    MemberRegistryRuntime,
    RegistryRuntimeConfig,
    RosterFetch,
)

NOW = 1_800_000_000.0
G = "telegram:-100123"
G2 = "telegram:-100999"
WA = "whatsapp:120363@g.us"
OWNER = "900"
BOT = "555"
ROSTER = [
    {"id": 900, "first_name": "Olive", "role": "creator"},
    {"id": 11, "first_name": "Quiet", "username": "quinn",
     "status": "UserStatusLastMonth"},
    {"id": 12, "first_name": "Loud", "username": "loud"},
]


class FakeClock:
    def __init__(self, now=NOW):
        self.now = now
        self.sleeps = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def _runtime(tmp_path, clock=None, **cfg):
    clock = clock or FakeClock()
    reg = MemberRegistry(data_dir=tmp_path, clock=clock)
    cfg.setdefault("jitter_fraction", 0)
    rt = MemberRegistryRuntime(
        reg, config=RegistryRuntimeConfig(**cfg), clock=clock)
    return reg, rt, clock


# -- observe: exactly-once, tenant isolation, hot-path safety ------

def test_observe_event_registers_and_dedupes_redelivery(tmp_path):
    reg, rt, _ = _runtime(tmp_path)
    event = {"group_key": G, "platform": "telegram",
             "sender_id": "11", "sender_name": "Quiet Quinn",
             "kind": "message", "message_id": 42}
    first = rt.observe_event(event, at=NOW)
    # Same message via the MTProto stream: labelled duplicate,
    # activity NOT double-counted.
    second = rt.observe_event(dict(event), at=NOW + 1)
    assert first["applied"] and first["dedupe"] == "exactly_once"
    assert second["duplicate"] and not second["applied"]
    member = reg.find_member(G, platform="telegram", user_id="11")
    assert member["activity_count"] == 1
    assert member["label"] == "Quiet Quinn"


def test_observe_join_service_event_exactly_once(tmp_path):
    reg, rt, _ = _runtime(tmp_path)
    event = {"type": "join", "event_id": "upd-7",
             "members": [{"id": 21, "first_name": "Ada"}]}
    assert rt.observe_event(event, group_key=G,
                            platform="telegram",
                            at=NOW)["applied"]
    dup = rt.observe_event(event, group_key=G,
                           platform="telegram", at=NOW + 5)
    assert dup["duplicate"]
    assert [m["label"] for m in reg.members(G)] == ["Ada"]


def test_observe_without_stable_id_labels_dedupe_unavailable(
        tmp_path):
    reg, rt, _ = _runtime(tmp_path)
    out = rt.observe_event(
        {"group_key": G, "sender_id": "12", "kind": "reaction"},
        platform="telegram", at=NOW)
    assert out["applied"] and out["dedupe"] == "unavailable"


def test_observe_tenant_mismatch_writes_nothing(tmp_path):
    reg, rt, _ = _runtime(tmp_path)
    # Event embedded for G2, caller claims G: refused.
    out = rt.observe_event(
        {"group_key": G2, "sender_id": "11", "message_id": 1},
        group_key=G, platform="telegram", at=NOW)
    assert not out["ok"] and out["outcome"] == "tenant_mismatch"
    assert reg.members(G) == [] and reg.members(G2) == []
    # WhatsApp event into a Telegram group: refused.
    out = rt.observe_event(
        {"group_key": G, "sender_id": "11", "message_id": 2},
        platform="whatsapp", at=NOW)
    assert out["outcome"] == "tenant_mismatch"
    assert reg.members(G) == []


def test_observe_malformed_never_raises(tmp_path):
    reg, rt, _ = _runtime(tmp_path)
    for bad in (None, {}, {"group_key": G},
                {"sender_id": "1"}, object()):
        out = rt.observe_event(bad, at=NOW)
        assert not out["applied"] and "outcome" in out
    batch = rt.observe_events(
        [{"group_key": G, "sender_id": "1", "message_id": 1},
         {"group_key": G, "sender_id": "1", "message_id": 1},
         None], platform="telegram", at=NOW)
    assert batch["applied"] == 1 and batch["duplicates"] == 1
    assert batch["errors"] == 1


def test_observe_object_shape_and_whatsapp_phone_hmac(tmp_path):
    reg, rt, _ = _runtime(tmp_path)

    class Chat:
        key = WA
        platform = "whatsapp"

    class Msg:
        chat = Chat()
        sender_id = "15550102030@s.whatsapp.net"
        sender_name = "Wanda"
        kind = "message"
        message_id = "wamid.1"

    out = rt.observe_event(Msg(), at=NOW)
    assert out["applied"]
    member = reg.members(WA)[0]
    assert member["label"] == "Wanda"
    # Phone is HMAC-only in identity; never in the rendered label.
    assert "15550102030" not in member["label"]


def test_stale_pending_claim_is_reclaimable(tmp_path):
    reg, rt, clock = _runtime(tmp_path, claim_lease_s=10)
    event = {"group_key": G, "sender_id": "11",
             "message_id": 9}
    # Simulate an applier that claimed then died.
    import hashlib
    key = hashlib.sha256(
        f"{G}\x00telegram\x00message\x009".encode()).hexdigest()
    assert rt._claim(key, G, "message", NOW) == "claimed"
    inflight = rt.observe_event(event, platform="telegram",
                                at=NOW + 1)
    assert inflight["outcome"] == "inflight"
    applied = rt.observe_event(event, platform="telegram",
                               at=NOW + 11)
    assert applied["applied"]


# -- periodic reconcile: due, lease, fairness, backoff --------------

def _adapter(rows=ROSTER, **kw):
    kw.setdefault("complete", True)
    kw.setdefault("roster_total", len(rows))
    return CallableRosterAdapter(
        lambda group: RosterFetch(
            available=True, rows=rows, source="test roster",
            **kw))


def test_reconcile_tick_enumerates_silent_then_not_due(tmp_path):
    clock = FakeClock()
    reg = MemberRegistry(data_dir=tmp_path, clock=clock)
    rt = MemberRegistryRuntime(
        reg, adapter_factory=lambda g: _adapter(),
        config=RegistryRuntimeConfig(jitter_fraction=0),
        clock=clock)
    reg.observe_activity(G, platform="telegram", user_id="12",
                         at=NOW)
    tick = rt.reconcile_tick([G], at=NOW)
    assert tick["reconciled"] == 1
    labels = {m["label"] for m in reg.members(G)}
    assert labels == {"Olive", "Quiet", "Loud"}  # silent found
    assert reg.coverage(G)["complete"]
    again = rt.reconcile_tick([G], at=NOW + 60)
    assert again["due"] == 0 and again["attempted"] == 0
    later = rt.reconcile_tick([G], at=NOW + 86400)  # daily default (R56-3)
    assert later["reconciled"] == 1


def test_reconcile_no_route_backs_off_and_keeps_coverage_honest(
        tmp_path):
    reg, rt, _ = _runtime(tmp_path,
                          failure_backoff_base_s=60)
    reg.observe_activity(G, platform="telegram", user_id="12",
                         at=NOW)
    out = rt.reconcile_group(G, at=NOW)
    assert out["outcome"] == "no_route"
    assert out["next_reconcile_at"] == NOW + 60
    cov = out["coverage"]
    assert not cov["complete"]
    assert cov["unknown_count"] is None  # unknown, never 0
    # Backoff grows; due check honours it.
    assert rt.reconcile_tick([G], at=NOW + 30)["due"] == 0
    out2 = rt.reconcile_group(G, at=NOW + 60)
    assert out2["next_reconcile_at"] == NOW + 60 + 120


def test_reconcile_lease_exactly_once_across_runtimes(tmp_path):
    clock = FakeClock()
    reg = MemberRegistry(data_dir=tmp_path, clock=clock)
    calls = []

    def factory(group):
        calls.append(group)
        return _adapter()

    rt1 = MemberRegistryRuntime(
        reg, adapter_factory=factory,
        config=RegistryRuntimeConfig(jitter_fraction=0),
        clock=clock)
    rt2 = MemberRegistryRuntime(
        reg, adapter_factory=factory,
        config=RegistryRuntimeConfig(jitter_fraction=0),
        clock=clock)
    assert rt1._lease(G, NOW)
    held = rt2.reconcile_group(G, force=True, at=NOW)
    assert held["outcome"] == "lease_held" and calls == []
    # Lease expiry frees the group (crashed tick cannot wedge it).
    out = rt2.reconcile_group(G, force=True, at=NOW + 601)
    assert out["outcome"] == "reconciled" and calls == [G]


def test_reconcile_tick_fairness_cap_and_isolation(tmp_path):
    clock = FakeClock()
    reg = MemberRegistry(data_dir=tmp_path, clock=clock)

    def factory(group):
        if group == G2:
            raise RuntimeError("adapter exploded")
        return _adapter()

    rt = MemberRegistryRuntime(
        reg, adapter_factory=factory,
        config=RegistryRuntimeConfig(
            jitter_fraction=0, max_groups_per_tick=1),
        clock=clock)
    tick = rt.reconcile_tick([G, G2, WA], at=NOW)
    assert tick["due"] == 3 and tick["attempted"] == 1
    assert tick["deferred"] == 2
    # Drain the rest: G2's failure does not block WA.
    tick2 = rt.reconcile_tick([G, G2, WA], at=NOW, max_groups=5)
    assert tick2["groups"][WA]["outcome"] == "reconciled"
    assert tick2["groups"][G2]["outcome"] == "error"
    status = rt.status(at=NOW)
    assert status["groups"][G2]["consecutive_failures"] == 1


# -- MTProto session lifecycle ---------------------------------------

class FakeAsyncClient:
    """Async MTProto client double: start/disconnect/status/page
    plus a peer-update registrar.  No network, no credentials."""

    def __init__(self, roster=ROSTER, *, admin=True,
                 hidden=False, count=None):
        self.roster = roster
        self.admin = admin
        self.hidden = hidden
        self.count = len(roster) if count is None else count
        self.starts = 0
        self.disconnects = 0
        self.connected = False
        self.page_calls = []
        self.update_handler = None

    async def start(self):
        self.starts += 1
        self.connected = True

    async def disconnect(self):
        self.disconnects += 1
        self.connected = False

    def is_connected(self):
        return self.connected

    def set_update_handler(self, fn):
        self.update_handler = fn

    async def bot_status(self, group):
        return {"present": True, "user_id": BOT,
                "is_admin": self.admin, "is_bot": True,
                "participants_hidden": self.hidden}

    async def fetch_participants_page(self, group, *, offset=0,
                                      limit=200, filter="recent"):
        self.page_calls.append((group, offset, limit))
        rows = self.roster[offset:offset + limit]
        nxt = offset + len(rows)
        return {"rows": rows, "count": self.count,
                "hidden_members": self.hidden,
                "next_offset": nxt if nxt < len(self.roster)
                else None}


def _provisioning():
    return BotMtprotoProvisioning(
        api_id=12345, api_hash_secret_ref="vault:api-hash",
        bot_token_secret_ref="vault:bot-token",
        expected_bot_user_id=BOT)


def _session(client, clock=None, **kw):
    clock = clock or FakeClock()
    made = []

    def factory(provisioning):
        made.append(provisioning)
        return client

    session = MtprotoSessionSource(
        factory, provisioning=_provisioning(), role="bot",
        config=MtprotoSessionConfig(start_cooldown_s=30),
        clock=clock, **kw)
    return session, made, clock


def test_session_lazy_single_flight_and_stop_restart():
    client = FakeAsyncClient()
    session, made, _ = _session(client)
    assert made == [] and session.health()["state"] == "cold"
    results = []
    threads = [threading.Thread(
        target=lambda: results.append(session.start()))
        for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert client.starts == 1 and len(made) == 1
    assert all(r["ok"] for r in results)
    assert session.bot_status(G)["is_admin"]
    page = session.fetch_participants_page(G, offset=0, limit=2)
    assert len(page["rows"]) == 2 and page["next_offset"] == 2
    assert session.stop()["ok"]
    assert session.stop()["ok"]  # idempotent
    assert client.disconnects == 1
    # Restart on next use: a fresh client from the factory.
    assert session.bot_status(G)["present"]
    assert client.starts == 2 and len(made) == 2
    session.stop()


def test_session_unprovisioned_never_builds_client():
    client = FakeAsyncClient()
    session = MtprotoSessionSource(
        lambda prov: client,
        provisioning=BotMtprotoProvisioning(),
        clock=FakeClock())
    out = session.start()
    assert out["outcome"] == "not_provisioned"
    assert client.starts == 0
    try:
        session.bot_status(G)
        raise AssertionError("expected CompanionSourceError")
    except Exception as exc:
        assert "missing" in str(exc)


def test_session_start_failure_cooldown_then_recovery():
    clock = FakeClock()
    attempts = {"n": 0}
    client = FakeAsyncClient()

    def factory(provisioning):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise ConnectionError("network down")
        return client

    session = MtprotoSessionSource(
        factory, provisioning=_provisioning(),
        config=MtprotoSessionConfig(start_cooldown_s=30),
        clock=clock)
    out = session.start()
    assert out["outcome"] == "start_failed"
    assert out["retry_at"] == NOW + 30
    # Inside cooldown: no new factory call, flood-shaped refusal.
    try:
        session.bot_status(G)
        raise AssertionError("expected FloodWaitError")
    except FloodWaitError as exc:
        assert exc.seconds == 30
    assert attempts["n"] == 1
    clock.now += 31
    assert session.bot_status(G)["present"]
    session.stop()


def test_session_auth_dead_stops_retrying_until_reset():
    clock = FakeClock()
    client = FakeAsyncClient()

    class AuthKeyUnregistered(Exception):
        pass

    def factory(provisioning):
        raise AuthKeyUnregistered("session revoked")

    session = MtprotoSessionSource(
        factory, provisioning=_provisioning(), clock=clock)
    assert session.start()["outcome"] == "auth_dead"
    clock.now += 10_000
    assert session.start()["outcome"] == "auth_dead"
    session.stop()  # stop does not launder auth-dead
    assert session.health()["state"] == "auth_dead"
    session.reset()
    assert session.health()["state"] == "cold"


def test_classify_flood_wait_shapes():
    class FloodWait(Exception):
        seconds = 77

    assert classify_mtproto_error(
        FloodWait("slow down")).seconds == 77
    assert classify_mtproto_error(
        RuntimeError("FLOOD_WAIT_123")).seconds == 123
    assert classify_mtproto_error(
        RuntimeError("retry after 45 seconds")).seconds == 45
    plain = classify_mtproto_error(RuntimeError("boom"))
    assert not isinstance(plain, FloodWaitError)
    assert not plain.auth_dead


def test_session_peer_update_dispatch_isolated_handlers(tmp_path):
    clock = FakeClock()
    store = ConsentStore(data_dir=tmp_path, clock=clock)
    policies = GroupSyncPolicyStore(path=store.path, clock=clock)
    ledger = IdentityLedger(policies, clock=clock)
    policies.set_policy(G, actor=OWNER, actor_role="owner",
                        identity_history_enabled=True,
                        announce_name_changes=True)
    ledger.record_roster(
        G, [{"user_id": "11", "name": "Quiet",
             "username": "quinn", "role": "member"}],
        complete=True, at=NOW)
    client = FakeAsyncClient()
    session, _, _ = _session(client, clock, identity=ledger)
    seen = []
    session.on_peer_update(
        lambda u: (_ for _ in ()).throw(RuntimeError("bad")))
    session.on_peer_update(seen.append)
    assert session.start()["ok"]
    assert client.update_handler is not None
    out = client.update_handler(
        {"type": "updateUserName", "user_id": 11,
         "first_name": "Quinn", "username": "quinn2"}, at=NOW + 1)
    assert out["recorded"] and out["announcements"]
    assert out["announcements"][0]["group_key"] == G
    assert len(seen) == 1  # bad handler did not block the rest
    session.stop()


# -- periodic sync driver over the router -----------------------------

def _sync_runtime(tmp_path, client, clock=None, sender=None,
                  **cfg):
    clock = clock or FakeClock()
    reg = MemberRegistry(data_dir=tmp_path / "reg", clock=clock)
    store = ConsentStore(data_dir=tmp_path / "sync", clock=clock)
    policies = GroupSyncPolicyStore(path=store.path, clock=clock)
    ledger = IdentityLedger(policies, clock=clock)
    session, _, _ = _session(client, clock, identity=ledger)
    engine = BotMtprotoSyncEngine(
        session, _provisioning(), store, policy_store=policies,
        identity=ledger,
        config=CompanionSyncConfig(min_page_interval_s=0,
                                   min_sync_interval_s=3600),
        clock=clock, sleeper=clock.sleep)
    router = RosterSyncRouter(engine, None)
    runtime = RegistrySyncRuntime(
        router, reg, store, sessions=[session],
        announcement_sender=sender, clock=clock, **cfg)
    return runtime, reg, session, clock


def test_sync_tick_enumerates_silent_and_schedules(tmp_path):
    client = FakeAsyncClient()
    runtime, reg, session, clock = _sync_runtime(tmp_path, client)
    tick = runtime.tick([G], at=NOW)
    assert tick["synced"] == 1
    group = tick["groups"][G]
    assert group["route"] == "bot_mtproto"
    assert group["next_sync_at"] == NOW + 86400  # daily default (R56-3)
    assert {m["label"] for m in reg.members(G)} == {
        "Olive", "Quiet", "Loud"}
    assert group["coverage"]["complete"]
    # Not due again inside the interval; session started once.
    assert runtime.tick([G], at=NOW + 60)["due"] == 0
    assert client.starts == 1
    runtime.stop()
    assert not client.connected


def test_sync_hidden_members_stay_unknown(tmp_path):
    # Platform count 10, only 3 rows shown, list hidden: the
    # difference is unknown — never complete, never 0.
    client = FakeAsyncClient(hidden=True, count=10)
    runtime, reg, _, _ = _sync_runtime(tmp_path, client)
    tick = runtime.tick([G], at=NOW)
    cov = tick["groups"][G]["coverage"]
    assert not cov["complete"]
    assert cov["roster_total"] == 10
    assert cov["unknown_count"] == 7
    assert "hidden" in cov["limitation"]


def test_sync_bot_not_admin_backs_off_with_remedy(tmp_path):
    client = FakeAsyncClient(admin=False)
    runtime, reg, _, _ = _sync_runtime(tmp_path, client)
    out = runtime.sync_group(G, at=NOW)
    assert not out["ok"] and out["outcome"] == "bot_not_admin"
    assert out["next_sync_at"] > NOW
    assert reg.members(G) == []  # nothing enumerated, no downgrade
    assert runtime.tick([G], at=NOW + 1)["due"] == 0


def test_sync_flood_wait_retry_at_honoured(tmp_path):
    clock = FakeClock()

    class FloodingClient(FakeAsyncClient):
        async def fetch_participants_page(self, group, **kw):
            raise RuntimeError("FLOOD_WAIT_7200")

    runtime, reg, _, _ = _sync_runtime(
        tmp_path, FloodingClient(), clock)
    out = runtime.sync_group(G, force=True, at=NOW)
    assert out["outcome"] == "flood_wait"
    assert out["next_sync_at"] == NOW + 7200
    assert runtime.tick([G], at=NOW + 3600)["due"] == 0


def test_sync_lease_and_tenant_isolation(tmp_path):
    client = FakeAsyncClient()
    runtime, reg, _, _ = _sync_runtime(tmp_path, client)
    assert runtime._lease(G, NOW)
    held = runtime.sync_group(G, force=True, at=NOW)
    assert held["outcome"] == "lease_held"
    assert client.page_calls == []
    # Only groups handed to the tick are touched.
    tick = runtime.tick([G2], at=NOW + 1000)
    assert tick["attempted"] == 1
    assert {c[0] for c in client.page_calls} == {G2}
    assert reg.members(G) == []


def test_announcements_exactly_once_across_redelivery(tmp_path):
    clock = FakeClock()
    store = ConsentStore(data_dir=tmp_path, clock=clock)
    outbox = AnnouncementOutbox(store, clock=clock)
    sent = []
    ann = [{"group_key": G, "kind": "name_change",
            "text": "Name change: Quiet → Quinn", "at": NOW}]
    first = outbox.deliver(ann, lambda g, a: sent.append(g),
                           at=NOW)
    second = outbox.deliver(ann, lambda g, a: sent.append(g),
                            at=NOW + 1)
    assert first["sent"] == 1 and second["duplicates"] == 1
    assert sent == [G]
    # Sender failure releases the claim for a real retry.
    ann2 = [{"group_key": G2, "kind": "join",
             "text": "Ada joined the group", "at": NOW}]

    def boom(group, announcement):
        raise RuntimeError("send failed")

    assert outbox.deliver(ann2, boom, at=NOW)["failed"] == 1
    retry = outbox.deliver(ann2, lambda g, a: sent.append(g),
                           at=NOW + 1)
    assert retry["sent"] == 1 and sent == [G, G2]


def test_router_without_routes_is_bot_only_not_crash(tmp_path):
    clock = FakeClock()
    reg = MemberRegistry(data_dir=tmp_path, clock=clock)
    router = RosterSyncRouter(None, None)
    cov = router.coverage_report(G, registry=reg)
    assert cov["mode"] == "bot_only"
    assert cov["unknown_count"] is None
    assert "no member list" in cov["limitation"]
