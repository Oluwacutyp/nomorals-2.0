# CAPS SWEEP — SLICE 43

Branch: `feat/games-classes-improve-slice43`
Base: `bf26d40` on `feat/games-classes-improve-slice42` (slices 1–42).
Do NOT merge to main; do NOT push — the coordinator pushes/merges later.
No rebase/merge of main: `origin/main` has moved (slices 1–30 plus other
merges) and slices 31–42 are not in it; the coordinator handles
consolidation.

Worktree: `~/workspace/nomorals-2.0-gc-s43`, arrived mid-checkout
(7,769 deleted entries, `index.lock` held by the parent's still-running
worktree add); waited, then clean at HEAD `bf26d40`. Baselines were taken
in a pristine clean-checkout worktree
`~/workspace/nomorals-2.0-gc-s43-base` (detached HEAD `bf26d40`) — no
stash was used anywhere in this slice.

Scratch: `~/workspace/cap-sweep-scratch/s43/` (`tmp/`, `logs/`,
`base_home/`, `census_home/`, `probe_home/`, `slice_home/`,
`boot_home`/`boot_home2/`). Test runs used
`TMPDIR=~/workspace/cap-sweep-scratch/s43/tmp` and
`PYTHONPATH=/home/hatch/.local/lib/python3.12/site-packages`
(pytest lives in the `~/.local` install, not system Python).

## 1. Baseline reproduction (pristine base)

Slice 42 left 31 failures in batches A–D; reproduction adjudicated all
of them, plus 8 more in the same families, plus one more found while
running the neighbour `test_audit_fix_policy.py` — **40 pre-existing
failures total**, each reproduced on the pristine base before fixing:

- Batch A (4): 2 kind-census, 2 registrar (guardrails, price watch).
- Batch B (15): 8 `test_d18p6_registry_fields`, 1
  `test_d18p6_acceptance`, 1 bare-`urlopen` audit, 5 routine
  snapshot-prune.
- Batch C (4): 2 `test_chatops_wavef`, 2 `test_pass84_routine_flag`.
- Batch D (8): 7 `test_tools.py::RegistryTests`, 1 argument-bound
  explicit-override.
- Adjacent (8): 5 `test_storage.py::TestLockRetry`, 1
  `test_storage_audit_fixes` executemany-retryable, 1
  `test_snapshots.py::TestSelfUpdate` failed-pull, 1 marketing
  failure-ledger bound.
- Neighbour (1): `test_audit_fix_policy.py` ring-eviction test
  (`p._audit_limit = 2` raises — `_audit_limit` is now a read-only
  property).

Baseline logs: `cap-sweep-scratch/s43/logs/base_*.log`,
`base_detail1.log`, `base_E.log`, `base_wave*.log`,
`base_guardrails.log`, `probe_*.log`.

## 2. Per-item verdicts

### (a) Kind census — adjudication / re-pin (test was stale)

Probe: 435 rows, 391 matched, 44 misses; the two NEW misses were
`game/jam` and `game/league`, both pinned STANDALONE but deriving
NEEDS-BRAIN. Walker evidence: `_control_jam` reaches the brain via
`_game_engine` → `_game_table_sink`/`_game_suggest` and a direct
`brain_for(...).chat(...)`; `_control_league` via `_control_film_league`
→ `_game_engine` → `_game_table_sink` and `register_with_engine`'s
model-backed closure. Same adjudication as slice 12's `quiz`/`reclaim`:
both genuinely belong in `GAME_NEEDS_BRAIN`.

Change (`tests/test_braindispatch_census.py`): added `"jam"` and
`"league"` to `GAME_NEEDS_BRAIN`; re-pinned 435 rows / 393 matched
(and 392 after tampering). No CSV change (CSV has `game` GENERIC;
verbs derive from handler branches). New walker-evidence test in
`tests/test_slice43_leftovers.py`.

### (b) Registrar no-churn — one real bug, one stale test, one hardening

**Price watch — real registrar bug** (`nomorals/travel/watchers.py`).
`WATCH_CRON = "0 7 * * *"` (bare) but `Scheduler.list_jobs()` returns
the formatted canonical spec `"cron 0 7 * * *"`; `ensure_schedule`
compared them with plain `==`, so every call removed and re-added the
job under a new id. Fixed by comparing with `specs_equivalent`
(the shared canonical comparator; the other formerly-dead registrars
use canonical `ensure_job`, price watch hand-rolled the comparison).

**Guardrails — stale test entry** (`tests/test_scheduler_registrars.py`).
The test looked for job `"guardrails daily"` / tool
`"__guardrails_tick__"` (the module's own unused constants) but
`guardrails.ensure_schedule` deliberately delegates to
`marketing/jobs.ensure_guardrails_job`, the documented "single boot
call", which registers job `"marketing guardrails daily"` and tool
`"__marketing_guardrails_tick__"` — and boot calls both, so the
delegation is what prevents two guardrails jobs. The DEAD entry now
names the canonical marketing job/tick.

**`_ensure_one` canonical compare — hardening, with a trap**
(`nomorals/marketing/jobs.py`). The old `==` worked for the default
guardrails spec but was fragile for bare-cron env overrides and the
send-drain job (`"every 15m"` declared vs `"900"` stored). Switched
to `specs_equivalent` — but the first attempt passed
`kind_a=_field(existing, "kind")`, which broke no-churn:
`list_jobs()` specs are already formatted (`"cron 0 6 * * *"`,
`"every 900s"`), and `canonical_spec` with `kind="cron"` treats the
whole text as bare detail, double-counting the prefix. The kind hint
must NOT be passed for `list_jobs()`-sourced specs (raw DB detail
would need it, but `_ensure_one` never sees raw rows). Fixed; the
comment says so explicitly.

**Orphan guardrails tick removed** (`nomorals/tools/scheduling.py`).
While fixing the registrar test it surfaced that scheduling.py also
registered `"__guardrails_tick__"` (running `run_guardrails_once`),
which no job ever fires — the same duplicate shape slice 42 removed
for price watch. Removed the tuple (and fixed the "five formerly-dead
registrars" comment to four). Consequences, all re-pinned and tested:
tool census 1070 → **1069** (`tests/registry_census.py`,
`NEEDS_BRAIN_CENSUS` unchanged at 81 — the removed tick derived
False); `test_tick_tools_registered` now skips the guardrails tick in
the scheduling loop (like price watch) and asserts
`marketing/tools.py` registers `__marketing_guardrails_tick__` and
scheduling registers neither tick. New test
`OrphanGuardrailsTickTests` pins the builtins registry holds the
marketing tick only. The guardrails module constants
(`GUARDRAILS_JOB`/`GUARDRAILS_TICK_TOOL`/`GUARDRAILS_CRON`) are still
dead — left in place, noted for a later slice (removing public-ish
constants is a wider call).

### (c) Routine prune vs retention-0 — test was wrong

The five `test_tool_registry_routine.py` prune tests seeded a 200-day-old
snapshot and expected the routine prune tick to remove it — but
`SnapshotStore.retention_days` defaults to `0` = keep forever
(`prune()` returns `removed_count: 0`, "retention unlimited (0)"),
pinned by `tests/test_gapfix_snapshot.py`, and production
`__snapshot_prune_tick__` calls `prune(store)` with no override. The
production behaviour is correct and consistent with the no-caps rule;
the routine tests were wrong to expect pruning from an unset store.
`_seed_store` now calls `set_retention(store, 30)` (retention is
opt-in). New test pins both sides: no retention → 200-day-old
snapshot survives; retention 30 → it is pruned.

### (d) d18p6 / audit / tools / policy

**Grouped listing — real code bug** (`nomorals/tools/registry.py`).
`grouped_listing` put public tools (`capability="none"`) into
"rejected unless authority" because `CapabilitySet.none().grants("none")`
is False. The other three paths (`schemas()`, call enforcement,
`explain_call`) all exempt `"none"`; the listing was inconsistent.
Fixed the listing to exempt `"none"` (did not touch `grants()`).
New test pins it.

**d18p6 fixtures + `test_tools.py::RegistryTests` — stale under
strict capability mode.** CR-7 strict mode is now the default:
`register` refuses empty capability unless legacy mode; public tools
must use `capability="none"` with `annotations={"read_only": True}`.
Fixtures in `test_d18p6_registry_fields.py` (`plain`, `leased`,
`declared_none`, `sick`, `tired`), `test_d18p6_acceptance.py`
(`read_notes`, `gpu_render`) and `test_tools.py` (`add`, `boom`)
predated strict mode. Updated to the public-tool spelling; gated
tools keep `capability="admin.danger"`, so the pinned groupings
(plain/leased non-gated, gated/admin-wipe rejected) hold.

**Duplicate registration — test expectation vs H-11.**
After the strict-mode fix, `test_reregistering_a_name_replaces_the_implementation`
failed 5 != 50: the default `duplicate_mode="warn"` keeps the FIRST
registration (H-11: duplicates must never silently overwrite —
last-wins shadowing hid real tools). The test predated H-11. The
replacement behaviour is pinned on the documented `"allow"` mode
(legacy last-wins) instead, and a new companion test pins the
default warn behaviour (first stands).

**Argument-bound explicit override — stale after H-24.**
`test_explicit_override_still_bypasses_ordinary_actions` passed bare
`explicit_override=True` and expected allow; H-24 deliberately made
bare `True` never bypass (structured mode needs a structured
`ExplicitOverride`). Rewrote the test to mint a structured override
for `Capability.FS_WRITE` (allowed once) and assert bare `True` is
denied with a "structured" reason. Policy code unchanged; the
behaviour is already pinned in `test_audit_fix_policy.py`.

**Bare `urlopen` in stream tools — real code issue**
(`nomorals/tools/stream.py`). `_health` used
`urllib.request.urlopen(f"{url}/health")`; the codebase seam is
`nomorals.core.http.http_urlopen` (size cap + SSRF protections).
Switched to it with `allow_private_ips=True` (loopback default
`127.0.0.1:8899`, like other loopback callers). New loopback-server
test pins `_health` returns the JSON dict and unreachable returns
`None`.

**Storage lock-retry tests — dead test seam, retry logic intact.**
`TestLockRetry` (×5) and the audit-fixes executemany test never
reached the flaky/proxy connection: `Database.execute`/`executemany`
route through long-lived write agents that fetch their connection
once at agent start, and the tests replaced `db._connection` after
`migrate()`. The retry logic itself (`_with_lock_retry` on the
routed path) is present and correct. Repaired the seam honestly:
install the flaky/proxy (disarmed) before `migrate()` so agents
cache it, arm it for the test body. Assertions unchanged.

**Snapshot self-update failed-pull — stale scenario after gates.**
`test_failed_pull_leaves_tree_untouched` built `UpdateManager(home, mgr)`
with production pre-update gates, which fail closed on a non-git home
before quiesce/snapshot/pull — so the test never reached the pull
failure it pins. Gates behaviour is correct and pinned elsewhere.
The test now uses the injected construction (`health_checks=[...]`)
like its siblings to reach the pull-failure path.

**Marketing failure ledger — stale bound expectation.**
`test_ledger_bounded_and_counted` recorded 250 failures and expected
200 retained; slice 7 deliberately made the ledger unlimited by
default ("no silent drop", `_MAX_FAILURES = 0`). The test now sets
`NM_MARKETING_FAILURE_LEDGER=200` to pin the bound, and a new test
pins unlimited-by-default (250 recorded → 250 retained). The bound
remains an owner knob.

**Chatops registry — stale exact-home assertion.**
Three newer owner-only read surfaces (`account`, `contact`, `radar`)
joined the chatops LIST_GROUPS home; all are in `CONTROL_COMMANDS` /
`COMMAND_DETAILS` / `LIST_ONELINERS`, not public/game, owner-only
via `caller_may_run`. The exact-home assertion now pins
`CHATOPS_COMMANDS | {"account", "contact", "radar"}`; they are NOT
added to `CHATOPS_COMMANDS` (runtime dispatch literal still equals
it, proven by `test_dispatch_literal_set_matches`).

**Telegram adapter origin — real robustness bug**
(`nomorals/social/chat/telegram.py`). `_fresh_origin` read
`self._last_command` / `self._last_inbound_was_command` directly, so
a bare adapter (no `__init__`, no inbound history) raised
`AttributeError` out of a public verb. Both adapters now read them
via `getattr(..., {}) or {}`; honest origin with no history is `""`.
New test pins both adapters.

**Routine-flag list rendering — stale line-shape assumption.**
The routine marker was present and correct; the tests called
`.splitlines()` on an `ActionableMessage` and filtered lines with
`startswith(" [")`, missing the box-frame `"│ "` prefix. The helper
now strips the frame (and padding — the frame is two chars, so the
stripped line carries one leading space) and reads `.text`. Both
tests pass.

**Policy audit ring-eviction — stale after the property conversion**
(neighbour, confirmed on the pristine base). The test set
`p._audit_limit = 2`, but `_audit_limit` is now a read-only property
(explicit knob `audit_limit=` in the constructor, or
`NM_CORE_POLICY_AUDIT_LIMIT`). The test now constructs with
`audit_limit=2`; the eviction-then-verify-from-DB behaviour it pins
is unchanged.

## 3. Tests

New file `tests/test_slice43_leftovers.py` — 10 tests:
registrar no-churn ×4 (price-watch same-id, price-watch stale-spec
replace, guardrails canonical job, marketing-jobs all-three),
league/jam brain-reach ×1, prune retention ×1, grouped-listing
public ×1, stream health ×1, Telegram origin ×1, orphan
guardrails-tick ×1.

Affected-suite run (23 files, isolated `NM_HOME=slice_home`):
**599 passed, 0 failed** (`slice_full2.log`, exit 0, 498s).
Baseline for the same set: 40 failures (31 slice-42 leftovers + 8
adjacent + 1 policy ring-eviction neighbour). Intermediate runs:
fast batch 109 passed after the first fixes; census file 10 passed
after the TOOL_CENSUS re-pin; audit-fix-policy file passed
standalone after the ring fix.

No test was deleted and no assertion was weakened to get green: every
changed test either adopts the current documented spelling/mode
(strict `capability="none"`, `duplicate_mode="allow"`,
`audit_limit=2`, structured override, injected health checks,
`set_retention(30)`) or pins the corrected canonical name, and each
change is paired with a test that still pins the behaviour the old
test was guarding.

## 4. Boot check

`python -m nomorals doctor` in an isolated NM_HOME
(`cap-sweep-scratch/s43/boot_home2`), **exit 0**
(`slice_boot2.log`). NoMorals Core 0.1.0, profile=workstation, fresh
DB v0 (96 pending, read-only), mock LLM provider (none configured),
numpy+PIL yes, torch no. The ✗ rungs (temurin-jdk, ghidra,
unblob, binwalk, tshark, frida, gdb, php-web) are unprovisioned
engines, pre-existing and unrelated to this slice. No "Devon: ready"
line is printed by doctor, so none is claimed. (A first doctor run
in `boot_home` hit the 240s timeout while still initialising native
fallbacks; the re-run with a 900s budget completed in ~324s.)

## 5. Left for a later slice

- `nomorals/marketing/guardrails.py` constants `GUARDRAILS_JOB` /
  `GUARDRAILS_TICK_TOOL` / `GUARDRAILS_CRON` are now fully dead (no
  readers after the orphan-tick removal). Left in place; removing
  public-ish module constants is a wider call.
- Live verification on the user's box (as with earlier slices):
  price-watch second `ensure_schedule` on the real scheduler, the
  guardrails job firing `__marketing_guardrails_tick__`, and the
  routine prune tick with a real retention setting.
- The `kind_a` trap in `specs_equivalent` callers: any other
  `list_jobs()`-sourced comparison that passes a kind hint would
  double-count the prefix the same way. Only `_ensure_one` and
  the watchers call site were in scope; a sweep for other callers
  is a later-slice job.
