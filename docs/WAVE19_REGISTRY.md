# Wave 19 — Registry observe/reconcile runtime wiring + MTProto session

## The gap this closes

Wave 17 built the departments: `MemberRegistry` (join/activity
registration, roster reconcile, coverage honesty, `/rminactive`)
and the MTProto roster engines in `companion_sync` (bot-token
primary, owner-consented companion fallback, SangMata identity
ledger). But the only live call site was on-demand `/rminactive`
in `runtime_group.py` — nothing called `observe_*` on the message
path, nothing ran periodic reconcile, and nothing bridged a real
async MTProto client to the engines' sync source protocols.
Silent-member truth therefore depended on an admin running a
command. Wave 19 adds the production entrypoints the integrator
calls; it edits no runtime file.

## What was added

### `nomorals/community/member_registry.py`

- `MemberRegistryRuntime(registry, adapter_factory=..., config=...)`
  - `observe_event(event, group_key=, platform=, event_id=)` — the
    message-path call. Accepts mapping/object event shapes
    (chat key/platform, sender id/name/username, kind
    message/reaction/button, join/leave/service shapes).
    **Exactly-once**: events with a stable id
    (`event_id`/`update_id`/`message_id`) are claimed durably
    (`runtime_event_claims`) before applying, so Bot-API + MTProto
    + WhatsApp multi-route redelivery is a labelled duplicate,
    never a double activity count. A claim stranded by a dead
    applier goes stale (`claim_lease_s`) and is reclaimable.
    Without a stable id the result says `dedupe: "unavailable"`
    instead of pretending. **Tenant isolation**: an event whose
    embedded group/platform disagrees with the caller's is refused
    and writes nothing. **Never raises** — malformed events return
    labelled outcomes. Optional opt-in activity coalescing
    (`activity_coalesce_s`, default 0 = exact).
  - `observe_events(events, ...)` — batch/backlog drain with
    per-event isolation and counts.
  - `reconcile_group(group, adapter=, force=)` /
    `reconcile_tick(groups, max_groups=)` — the upkeep-lane call.
    Most-overdue-first fairness, per-tick cap (interactive lane
    never waits behind a sweep), durable per-group lease
    (overlapping ticks/processes reconcile exactly once),
    persisted next-due + exponential failure backoff + deterministic
    jitter across restarts. A surface with no enumeration route is
    a labelled `no_route` with backoff; coverage stays honestly
    incomplete (`unknown_count: None`, never 0).
  - `due_groups(...)`, `status()`, `prune_claims()`.

### `nomorals/community/companion_sync.py`

- `MtprotoSessionSource(client_factory, provisioning=, role="bot"|"companion", identity=)`
  — one MTProto session's lifecycle + both engines' source
  protocols. Credentials are referenced, never held: the factory
  receives the `BotMtprotoProvisioning` (vault references) and
  resolves secrets itself. Construction touches no network; the
  client starts lazily, single-flight, on a dedicated loop thread
  (async or sync client methods both work). `start()` / `stop()`
  (idempotent; restart on next use) / `reset()` / `health()`
  (state, failures, retry time — never a credential).
  Reconnect cooldown + exponential backoff; **auth-dead** sessions
  stop retrying until an operator `reset()` after
  re-provisioning. Raw client errors are classified by
  `classify_mtproto_error`: flood-waits (`seconds` attr,
  `FLOOD_WAIT_123`, "retry after N") become `FloodWaitError` the
  engines honour in full. Peer updates: the client's
  `set_update_handler`/`add_event_handler` is wired to
  `dispatch_peer_update`, which feeds the `IdentityLedger` and
  isolated registered handlers.
- `AnnouncementOutbox(store)` — durable exactly-once announcement
  delivery: claim-before-send, duplicate skip, sender-failure
  release for retry, stale-`sending` reclaim. An announcement is
  only ever sent to its own `group_key`.
- `RegistrySyncRuntime(router, registry, store, sessions=, announcement_sender=)`
  — the periodic driver: `tick(claimed_groups)` with due fairness,
  per-tick cap, durable per-group lease, persisted next-due +
  backoff honouring flood/rate-limit `retry_at` in full,
  per-tenant isolation (only groups handed in are touched — no
  dialog enumeration), exactly-once announcement delivery, and
  per-group coverage surfaced unchanged (hidden members stay
  unknown). `sync_group(group, force=True)` is admin sync-now
  (skips due only — never lease/consent/policy/flood law).
  `observe_peer_update(update)`, `start()`/`stop()`/`health()`/
  `status(groups)`.
- Fix: `RosterSyncRouter.coverage_report` with neither route now
  returns labelled bot-only coverage instead of asserting.

## Integrator call snippet

```python
from nomorals.community.member_registry import (
    MemberRegistry, MemberRegistryRuntime, PlatformRosterAdapter)
from nomorals.community.companion_sync import (
    BotMtprotoProvisioning, BotMtprotoSyncEngine, ConsentStore,
    GroupSyncPolicyStore, IdentityLedger, MtprotoSessionSource,
    RegistrySyncRuntime, RosterSyncRouter)

registry = MemberRegistry()                     # $NM_HOME/data
observe = MemberRegistryRuntime(
    registry,
    adapter_factory=lambda g: PlatformRosterAdapter(
        adapter_for(g), chat_for(g), platform=platform_of(g)))

# Every group message / reaction / button / service update:
observe.observe_event(event, group_key=key, platform=platform)

# Bot-token MTProto roster route (primary, public):
provisioning = BotMtprotoProvisioning(
    api_id=..., api_hash_secret_ref="vault:...",
    bot_token_secret_ref="vault:...", expected_bot_user_id=...)
store = ConsentStore()
policies = GroupSyncPolicyStore(path=store.path)
ledger = IdentityLedger(policies)
session = MtprotoSessionSource(
    lambda prov: make_telethon_bot_client(prov),  # resolves vault
    provisioning=provisioning, role="bot", identity=ledger)
bot_engine = BotMtprotoSyncEngine(
    session, provisioning, store,
    policy_store=policies, identity=ledger)
sync = RegistrySyncRuntime(
    RosterSyncRouter(bot_engine, companion_engine_or_None),
    registry, store, sessions=[session],
    announcement_sender=lambda group, ann: send(group, ann["text"]))

# Idle/upkeep lane (never the interactive lane):
observe.reconcile_tick(claimed_groups)   # platform-adapter routes
sync.tick(claimed_groups)                # MTProto routes
# Admin sync-now: sync.sync_group(key, force=True)
# Shutdown: sync.stop()
```

Client duck-type for the factory: `start()`/`connect()`,
`disconnect()`/`close()`, `is_connected()`, `bot_status(group)`
(or `get_permissions`), `fetch_participants_page(group, offset=,
limit=, filter=)` (or raw `get_participants(group, offset=,
limit=)`), optional `set_update_handler(fn)`. Sync or async.

## Honesty / safety properties (pinned by tests)

- Hidden members: platform count > rows shown ⇒ coverage
  incomplete, `unknown_count` real (count − known) or `None`
  labelled unknown — never complete, never 0.
- Bot-only deployments keep working; a refused/deferred sync
  never touches the registry or downgrades coverage.
- Companion fallback still requires recorded owner consent;
  roster sync can be disabled per group by its own admins;
  identity history is per-group opt-in, per-user opt-out,
  announcements only into common groups.
- Rate limits honoured, not routed around: per-group intervals,
  page pacing, flood-wait `retry_at` in full, backoff persisted.
- Multi-tenant: group owners/admins are the principals; no
  system-owner parameter anywhere; ticks touch only claimed
  groups handed in.

## Tests

`tests/test_wave19_registry_runtime.py` (24 tests, isolated
`env -i`, separate `NM_HOME`, sandbox venv): exactly-once
observe + stale-claim reclaim, tenant mismatch writes nothing,
malformed-event safety, reconcile due/lease/fairness/backoff,
session lazy single-flight/stop-restart/cooldown/auth-dead,
flood classification, peer-update dispatch, sync tick
enumeration + hidden-member honesty + flood `retry_at` +
lease/tenant isolation, announcement exactly-once, router
bot-only coverage. Wave-17 registry + companion suites still
green alongside.

## Gates still owed (not claimed)

- Live wiring in the partner runtime (message-path
  `observe_event`, upkeep-lane ticks) — integrator-owned files,
  deliberately not edited here.
- Live MTProto proof against a real bot session/group
  (getParticipants paging, hidden-list shape, peer updates) —
  no real traffic or credentials were used.
- Full-suite green is a wave-level gate, not claimed here.
