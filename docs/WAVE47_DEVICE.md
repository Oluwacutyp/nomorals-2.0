# Wave 47 — Multi-tenant device takeover

Base `7f25a8d7` (wave 46). Builder D, disjoint files only:
`nomorals/device_takeover/tenants.py`,
`tests/test_wave47_device.py` (38 tests, plain asserts — run
under pytest or a direct runner; all passing over fake legs),
this doc. **No shared registry/census/README touched
(integrator's), nothing pushed, no real device/browser/game
touched; live proof owed below.**

Reads as built on: `WAVE46_BOOT.md` (boot wiring; named gap:
"per-group-admin device tenants not yet bound"),
`WAVE45_DEVICE.md` (one permission, sentences, headed profile,
fused game loop, owner sovereignty). Wave 46 bound the owner
tenant; this wave makes every tenant a device sovereign —
public-first, because Stephanie will not be in every group when
people use Devon.

## The department: `DeviceTenantRegistry`

```
create_tenant("tg:-1001", owner_id="alice", actor="alice",
              admins=["bob"], env_profile="vps")
enroll_fake_device("tg:-1001", actor="alice", kind=SERVER,
                   device_id="srv-1")
say("tg:-1001", "take control", actor="alice")        # owner grants
say("tg:-1001", "play collector in the browser until score 30",
    actor="bob")                                       # admin drives
say("tg:-1001", "stop", actor="bob")                   # admin stops
say("tg:-1001", "take control", actor="alice")         # only owner resumes
```

- **Per-tenant host/device registry.** Each tenant owns its
  enrolled devices, per-device `OwnerGate`, browser profiles,
  game skill, preferences, queue, claim cache and hash-chained
  audit. The same `device_id` in two tenants is two devices;
  a grant/stop/revoke/remove in one tenant touches nothing in
  another (all proven).
- **Permission per tenant, per device.** "Take control" is the
  tenant owner's act for that tenant's device — zero-config
  stack, default profile and discovery ride wave 45 unchanged.
  Admins (group admins) may ask Devon to drive (play/browse/
  compare/resume/status) and may stop her mid-episode
  (checkpoint kept), but can never grant, enroll, revoke,
  remove, delegate or resume. Members/strangers/Devon get a
  named refusal with no device/profile/game detail leaked.
  Devon never self-grants, self-enrolls, creates a tenant for
  someone else, or sits as tenant owner/admin.
- **System owner != tenant owner.** Stephanie may suspend a
  tenant's device lane (audited break-glass) but cannot take
  control of, drive, observe or stop a stranger tenant's
  device; suspension grants no access, owner stop/status keep
  working, and unsuspending never auto-carries permission.
  In a group where she *is* an admin, her rights are that
  group's admin rights — nothing ambient.
- **Device picking in sentences.** One device: unnamed works.
  Several: ambiguity asks with this tenant's candidates only.
  "take control of my laptop", "play platformer on my phone",
  "browse example.com on my laptop then click sign in",
  "stop the laptop", "take control of all my devices" all
  route; explicit `device_id` always wins. Offline devices
  refuse by name (stop still works); heartbeat re-onlines.
- **Shared hosts arbitrate.** Same physical host
  (`host_fingerprint`) under a different sovereign is refused
  at enrollment without leaking who holds it, unless an
  existing host owner invited the tenant (`share_host`;
  `revoke_share` stops+removes the co-tenant's device there).
  Same sovereign across tenants is allowed. Either way one
  controller lease per host: second take-control gets
  `host_busy` (holder named only to the same sovereign) until
  stop/revoke/lease expiry; browser profiles stay
  tenant+owner separated on the shared screen.
- **Profile-aware.** Env profile per tenant, per-device
  override; sizing widths move, the 28-capability set never
  does, owner-reserve lane always present. Group tenant ids
  (`tg:-1001`) fold to a collision-proof `profile_tenant_id`
  (slug+hash; `tg:1` ≠ `tg-1`) before reaching browser-profile
  keys, and colon-shaped owner ids (`tg:777`) get profile-safe
  mapping without changing who the sovereign is. Skill is
  shared across a tenant's devices, invisible across tenants.
- **Fair queues + cross-surface claims.** Per-tenant queue,
  owner lane first FIFO; `run_fair` drains tenants round-robin
  so a busy group cannot starve another; stop drains only that
  device's queued work. A `claim_key` executes a sentence once
  per tenant+device+actor (bot/userbot/WhatsApp duplicates
  return the first result flagged; key reuse for a different
  sentence is a named conflict) — closing wave 46's
  double-delivery gap at the tenant seam.
- **Restore never carries permission.** `snapshot()` /
  `from_snapshot()` keep tenants, admins, devices, shares,
  skill, preferences, suspension and audit; grants, leases and
  claims do not survive — owner says take control again.
  Tampered audit refuses the whole restore.
- **Buttons parity**: same five buttons Telegram/WhatsApp,
  callback data scoped by tenant+device hash (group ids do not
  ride in payloads), owner/admin only.
- **Fake legs only, honestly labelled**: `leg_mode: fake` in
  every status/doctor/say result; enrolling a non-fake driver
  or page leg is refused by name until real legs are bound.
  Source-scanned: no subprocess/socket/ctypes/os/webbrowser/
  playwright/selenium imports.

Standalone: `python -m nomorals.device_takeover.tenants`
(personal laptop + group server, admin drive/stop, cross-tenant
refusal, shared-host lease busy→freed, restore without
permission; `ok: true`, `live_proof_owed: true`).

Verified isolated: 38/38 new tests via direct runner (no
pytest in this env); wave-44/45 siblings re-run green
(device_takeover 23 + browser_host 38 + host_commands 28 +
wave45 device 37 = 126) via a stub-pytest direct runner.

## Owed (named, not claimed)

- **Live proof with Stephanie** per surface: a real group she
  is not in — group owner take control on their real host,
  admin drive/stop/resume-refusal, shared-host lease on a real
  shared screen, stranger refusal in the live group.
- **Real legs** behind enrollment (on-device agent/ADB/CDP/
  page perception): enrollment currently refuses non-fake legs
  by name; integrator binds real legs per tenant/device with
  agent attestation for `host_fingerprint` (today it is an
  owner-claimed string over fake legs).
- **Integrator**: bind chat/tool surfaces per group tenant
  (route group events → tenant id + principal role, claim keys
  from the durable command-claims ledger), boot wiring beyond
  the owner tenant, `device_takeover/__init__.py`, department
  registry/capability matrix, census/README.
- **Tenant owner transfer** (group creator changes): today the
  new owner onboards a fresh tenant and re-enrolls; in-place
  transfer with device re-binding is not built.
