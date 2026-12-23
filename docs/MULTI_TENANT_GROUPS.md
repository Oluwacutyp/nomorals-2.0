# Multi-tenant groups — public-first (wave 17)

Stephanie's ruling, 2026-12-23: groups/communities/public are
**not hers only**. She will not be in every group when people
use Devon. This doc is the law; `nomorals/community/tenancy.py`
is the law as code, `tests/test_wave17_tenancy.py` is the proof.

## Principals

Every group is a **tenant**. Its principals are the group's own
owner (platform creator) and admins. They configure, moderate,
run the economy and own the data of *that* group. No
system-owner presence is required at any point — onboarding,
settings, directory listing, moderation, economy.

**System owner ≠ group owner.** Stephanie runs Devon the system:
suspend a tenant for abuse, system configuration, and audited
break-glass. She is not the default owner/admin of any group,
not its timezone, not its pulse audience, not its economy
counterparty. If she genuinely is a group's creator/admin, the
platform status says so and she is recorded like anyone else —
the two hats never silently merge. `can()` refuses silent
tenant-config edits by the system owner; break-glass is the
audited path.

An admin of group A is a stranger in group B until B's platform
status says otherwise (`resolve_principal` + cross-tenant
refusal in `can()`).

## Tenant isolation

Config, data, economy and moderation state are keyed per tenant:
`tenant_key(group, domain, …)` mints collision-proof keys
(`tenant/<group>/<domain>/…`), and `TenantScope` refuses another
tenant's key instead of leaking or re-homing it. Stores adopt
the scope at their seam so isolation is enforced, not remembered.

Cross-group effects are **opt-in per tenant**, default off:
`share_bans_out`, `accept_fed_bans`, `accept_reputation`,
directory visibility (`unlisted` until the group's admins opt
in). A ban in one stranger's group never silently lands in
another's.

## No system-owner leakage in defaults

Tenant defaults carry no owner identity: timezone `""` (unset —
renders as stated UTC until the group's admins set theirs),
locale `""`, group pulse off, economy scoped to the group.
`sanitize_tenant_defaults` strips owner-leak keys
(`owner_timezone`, `pulse_timezone`, `owner_id`, …) from stored
rows on read, so legacy/copied configs cannot smuggle Stephanie's
clock or identity into a stranger's room. Time resolution is
user's tz → group's tz → stated UTC. Never the system owner's.

## Stranger onboarding

A group admin who adds Devon onboards end-to-end
(`GroupSurface.onboard_group` / `tenancy.onboard`):

1. Adder's platform status resolves their principal role.
   Creator/admin → recorded as tenant principal.
   Member/stranger → `waiting_for_admin`; the remedy names the
   group's admins, nobody outside the group.
2. Bot-rights checklist runs against Devon's own
   `getChatMember` standing.
3. Group timezone (optional at onboarding), feature toggles.
4. State lands `active`, or `active_limited` when bot rights
   are missing — **missing rights degrade features, they never
   block the tenant** — or `rights_check` when standing is
   unprobed. `suspended` (system-owner abuse hold) is the one
   system-side gate.

The welcome card names the group's own powers, its timezone, and
the exact missing rights with tap-path remedies. It never
mentions the system owner, whose group this is not.

## "Admin can see members — why can't the admin bot?"

Because a human admin's client and a Bot API bot are different
principals. The human's *account* (MTProto) can enumerate
participants; promoting a bot transfers none of that. A bot's
powers are exactly its `can_*` admin rights, and its knowledge
is exactly the Bot API surface (`BOT_API_TRUTHS`):

| Question | Bot API truth |
|---|---|
| Full member roster | **Impossible.** No method enumerates members. Roster = observed events, coverage labelled. |
| Who are the admins? | `getChatAdministrators` — yes, with rights. |
| How many members? | `getChatMemberCount` — a number, never who. |
| Is X in / admin / restricted? | `getChatMember` — one user at a time, status + `can_*` rights. Also how Devon probes herself. |
| Join/leave/status updates | `chat_member` updates — only to **admin** bots that requested them in `allowed_updates`. `my_chat_member` (Devon's own status) always arrives. |
| Read every message | Admin bots yes. Non-admin + privacy mode: commands/replies/mentions only (`@BotFather /setprivacy`). |

## Bot-admin rights per feature

`FEATURE_RIGHTS` maps each feature to the exact Bot API rights
it needs; `permission_checklist(bot_member)` reports
ok / missing / unknown / bot_absent per feature, and
`RIGHT_REMEDIES` gives the exact tap-path per right
(e.g. `can_restrict_members` → "Group settings →
Administrators → Devon → enable 'Ban users'"). Commands,
welcome, economy, games, member count and admin list need **no**
admin rights and keep working for a member bot. Unprobed or
unreported rights read `unknown` — never guessed as missing.

## Fixed in group_surface (wave 17 M)

- `directory_entries`: was designation-only (Stephanie naming
  the room); now claimed (bot-operated *or* designated) +
  tenant opted-in.
- `system_diagnostics`: unmet-condition remedies now name the
  group's admins (promote Devon / designate), and the result
  carries the tenant block + bot-rights checklist.
- `set_designated`: documented as a tenant decision by the
  room's own owner/admins.
- New: `tenant()`, `note_group_principal()`, `onboard_group()`,
  `bot_permission_checklist()`; `tenancy` settings block merged
  through `merge_tenancy_settings` (owner-leak stripping).

## Integrator seams (outside M's ownership)

1. **Auto-federation** (`community/federations.py`
   `ensure_auto_fed`, wired in `GroupSurface.__init__`): one
   fed covering every known group, bans spread by default.
   Multi-tenant law: default must become opt-in per tenant
   (`accept_fed_bans`/`share_bans_out`); existing tenants keep
   their current behaviour only where their admins chose it.
   Owner-feds (`ensure_owner_fed`) are already tenant-shaped.
2. **Cross-group reputation book** (`group_surface.reputation`,
   one global ledger): gate reads/writes on
   `accept_reputation`; a stranger tenant's members must not
   accrue or inherit records by default.
3. **Runtime onboarding trigger** (runtime/gateway, not M):
   on `my_chat_member` (bot added) call
   `surface.onboard_group(...)` with the adder + status, post
   the welcome card; on `chat_member` admin changes call
   `note_group_principal`. Request `chat_member` in
   `allowed_updates`.
4. **Control surface** (control.py, not M): onboarding /
   checklist / tenant commands for group admins
   (`/setup`, `/rights` rendering `checklist_text`); admin
   gating must accept tenant principals, not only operator.
5. **Pulse/timezone** (`agents/morning_pulse.py`,
   `pulses/timezone.py`): owner pulse stays Stephanie's;
   group pulse/briefing must resolve via
   `tenancy.resolve_timezone(tenant, user_timezone=…)` — never
   `owner_timezone` fallback for a tenant scope
   (`scope_timezone` currently falls back to owner tz).
6. **Owner registry ladder** (`social/chat/owner_system.py`):
   sudo/deputy exemption is system-owner machinery; in tenant
   groups it must not override the tenant's own moderation
   silently — surface it as break-glass, audited in the
   tenant's log.
7. **Economy jobs / claims** (builder G): per-tenant ledger
   keys already group-scoped; adopt `tenant_key(…, "economy")`
   and the tenant timezone for daily boundaries.
8. **Member registry** (integrator): roster coverage labels
   should cite `BOT_API_TRUTHS["full_member_roster"]` so
   "unknown members" reads as platform truth, not breakage.

## Tracking since added; what "inactive" means

A moderation bot tracks a group **from when it was added**
(join/leave visibility from when it became admin with
`chat_member` in `allowed_updates`). It **cannot enumerate
pre-existing silent members** via the Bot API — no roster method
exists — so someone who joined before Devon and never spoke is
invisible, not inactive. `tenancy.activity_verdict` /
`GroupSurface.member_activity` keep the verdicts apart:

- `active` / `inactive_observed` — last seen **by Devon**
  inside / past the window. Only `inactive_observed` may feed
  an inactivity removal.
- `never_seen_since_added` — known member (joined after Devon,
  admin list), no observed activity; the clock runs from
  max(joined, bot-added) and needs a full observed window.
- `unknown_preexisting_silent` — may exist; the bot cannot
  know. Never removable, never counted as inactive.
- `insufficient_coverage` — Devon has observed less than the
  window; nobody is inactive yet.

Every roster/activity answer carries its coverage label
("tracking since Devon was added (Nd observed); members silent
since before then are invisible, not inactive").

## Optional MTProto companion (never required)

Bot-only Devon is fully functional — every feature works, with
observed-since-added coverage labelled honestly. The one gap is
enumerating pre-existing silent members. An **optional**
companion closes it: Devon's **own** MTProto account (never
Stephanie's personal account, never a member's), **invited and
made admin by the group owner** — Stephanie is not required and
not a party. Guardrails (`COMPANION_MTPROTO`,
`companion_consent_valid`): explicit recorded consent from the
group owner/admins, revocable any time (revocation stops sync,
companion leaves); sync scope is roster ids/names + last-seen
only, into that tenant's scope, no message content, no
cross-tenant sharing; operates as a normal invited participant
(ToS: nothing beyond the group it was invited into, no bulk
messaging); participant sync paged/cached, FloodWait obeyed
never retried around, conservative per-tenant cadence.

## Roster sync routes: bot MTProto primary, companion fallback (wave 17 N)

Correction to the shallow-surface assumption: the **HTTP Bot
API** cannot list members, but a **bot-token MTProto session**
can. Authenticated as Devon herself (`api_id`/`api_hash`
provisioned once by whoever operates the bot application, plus
the bot token — group owners never supply credentials, and no
particular human is required in any group), it calls
`channels.getParticipants` where the bot is admin and receives
`updateUserName` / `updateUserStatus` peer updates. That is the
**primary public route**; the companion account above is
**fallback only**, for groups where the bot route cannot
enumerate (bot not admin, credentials unprovisioned, participant
list hidden/incomplete) and the group owner consented to it.
`nomorals/community/companion_sync.py` is the law as code;
`tests/test_wave17_companion_sync.py` is the proof.
`RosterSyncRouter` picks the route: bot MTProto first, companion
only when the bot route cannot complete, honest HTTP bot-only
coverage when neither can.

- **Enumeration**: offset-paged `getParticipants`, allow-listed
  rows into the member registry (id, name, username, role, join
  date, last-seen **status class only where privacy exposes
  it**; exact `was_online` bucketed and dropped; phone/access
  hash/bio dropped on entry, never stored or rendered).
  Pre-existing silent members are discovered, not announced as
  joining (first enumeration is a baseline).
- **Hidden-member honesty**: if the participant list is hidden
  or the platform count exceeds returned rows, coverage is
  partial and the difference is unknown — never `0`, never
  "no inactive members". Bot-only coverage is likewise
  unchanged by these lanes existing: refused/deferred syncs
  never touch the registry.
- **Identity history (SangMata model)**: a global ledger of
  name/username/status-class changes, fed by roster syncs and
  peer updates, with roster-diff join/leave/admin detection.
  Privacy gates: history is **opt-in per group** (admins enable
  it), **opt-out per user** (per group or global, self-service),
  announcements go **only into common groups** (user is a
  member + group enabled announcements + no opt-out there), and
  history queries are refused outside common opted-in groups.
  Status changes are logged, not announced, unless a group
  explicitly enables that.
- **Rate limits / ToS**: per-group sync interval and page pacing
  (persisted), page/row caps, exponential backoff, flood-wait
  honoured in full or deferred with a labelled `retry_at`
  (per account — bot and companion gates are separate). Source
  protocols are read-only (status + participant pages; no send,
  no DM, no dialog enumeration); the companion lane touches
  only owner-consented groups, consent revocable by owner/admin
  with mid-sync discard. Credentials are vault references in
  this layer, never values.
- **Wiring** (runtime): bridge the bot-token MTProto client to
  `BotParticipantSource`, route peer updates to
  `IdentityLedger.observe_peer_update`, run
  `RosterSyncRouter.sync_into_registry` on the idle lane, and
  deliver returned announcements through the bot surface (the
  sync module never sends). Admin commands: identity/announce
  opt-ins and roster-sync disable via `GroupSyncPolicyStore`,
  user opt-out self-service, companion grant/revoke via
  `ConsentStore` (owner grant, owner/admin revoke).
