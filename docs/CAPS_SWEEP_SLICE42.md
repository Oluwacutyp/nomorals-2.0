# CAPS SWEEP — SLICE 42: voice_status derivation without torch + lease-less destructive tools + price_watch_tick duplicate

Base: `b8e776c` (slice 41 — election powers + spy multi-spy group
rewrite + scavenger photo-proof, i.e. slices 1–41). Branch:
`feat/games-classes-improve-slice42`. No merge to main; no push yet
(coordinator pushes/merges at the end).

## 0. Worktree note

`~/workspace/nomorals-2.0-gc-s42` arrived mid-checkout (7,766 files
showing deleted, `index.lock` held by the still-running `worktree
add`). Restored with `git restore .` once the lock cleared (no git
process running, lock file gone) and verified clean at `b8e776c`
before starting. Baselines were taken in a clean-checkout worktree
at the same base (`~/workspace/nomorals-2.0-gc-s42-base`, detached
HEAD `b8e776c`, verified 0 changes), never with `git stash`.
`TMPDIR` was `~/workspace/cap-sweep-scratch/s42/tmp` for every test
run; logs under `~/workspace/cap-sweep-scratch/s42/logs/`.

## 1. Baseline — all three items reproduced live pre-fix

A probe (`cap-sweep-scratch/s42/probe42.py`) building the full
registry on the base code reproduced all three, before any fix:

- tools 1070, M-14 lease-less 74, exactly the slice-18 count.
- `duplicate tool name '__price_watch_tick__': first registration
  stands (duplicate_mode=warn)` — winner: autonomy's
  `_price_watch_tick_tool` (`nomorals.tools.autonomy`, flight tick
  via `run_price_watch_tick_once`, Notifier publish).
- `derived_needs_brain("voice_status")` raised `ImportError: the
  TorchMoji emotion frontend needs torch, which is not installed
  on this machine` — traceback through `_local_import_map` →
  `getattr(mod, alias.name, None)` →
  `nomorals/voice/vits/moji/__init__.py: __getattr__` →
  `require_torch`. This box has no torch (system python or user
  site), same as slice 12/18.

## 2. Per-item verdicts

### (1) voice_status derivation — FIXED, degrades instead of raising

Root cause, two halves. The walker's `_local_import_map` used a
plain `getattr(mod, alias.name, None)` to resolve a function's
local imports; a PEP 562 module `__getattr__` may raise something
other than `AttributeError` — `moji.__getattr__("TorchMoji")`
raises `ImportError` when torch is absent — and `getattr` with a
default propagates that. So merely *looking* at the name sank the
whole needs-brain walk. The `moji.__getattr__` itself is left
alone: raising `ImportError` with the named fix is its documented
contract for real users of `TorchMoji`; the walker is the place
that must tolerate it.

Fixes in `nomorals/tools/registry.py`:

- New `_safe_getattr(obj, name)` — `getattr` that never raises;
  an attribute whose access raises is unresolvable, never fatal.
  Used at the three walker resolution sites (`_local_import_map`,
  and both `getattr` branches of `_resolve_value`).
- `derive_tool_needs_brain` now wraps `_fn_model_backed` in a
  fail-safe: any walker raise logs a loud warning and returns
  `(False, "derivation degraded: …", True)` — DEFERRED, so the
  degraded verdict is never stored on the spec and never written
  to the disk cache; a later read re-derives once the environment
  changes. This also fixes a second-order effect: the raise used
  to abort the whole `derive_all_needs_brain` pass (every tool
  after `voice_status` alphabetically left undeclared, disk cache
  never saved — the on-disk cache held only 888 flags and no
  `voice_status` entry). Post-fix the cache holds 1047 flags
  including `voice_status: False`.
- Torch provisioning is NOT added here: torch already has a wired
  provisioning path (`nomorals/characters/provision.py` installs
  `torch==2.4.1+cpu` from the PyTorch CPU index, and the voice
  status matrix names the fix). The derivation must degrade on a
  torch-less box regardless — the census test runs on one — so no
  torch install was done in this cell.

The slice-18 explicit exclusion is removed:
`test_registry_counts_hold` now counts all 1070 tools
(`NEEDS_BRAIN_CENSUS` stays 81 — `voice_status` derives False)
and `tests/registry_census.py` documents the fix. A new
derivation failure still fails loudly through the pinned count.

### (2) The 74 lease-less destructive tools (M-14) — ADJUDICATED, 0 real leases, 74 reasoned nones

New `nomorals/tools/lease_needs.py`: `LEASE_NEEDS` (tools with a
genuine static named resource — empty today) and
`LEASE_NONE_REASONS` (all 74, each with its evidence), plus
`declared_lease_needs(name)`. `ToolRegistry.register` applies the
adjudication in the M-14 block, so an adjudicated tool carries a
real declaration on its spec (`lease_needs=()`, visible in the
schema, distinct from undeclared) and only a never-adjudicated
tool lands in `_lease_needs_missing`. (Implementation note: the
effective value rides a separate `_effective_lease_needs` local —
`do_register` closes over `register()`'s `lease_needs` parameter,
so assigning the bare name there shadowed it and raised
`UnboundLocalError` on the read above; caught by the first test
run, fixed before re-running.)

Live breakdown of the 74: `social.bulk` 48, `exec.code` 10,
`exec.shell` 8, `db.admin` 5, `fs.delete` 2, `exec.install` 1
(no `social.dm`, no `sys.shutdown`). Per-tool scope was checked
against the live registry dump (module + description) and, for
the non-obvious ones, the implementation:

- The social bulk family (48) addresses its target at call time
  — a runtime `chat_key` / group / user / message. A lease names
  a STATIC resource and there is no static name for "the group
  this call happens to address"; a lease on `social`/`telegram`
  would fence nothing real while refusing every db-less call
  under fail-closed. The platform adapter serializes per-chat
  admin actions; the gate is the owner-only capability plus
  confirm. Six of the 48 are read-only in effect
  (`telegram_admin_rights`, `telegram_members`,
  `telegram_invite_link`, `tgbot_admin_rights`, `tgbot_admins`,
  `tgbot_invite_link`) — the SOCIAL_BULK label is coarse.
- The exec family (19) are execution primitives: the command /
  snippet / plan / repo is a runtime argument; two concurrent
  runs do not mutate one named thing. `lint` runs `ruff check` +
  `ruff format --check` (read-only), `ruff_ratchet` calls
  `check_ratchet` (never `update_ratchet`), `code_session` only
  inspects a session, `hash_crack`/`regex_lab` are pure compute.
- The db.admin family (5): the engine is the fence. SQLite
  serializes VACUUM / checkpoint single-writer (a concurrent
  attempt errors, never corrupts); the sweeps delete by expiry
  (idempotent). `trivia_bank_purge` is additionally proven
  invoked db-less — the owner-success test calls it on a bare
  registry — so a lease would refuse legitimate calls.
- The fs.delete pair: `fs_delete` takes a runtime path
  (fingerprint approval gates it); the snapshot prune suppresses
  `OSError` on every unlink, so a concurrent second prune is a
  benign no-op by construction.
- `provisioning_install` is the sole install actor — the
  provisioning tick never installs (drift / key health / disk
  only) — so there is no second installer to fence against.
- `__marketing_send_drain_tick__`: single-instance 15m scheduler
  job, and its seam drain CAS-claims each row (a lost CAS skips
  the row — another engine owns it).

The deciding experiment, run live: a tool declaring a real lease
(`['workspace']`) on a bare registry refuses with "no lease store
is available — refusing to run unfenced" (fail-closed default),
while the same tool with `()` runs. So a blanket real lease over
the 74 would break db-less invocations the tests prove exist;
`()` with a recorded reason is the honest declaration, not a
suppressed warning. A new destructive tool nobody adjudicated
still lands in the missing summary (pinned by test).

### (3) __price_watch_tick__ duplicate — FIXED, autonomy's is canonical

Two registrations existed: `nomorals/tools/autonomy.py`
(flight-price-watch tick via `run_price_watch_tick_once`,
Notifier publish, beside `__flight_track_tick__`) and
`nomorals/tools/scheduling.py` (via `_simple`, calling the
thinner `run_price_watch_once`). Autonomy registers first in
`register_builtins`, so autonomy's stood and scheduling's was
dropped with a warning on every boot. Canonical is autonomy's:
`nomorals/travel/watchers.py` documents "the tick tool lives in
tools/autonomy.py" and `ensure_schedule` names it; the
scheduling copy's only other consumer was
`test_tick_tools_registered`'s assertion. Removed the tuple
from scheduling's `_simple` loop (and fixed the "six
formerly-dead registrars" comment to five); the test now asserts
scheduling does NOT register it and autonomy DOES. Tool count
unchanged (1070 — the duplicate was dropped anyway).

## 3. Tests

New `tests/test_slice42_lease_voice_dup.py` — 13 tests, all pass:

- voice: `voice_status` derives False without torch (flag stored,
  not deferred); `_safe_getattr` returns None when `__getattr__`
  raises; `_local_import_map` skips a raising attribute; a walker
  raise degrades to deferred False, logged, never stored.
- leases: M-14 summary is `{}` on the full registry; every
  destructive tool declares `lease_needs`; the allow-list covers
  real destructive tools with non-empty reasons and the specs
  carry `()`; no destructive tool sits outside both tables; a new
  unadjudicated destructive tool still lands missing; a
  declared-none tool runs on a bare registry while a really-leased
  one refuses (fail-closed proof).
- duplicate: no "duplicate tool name" warning during the full
  build; `__price_watch_tick__` is autonomy's
  `_price_watch_tick_tool`; scheduling does not register it.

Post-fix probe (same probe as §1): tools 1070, missing 0,
dups [], `voice_flag=False`, `voice_error=False`.

Affected suites, slice vs clean-checkout baseline at `b8e776c`
(same suites, same order; baseline runs used an isolated
`NM_HOME` to keep the needs-brain cache from crossing over):

| batch | slice | base | failures |
|---|---|---|---|
| A: braindispatch census, scheduler registrars, warning flood | 49 pass / 4 fail | 49 pass / 4 fail | identical set |
| B: d18p6 fields/acceptance, audit-fix registry, tool registry routine | 56 pass / 15 fail | 56 pass / 15 fail | identical set |
| C: storage, wave burndown, snapshot, deadthings jobs, marketing | 102 pass / 4 fail | 102 pass / 4 fail | identical set |
| D: tools, argument-bound policy | 55 pass / 8 fail | 55 pass / 8 fail | identical set |
| new slice-42 tests | 13 pass / 0 fail | — | — |

Total affected: 262 pass / 31 fail on slice vs 262 / 31 on base.
Zero regressions; every one of the 31 failures is pre-existing
on the base, byte-identical in the logs (modulo line numbers,
memory addresses, random job ids):

- kind census 435 rows, not 433 — slice-40 drift: the game
  handler gained `league`/`jam` verbs, which the walker derives
  NEEDS-BRAIN against the v4 CSV's STANDALONE (`game/league`,
  `game/jam` misses); the tampered-expectation test fails on the
  same rows. Needs a census re-pin (not this slice).
- `test_dead_registrars_register_canonical` for `guardrails` and
  `price watch`: the second `ensure_schedule` call returns a
  different job id ("no churn" violated — stale spec replaced).
  Pre-existing; `ensure_schedule` untouched by this slice.
- routine snapshot-prune ticks (`scoped`/`allowlist`/`token`/
  `unlimited` + per-job payload override): prune reports
  `retention_days: 0` ("retention unlimited — nothing pruned")
  because the cap sweep made the default 0 (keep forever) and
  the test seeds a store with no setting. Pre-existing.
- d18p6 grouped-listing/declared-fields ×8, `test_no_bare_urlopen`
  (`stream.py`), `test_full_programme_narrative` — pre-existing.
- `test_tools.py` RegistryTests ×7 (setUp registers with
  `capability=None`, refused under strict mode) and the
  argument-bound explicit-override test — pre-existing.

## 4. Boot check

`python -m nomorals doctor` in an isolated NM_HOME
(`cap-sweep-scratch/s42/boot_home`), exit 0: NoMorals Core
0.1.0, profile=workstation, fresh DB v0 (96 pending, read-only),
mock LLM provider (none configured), numpy+PIL yes, torch no.
No "Devon: ready" line is printed by doctor, so none is claimed.
The ✗ rungs (temurin-jdk, ghidra, unblob, binwalk, tshark,
frida, gdb, php-web) are unprovisioned engines, pre-existing and
unrelated to this slice.

## 5. Left for a later slice

- Kind-census re-pin: `game/league` + `game/jam` (slice 40) make
  the census 435 rows vs the pinned 433; `test_kind_census_reproduces`
  and `test_tampered_expectation_is_caught` fail on the base too.
- Registrar no-churn: `ensure_schedule` for `guardrails` and
  `price watch` replaces the job on the second call instead of
  returning the same id; fails on the base too.
- Routine snapshot-prune tests vs retention default 0 (cap sweep
  made 0 = keep forever); fails on the base too.
- The d18p6 / audit-fix / tools / argument-bound failures listed
  in §3; all fail identically on the base.
- Live verification on the user's box: a real `__price_watch_tick__`
  firing (fare-drop note via Notifier) and a `voice_status` call
  through the brain — both are covered by tests here but not
  exercised against live Telegram/Duffel.
