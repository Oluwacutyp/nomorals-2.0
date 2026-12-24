# Roster in any group — wave-56 builder G fixes

Status: **R56-1…R56-12 root-fixed** (builder E audit →
builder G integrator). Pins live in
`tests/test_wave56_roster_any_group.py`: every former
`xfail(strict=True)` bug pin is now a passing regression
test, plus sibling pins for tenant-scoped outbox ids,
username removal, and checklist completeness. Simulated
fake legs only — no live group, MTProto session, or phone
was touched, so nothing here is live proof. Stephanie's
any-group test (public bot promoted to admin with all
rights in a group she chooses, stranger-owned included)
remains the live gate.

Coordination: a concurrent builder owns the exactly-once
notification files (`social/chat/notification_ledger.py`,
gateway/economy claim paths). This work avoided those
files entirely; announcement exactly-once here is the
roster outbox's own claim ledger, fed by minted event ids.

## The law

1. Member registry works in any group; no
   Stephanie/member/owner assumptions; tenant isolation
   between groups.
2. Bot-admin all-rights checklist naming every missing
   right with its remedy.
3. Bot-token MTProto `channels.getParticipants` primary;
   owner-consented userbot fallback; HTTP Bot API honest
   about what it cannot know.
4. Silent (never-texted) members registered by enumeration.
5. Daily reconciliation tick: exactly-once, fair across
   tenants, exponential backoff, flood-wait honoured.
6. Identity history tenant-scoped, opt-in per group,
   opt-out per user.
7. No phone numbers in any reply/render.

## What was fixed

### R56-1 — Production wiring
`RuntimeGroupMixin._roster_sync_stack()` constructs the
whole department in production: shared `MemberRegistry`,
`ConsentStore`, `GroupSyncPolicyStore`, `IdentityLedger`,
`BotMtprotoProvisioning` from settings refs (values never
rendered), `MtprotoSessionSource` (bot role), companion
session, `BotMtprotoSyncEngine`, `CompanionSyncEngine`,
`RosterSyncRouter`, and daily `RegistrySyncRuntime` with
the announcement outbox sender (own group only, via the
gateway; a failed send releases the claim).
`PartnerRuntime.start()` calls `_start_roster_sync()`
(failure-isolated, dry-run never starts it): a daemon
upkeep thread ticks claimed Telegram groups — every tenant
the registry knows, stranger groups included, plus
configured group chats — hourly checking for daily-due
groups (`NM_ROSTER_TICK_S`). `stop()` stops thread +
sessions. **Fake-by-default, live only configured:**
without `chat.telegram_api_id`/`telegram_api_hash`/
`telegram_bot_token` (or with `NM_ROSTER_MTPROTO_LIVE=0`)
provisioning reads not-ready, the session factory is never
called, no network is touched, groups with no route are
not ticked, and coverage stays honestly bot-only. When
configured, the live client is a Telethon bot-token
session (`_TelethonRosterClient`: `get_permissions` for
bot standing, `channels.getParticipants` offset paging
with roles merged; phone/access-hash/bio never read into
rows). The companion lane's source is an honest absent
fake until a companion account is configured — consent
gating means it is not probed for non-consenting groups,
and reports `companion_absent` with consent. Coverage +
all-rights checklist surface via `_roster_sync_status()`
and ride the `/rminactive` dry-run render when boot built
the stack. The registry's opt-out checker is wired to the
policy store, so one opt-out law governs both histories.

### R56-2 — All-rights checklist
`FEATURE_RIGHTS` now models every
`ChatAdministratorRights` field: added `group_info`
(`can_change_info`), `channel_editing`
(`can_edit_messages`), `stories` (`can_post_stories`,
`can_edit_stories`, `can_delete_stories`),
`direct_messages` (`can_manage_direct_messages`), and
`anonymous_admin` (`is_anonymous`, now captured by
`_bot_status`), each with its tap-path remedy in
`RIGHT_REMEDIES`. `ALL_ADMIN_RIGHTS` is derived from the
table so they cannot drift, and a completeness pin names
the full set. The confusing `can_invite_users` remedy no
longer mentions "Add new admins". Unprobed rights still
read `unknown`, never guessed missing — so `all_ok` now
means every modelled right was probed true.

### R56-3 — Daily by default, one source of truth
`DAILY_RECONCILE_INTERVAL_S = 86400` in
`member_registry.py`; `RegistryRuntimeConfig`,
`CompanionSyncConfig.min_sync_interval_s`, and
`RegistrySyncRuntime.sync_interval_s` all default from
it. Hourly happens only when an integrator configures it.
Neighbour pins that encoded the hourly default were
updated to the daily law.

### R56-4 — Identity history tenant scope + opt-out
- **4a** Event visibility is frozen at record time
  (`identity_event_groups`): groups eligible then may see
  the event later; a group enabling history afterwards
  does not inherit events observed only in other tenants.
  `history_for` serves only visible events and the
  per-group current snapshot (`identity_group_current`),
  never the global current record. Legacy rows without
  visibility keep the common-group gate scoped to their
  observed group.
- **4b** Opt-out is checked per observation **source**: a
  change observed in a group where the user opted out is
  not recorded at all and cannot leak into another
  eligible group's history or announcements.
- **4c** `MemberRegistry.set_identity_optout()` is the
  registry seam (works before registration, purges
  already-recorded history for the scope, global `"*"`
  supported); `_upsert_membership` records no history for
  opted-out members, `identity_history` refuses, and the
  production wiring injects the policy store as checker.
- Username **removal** is now a recorded change in both
  systems (ledger: empty username against a known one;
  registry: roster/probe vias clear the stale username).

### R56-5 — Member record tenant isolation
`_member_dict` serves per-group snapshot only — no
global-identity name/username fallback. Aliases derive
from this group's identity-history rows plus its current
snapshot name; surface usernames carry only this group's
username on this group's platform. A name/username seen
only in another tenant renders nowhere in this record.

### R56-6 — Coverage honesty at the registry seam
`reconcile_roster` downgrades to partial and infers no
leaves when `roster_total` exceeds enumerated rows,
whatever `complete=True` claimed, with the gap named in
the coverage note. `coverage()` also refuses to label a
legacy row `complete` while its unknown count is non-zero.

### R56-7 — Tick dedupe
Both runtimes dedupe group lists order-preserving in
`due_groups` (and status), so `tick([G, G])` syncs once
and counts once.

### R56-8 — Fairness
Never-synced groups score by tenant first-seen
(`MemberRegistry.group_first_seen`, else now) — never
`0.0` ahead of every overdue tenant. Most-overdue first,
per-tick cap, deferred groups stay due.

### R56-9 — Lease owner check + renewal
Both runtimes' save paths clear the lease only when
`lease_owner` is the saver; a stale tick finishing after
expiry preserves the next owner's lease. A background
renewer extends the lease (owner-checked) during long
enumerations and self-terminates when the lease clears
or moves.

### R56-10 — Phone-shaped names
`is_phone_shaped` / `redact_phone_shaped` /
`scrub_phone_text` in `member_registry.py`. Sanitisation
drops phone-shaped display names/usernames like the phone
field; registry entry points, labels, aliases, and history
redact them; identity announcements scrub phone-shaped
values and rendered text. Dates and ordinary amounts
survive the text scrub.

### R56-11 — Outbox distinctness + tenant scope
Ledger announcements mint a stable event id (group +
kind + user + old + new + at) and carry `at`: redelivery
of the same event dedupes, a distinct identical event
later delivers. Explicit ids are claim-scoped by group.
An announcement with no identity at all delivers as its
own occurrence instead of suppressing a distinct twin for
the retention window.

### R56-12 — Router records identity once
Both engines accept `defer_identity`; the router defers
both attempts and records identity once for the **chosen**
result only, so a partial bot attempt no longer consumes
the join announcement the chosen companion result should
carry.

## Verification

```
env -i HOME=<scratch> NM_HOME=<scratch>/nm \
  TMPDIR=<scratch>/tmp PYTHONDONTWRITEBYTECODE=1 \
  ~/workspace/nomorals-sandbox/venv/bin/python -m pytest \
  tests/test_wave56_roster_any_group.py \
  tests/test_wave17_companion_sync.py \
  tests/test_wave17_member_registry.py \
  tests/test_wave17_tenancy.py \
  tests/test_wave19_registry_runtime.py \
  -p no:cacheprovider
# 140 passed

# neighbours: test_wave22_vertical.py,
# test_wave24_ladder.py, test_layering.py
# 57 passed, 7398 subtests passed
```

A bare-mixin boot rig (no credentials) also verified
fake-by-default: stack starts `live=False`, tick reports
`no_route_groups`, a registered stranger group reads
`bot_only` with unknown count `None`, and stop is clean.
No census counts were touched. Nothing committed or
pushed.

## Still owed (live proof)

- Stephanie's any-group test with the bot promoted to
  admin with all rights: checklist green, silent members
  enumerated via bot MTProto, daily tick observed.
- Live Telethon leg (`_TelethonRosterClient`) against a
  real group — simulated legs only so far.
- A configured companion account session for the fallback
  lane (currently honest absent fake).
