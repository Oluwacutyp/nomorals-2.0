# Profile-aware runtime — census (base origin/main e39a7b9)

Branch: `feat/profile-runtime`. Worktree: `~/workspace/nomorals-2.0-profile-runtime`.
Census method: three parallel read-only sweeps (user profiles / browser profiles /
grants+runtime adaptation), each with probes, traced call paths, file+symbol handles.
No code changed during census.

## Headline finding

**There is no switchable per-person "user profile" in the runtime at all.**
"Profile" names five unrelated things; none is an active profile the runtime is
aware of:

| Meaning of "profile" | Handle | Verdict |
|---|---|---|
| Runtime environment envelope (machine kind) | `nomorals/core/profile.py:EnvironmentProfile`, `NM_PROFILE`, default `workstation` | Works — hardware, not a person |
| Per-chat mined profile (topics/vibe) | `nomorals/partner/chat_profile.py:get_profile`, table `chat_profiles` keyed by `chat_key` | Works — prompt lines only |
| Per-person family profile | `nomorals/family/store.py:PerPersonStore.put_profile/get_profile`, `<root>/<person_id>/profile.json` | Partial — write-only, zero `get_profile` callers (dead read-side) |
| People-spine person record | `nomorals/people/store.py:PersonStore`, table `persons` | Works — owner's address book *about* people, not a profile *for* a person |
| Browser / vault / game profiles | `nomorals/browser/devon_browser.py:DevonProfile`, `nomorals/browser/engines.py:create_profile`, `nomorals/accounts/vault.py:create_profile`, `nomorals/games/players.py:Profile` | Works — anti-detect / vault / arena profiles, not user profiles |

**Profile switching: genuinely absent.** No `active_profile` / `current_profile` /
`switch_profile` / `/profile` user-profile command exists anywhere in `nomorals/`.
Only browser-profile switching and `NM_PROFILE` env selection exist.

Isolation today is per-chat (`chat_key`-keyed history, queues, chat profiles) +
per-call capability grants. Everything else (one `AgentContext`, one DB, one
memory manager, one `Settings` with all secrets, one router/provider) is
process-global and shared by design.

## Slice 1 — User profiles (works / partial / dead / absent)

- Family `profile.json`: write-only duplicate of `members.json`. `put_profile`
  has exactly one caller (`family/members.py:132`, inside `add_person`); zero
  callers of `get_profile`. No schema, no validation, no requester/role
  argument (unlike `get_item`/`list_items`, which enforce shared-vs-private).
- People spine: works. Slug collision: `/people add` slugifies the display
  name; two distinct same-name people merge into one record. Spine mixes two
  id schemes (slug vs `platform:sender_id`).
- Identity docs / life archive: work, owner-only by a caller-supplied
  `owner=True` boolean — the gate is not an identity check inside the organ;
  `owner_id` defaults to the literal string `"owner"`, never bound to
  `OwnerRegistry`.
- Preferences: work, single-owner only. No `person_id` anywhere in
  `nomorals/preferences/store.py`; all taste is the owner's, globally.
  Real consumers: `music/ambiguous.py:_ranked`, `search/federated.py:607`.
- Per-profile settings: genuinely absent. No settings object keyed by
  profile/person. Only per-person fields: family `role` + `locale` (kid-safe
  filtering, allowlist). No per-person timezone, language, model, verbosity,
  taste, or notification setting is read by any consumer.
- Owner vs member: works at the chat gate (`social/chat/gateway.py:732`
  stamps `meta["is_owner"]`; `partner/runtime.py:6851 _is_operator`;
  `social/chat/control.py:353 caller_may_run`). `people, family, household,
  iddocs, prefs, life` are all absent from `PUBLIC_COMMANDS`. Member context
  does not exist on chat surfaces: `/family`, `/household` speak as the
  roster's first active owner; member actions are performed *by the owner on
  their behalf*. `/household as <person>` is an owner-only preview, not
  impersonation. Family organ isolation works (probed: child's private item
  invisible to another child). One deliberate claimed-role hole: `_control_family`
  audit read trusts the claimed role by design (contained by the operator gate).
- Total recall: works, chat-keyed not profile-keyed. Cross-chat is the
  default (`unified`) and provenance is silent by default — a fact learned in
  a private DM can surface in a group reply with no visible provenance.
  `search_conversations` unshared guard only applies when no explicit
  `chat_key` is passed (safety lives in the caller).
- Family has no brain tool: Devon cannot act on family state through the
  global tool registry; only the closed `FamilyRegistry` (10 `family_*` tools),
  reached from chat/CLI only. (Isolation by design — do not break it.)
- Wiring: chat + CLI + brain tool exist for people/prefs/iddocs/life/
  household; family is chat/CLI only.

## Slice 2 — Browser profiles (Devon's own browser vs the user's)

Separation is enforced in code on the happy path: separate `BrowserService`
instances, profile records, estate DB (`data/devon-browser/cookies.sqlite3`),
session names (`devon-*` vs `user-*`), `UserSessionStore` rows with
`browser="devon"`, chat labels.

Leaks / boundary failures (traced):

- **L1 — fail-open estate fallback (worst).** `DevonBrowser._isolated_estate`
  returns `None` on any exception; `BrowserService.cookie_estate`
  (`service.py:3612`) and `RenderedTab._estate()` (`service.py:955`) then
  lazily open `home_estate()` with no db argument → the shared home DB. A
  Devon tab then seeds from the user's cookie estate.
- **L2 — intra-Devon cookie sharing.** `_seed_estate_cookies` seeds *all*
  live cookies from Devon's estate DB into *every* Devon tab
  (`cookies_for()` has no per-profile scoping). Profile A's login is live in
  profile B's tab. Only `localStorage` origins are per-profile.
- **L3 — vendor-claim gate never enforced at drive time.**
  `is_devon_vendor_profile` / `find_vendor` have zero production callers.
  `_start_run_on_engine` (`runtime_reach.py:4000`) and
  `_control_browser_start_external` (`:1821`) call
  `engines.start_profile(engine, profile_id)` with no claim check — Devon can
  drive any unclaimed user vendor profile via `/browser run … browser octo
  profile <id>`. The docstring claim "an unclaimed vendor profile is refused
  at drive time" is false in current code.
- **L4 — shared proxy pool + shared last-used slot.** One `_proxy_pool()`
  serves Devon and user sessions; same proxy can be handed to both
  concurrently. `UserSessionStore.record_last_used` is a single global slot;
  `_control_browser_start` defaults browser/proxy from it when omitted.
- **L5 — shared live-session registry.** `sessions.register_service`
  registers every service process-wide; `live_sessions()` / `find_live_tab()`
  list Devon + user tabs together (label-only distinction).
- **L6 — secrets at rest.** `DevonProfile.proxy` stores the resolved
  authenticated proxy URL verbatim in `profiles.json` (plaintext); masking
  only at display. No seed-uniqueness check — same preset+seed gives
  identical fingerprints.

Fingerprint pieces:

- Seeded fingerprint: works (probe-verified deterministic per seed).
- **Canvas noise: partial, known defect VERIFIED in code.**
  `devon_browser.py:canvas_noise_js` — closure-level PRNG advances per read,
  so a 2nd `getImageData` on the same canvas returns a different hash;
  `toDataURL` does `putImageData(noise(…))`, permanently mutating the live
  canvas (solid fills perturbed, drifting on repeat); `getImageData` returns a
  noised copy without writing back — the two paths are inconsistent. Only R/G
  channels, 2% of pixels; WebGL `readPixels`, `OffscreenCanvas`, `toBlob`
  not patched.
- WebGL / audio spoofing: genuinely absent (admitted in module docstring).
- UA/timezone/platform consistency: partial — `platform`, `is_mobile`,
  `has_touch`, `device_scale_factor` are stored but never applied; the
  `android-chrome` preset launches a desktop Chromium context with a mobile
  UA, no touch, DSF 1.0.
- Headless tells: works (webdriver/chrome/plugins/permissions stubs,
  `--disable-blink-features=AutomationControlled`).

Proxy:

- Per-profile proxy from live pool: partial — resolved authenticated URL is
  snapshotted into `DevonProfile.proxy` at creation and used verbatim at
  `open_tab` (no re-resolution; dead/rotated entries go stale). Raw-URL /
  `host:port` refs bypass all health checks. Pools without `health_check`
  are "trusted as listed".
- Mid-session switching: works via relaunch only
  (`_switch_devon_proxy` → `_relaunch_user_tab`); `RenderedTab` has no
  `set_proxy`; `BrowserService.rotate_proxy` / `set_session_proxy` iterate
  only plain tabs (silent no-op for rendered tabs); `rotate_proxy` requires
  `attach_proxy_pool`, which has zero callers — the service-level rotation
  API is dead.
- Fail-closed: partial — pool path raises honestly; raw-URL refs unchecked.
- Tier gate (free proxies never carry logins): enforced in `picker_rows`
  and service rotation, **not** in `_resolve_proxy` (the path actually used).
- Proxy→locale/timezone alignment: genuinely absent.

Other:

- Profile deletion: partial — deletes only the JSON record + audit line, not
  the profile's `playwright-storage.json`, downloads, or estate cookies; a
  deleted profile's logins persist and can be re-seeded. Live-tab guard
  exists only in the chat layer, not in `store.delete()`.
- Vendor-claim model: partial — records engine+vendor id as Devon's, rejects
  duplicates, but never verifies the profile exists in the vendor app.
- Vendor creation: dead-or-unwired (honest refusal) — only AdsPower wired.
- `nomorals/browser/profiles.py` (`BrowserProfile`/`ProfileStore`): complete
  and self-consistent, but **zero production consumers** beyond the
  `__init__.py` re-export. Parallel profile system with the opposite design
  (explicitly refuses canvas/WebGL spoofing). Resolve: wire it or remove it.
- Surfaces: chat `/browser devon …` works (owner-only); brain tools are
  read-only status (`browser_status_tool(action="profiles")`); CLI: genuinely
  absent (no `browser`/`devon` subcommand).
- Tests: `tests/test_devon_browser.py` (10 tests). No test covers
  repeated-`getImageData` stability, estate fallback, vendor-claim drive-time
  check, `rotate_proxy` on rendered tabs, or proxy→timezone alignment.

## Slice 3 — Grants + runtime adaptation

- Registry default grant mode `context`: works. Bare registry deny-closed:
  works. Nested grant inheritance: works (never widens). Modes
  `none`/`all`/`explicit`/`context`: works, configurable, safe default.
- **Capability-less tools ungated (silent hole).** Enforcement branches only
  fire `if spec.capability and spec.capability != "none"`; a tool with
  empty/`"none"` capability is never grant-checked.
  `nomorals/agents/scheduler.py:1518-1519` admits it. Same hole in the
  scheduler edition (`grant_for_tool` returns `none()` but the registry
  still runs the tool).
- Durable timed grants (`core/grant_registry.py:GrantRegistry`): works,
  narrow scope — records only `TimedGrant` (immune/police path); **not
  consulted by `ToolRegistry.call`**; no per-profile/per-chat grant store.
- Role-preset grants + ceiling (`core/policy.py:2041 grant_for_role`):
  works.
- `AgentContext`: one object per process; fields `settings, db, bus, router,
  memory, tools, actor="system", capabilities=CapabilitySet.all()` (default).
  **No `profile_id`, `user_id`, or `chat_key` field.** `build_context`
  default: `capabilities or CapabilitySet.all()` — a context built without an
  explicit grant is owner-full.
- `LoopContext` (`agents/agent_loop.py:33`): carries `platform, chat_id,
  chat_kind, chat_key, thread_id, is_owner_dm, owner_mode, live_game,
  resource_profile`. No actor, no capabilities. `build_loop_context` wraps
  everything in try/except — on failure `resource_profile` stays
  `"workstation"`, `chat_key` stays `""` (silent widening).
- Owner grant in brain loop: works (`brain.py:1135 generate_with_tools`,
  owner passes context capabilities; outsider hard-narrowed to
  `{model.call, social.play, fs.read}`, fail-closed to `none()` on error).
- **Silent fallback: no-runtime DM = owner** (`coremind.py:2313-2338`).
  With no runtime, any DM passes; test/CLI-only path, but a standalone
  `CoreMind` treats every DM sender as the owner.
- **`loop_ctx` on shared context (cross-chat race).**
  `partner/tool_loop.py:607-612` does `setattr(registry.context, "loop_ctx",
  dict(loop_ctx))` — mutates the process-shared `AgentContext`. Concurrent
  chats overwrite each other's turn context; a tool reading `ctx.loop_ctx`
  can observe another chat's `chat_key/sender_id`.
- `GeneralAgent` capability fallback: partial, silent widening
  (`general.py:309-311`) — spec without capabilities inherits the full
  owner grant instead of failing closed.
- Scheduler jobs: run as minimal named grant (`scheduler.py:1509
  grant_for_tool`, mode `minimal`), routine grants via `RoutineGrant`.
  Jobs run as `scheduler:<job>`, not as a profile — capability-scoped but
  **not data-scoped**: nothing prevents a scheduled tool from reading/
  writing another chat's rows if its capability allows it. Job payload may
  override `routine_mode / routine_path_scope / routine_ttl_s /
  routine_max_uses` (self-granted privilege; job-creation gating untraced).
- MCP server: principal model works (`api/server.py:158`, owner `all()`,
  default bounded local); grant-filtered listing + calls work
  (`api/mcp_server.py:810, 988-1018`); per-session/thread principal works.
  **Stdio context is `all()`-capable** (`mcp_server.py:1769-1771`
  `_build_stdio_context` — safety rests on every call site passing the
  principal grant explicitly). Token mode silently falls back to the bounded
  local grant on mismatch (safe direction, silent).
- Config/provenance: works. `NM_PROFILE` preset sets tuning only — not
  grants, secrets, models, or per-user behaviour. Environment-profile
  adaptation is global and process-wide (read from env at each call site).
- **Secrets scoping: genuinely absent.** All secrets are global env/config
  keys on the single shared `Settings`. No per-profile/per-chat/per-actor
  scope; enforcement is capability-gating only.
- **Model/provider per profile: genuinely absent.** One global provider +
  fallback chain; `persist_provider_override` stores a **global** provider
  switch — a `/model` switch in one chat changes the model for every chat.
  Per-role models exist instead (global by role name, not by profile/chat).
- Per-profile config layers: genuinely absent.
- `RoleSpec` locked contracts: work. Orchestrator role binding: works.
- Persona/profile switching in the agent layer: genuinely absent. Single
  global `Persona`/`default_persona()`; `RoleSpec.voice` varies tone per
  role, not per user/chat/profile. Sub-agent data isolation: genuinely
  absent (grant narrows, storage shared).

## Build plan (this branch)

### Track A — browser profile boundary (worktree `nomorals-2.0-profile-rt-browser`, branch `feat/profile-runtime-browser`)
1. L1: estate fail-closed — Devon service refuses to seed when its own
   `cookies.sqlite3` cannot open, instead of falling back to the home estate.
2. L3: enforce `is_devon_vendor_profile` at drive time in
   `_start_run_on_engine` (vendor branch) and `_control_browser_start_external`.
3. Canvas noise: deterministic per read (seed by pixel coordinates or reset
   PRNG per call); `toDataURL` must not mutate the live canvas; keep the
   two paths consistent.
4. L2: scope estate seeding per profile (`devon-<name>` session); delete
   storage/estate rows on profile delete; live-tab guard inside
   `store.delete()` as well as the chat layer.
5. Proxy: re-resolve (or re-check) a Devon profile's stored proxy at
   `open_tab`; add the tier gate to `_resolve_proxy`; resolve the dead
   `rotate_proxy`/`set_session_proxy`/`attach_proxy_pool` API (wire it or
   delete it, documenting relaunch as the switch path); align
   timezone/locale to proxy country on switch.
6. Fingerprint consistency: apply `is_mobile`/`has_touch`/
   `device_scale_factor` to the Playwright context.
7. Resolve `browser/profiles.py` (parallel dead system): wire it into the
   plain-HTTP tab path or remove it with its tests.
8. Tests for each fix, incl. repeated-`getImageData` stability, estate
   fallback refusal, vendor-claim drive-time refusal, per-profile estate
   scoping, proxy re-resolution. No new hard caps; limits configurable,
   unlimited default.

### Track B — profile entity + runtime adaptation (worktree `nomorals-2.0-profile-rt-core`, branch `feat/profile-runtime-core`)
1. **New: a real switchable Profile entity** (`nomorals/profiles/`).
   Profile = view over a person: owner record + family roster members +
   Devon record. Per-person settings stored in family `profile.json`
   (wiring its dead read-side) for members and a new owner profile record
   for the owner. Fields: id, name, kind, locale, timezone, model/provider
   override, verbosity. Active profile is **per chat_key** (stored alongside
   the per-chat profile), default owner. Surfaces: `/profile
   list|create|switch|show` (owner-gated), `nm profile …` CLI, `profile`
   brain tool (status/switch, owner-gated), help entries.
2. `AgentContext` gains `profile_id`; `LoopContext` gains profile; brain
   loop resolves the active profile per turn from the chat's stored profile.
3. Preferences: add a `person_id` dimension (default `owner`, migration
   keeps existing rows as owner) so member taste never pollutes owner taste.
4. Per-profile model/provider: scope `persist_provider_override` per
   profile (router reads the active profile's override, falling back to the
   global chain).
5. Family `profile.json`: wire `get_profile` readers (family service reads
   per-person settings from it); add requester/visibility enforcement to
   `put_profile`/`get_profile` matching `get_item`/`list_items`.
6. `/people add` slug collision: disambiguate (suffix) instead of merging
   distinct same-name people; prefer `platform:sender_id` keys where known.
7. Total recall provenance: when a recalled memory comes from a different
   chat than the current one, render its chat attribution even under
   `provenance_mode="silent"` (silent only within the same chat).
8. Capability-less tools: deny-closed by default in the registry
   (measure how many tools lack capabilities first; explicit allowlist only
   for known-safe ones, with reasons recorded).
9. `loop_ctx` race: stop mutating the shared context; pass turn context
   through the call (per-call context) instead of `setattr` on
   `registry.context`.
10. `GeneralAgent`: spec without capabilities defaults to a safe read-only
    spec, never the full owner grant.
11. MCP stdio context: build with `CapabilitySet.none()`; every call already
    passes the principal grant — verify and test. Token mismatch: loud
    failure notice in status (keep the safe fallback).
12. No-runtime DM = owner: fail closed (standalone `CoreMind` DM is not
    owner) with a test-only override flag.
13. Identity/life: bind `owner_id` to the `OwnerRegistry` identity instead
    of the literal `"owner"` where the dispatch layer knows it.
14. Scheduler jobs: stamp originating `chat_key`/`profile_id` on job rows at
    creation and expose them in the job context (data-scoping groundwork;
    full data-scoping is a follow-up, not this branch).
15. Tests for each fix + boot check. No new hard caps; limits configurable,
    unlimited default. Do not break the family registry's intentional
    isolation (no family brain tool through the global registry).

### Integration (coordinator, in `nomorals-2.0-profile-runtime`)
Merge both tracks into `feat/profile-runtime`, resolve conflicts, run the
affected test suites with `git stash` baselines for failures, boot check
("Devon: ready" in isolated NM_HOME), push via the Git Data API scripts.

## Status note — wave-3 profile/runtime sizing (2026-12-22)

The census above is historical (base e39a7b9). Its headline gap is
closed: a switchable per-person profile exists
(`nomorals/profiles/service.py:ProfileService`, active per chat_key;
`nm profile` in `cmdline/commands/profile.py` shows/switches it).
`nm profile` therefore does **not** show the environment runtime
tune; that surface is `nomorals/core/profile_visible.py`
(`profile_summary` / `profile_runtime_report`) over
`nomorals/core/runtune.py:RuntimeTune.describe`, which now shows
effective tune + live signals (load/RAM/GPU/battery/thermal) +
sizing envelope + per-knob provenance + this profile truth.

Wave-3 sizing: `RuntimeTune.sizing` (`SizingEnvelope`) is the one
width API organs consume — lane workers + owner reserve, group
actor parallelism, command fast-lane width, scheduler concurrency,
browser session lanes, tool batch width, provider gate width,
background/download/mission/chat widths. Stephanie's rule is
encoded: capability (`CAPABILITY_INVARIANTS`: context budget, model
preference, mission autonomy, download/upload size) is invariant
across profiles and immune to live pressure; only scheduling
adapts, with fairness floors (owner reserve ≥ 1, command lane ≥ 1,
groups parallel-fair via aging) and owner/env/settings override
always winning. `core/lanes.py` default sizing now comes from the
tune (`NM_LANES_WORKERS` still wins; explicit constructor args win).

Remaining gaps (also in `runtune.profile_department_gap()` for the
department-completeness organ): `context.extras["tune"]` is read by
partner runtime/coremind/research swarm/download swarm/browser
tools/workspace but nothing in production sets it; hardcoded sizing
remains in scheduler, group runtime, browser concurrency, tool
`call_many`, and command dispatch until they adopt the envelope;
`RuntimeSettings` has no sizing-knob fields yet (env
`NM_RUNTIME_<KNOB>`/organ aliases and `runtime.<knob>` getattr
work today).
