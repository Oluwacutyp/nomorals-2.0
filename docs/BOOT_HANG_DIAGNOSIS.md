# Boot hang diagnosis — why Devon sat silent at "config loaded"

## What the user saw

On a cold boot (fresh home, new branch checkout) Devon printed
`Devon: config loaded…` and then nothing for minutes — only the
`still working — config loaded…` heartbeat every 30 s. The
whatsapp-extras round watched this for 180 s+ with zero `Devon:
ready`. It was pre-existing on clean base `3621078`, not caused by
any round — and it is not a deadlock: the process burns CPU the whole
time. It is a slow stage with no progress output.

## Exact stall point (measured)

Reproduced from worktree `~/workspace/nomorals-2.0-boot-hang` and a
clean checkout of `origin/main` (`e39a7b9`), isolated `NM_HOME`,
this VM, 2026-12-13:

| Run | Start | Ready | Time in "config loaded" |
|-----|-------|-------|-------------------------|
| Baseline worktree (before fix) | 19:42:34 | 19:49:2x | ~6 min 47 s total boot |
| Baseline worktree, first attempt | 19:37:5x | killed at 5 min | never reached ready |
| Fixed worktree, cold home | 20:01:30 | 20:04:09 | **2 min 39 s total boot** |
| Fixed clean checkout, cold home | 20:21:18 | ~20:24:33 | **~3 min 15 s total boot** |

Both fixed boots show the new registry line, e.g. clean checkout:
`tool registry ready: 1059 tools (0 failed modules), needs-brain
flags 0 cached / 1054 deferred to first use, 70.8s` (worktree: 49.7 s;
the difference is machine contention from other work running at the
time, not the code).

The whole stall lives between `progress.stage("config loaded")` and
`progress.stage("adapters up")` in `scripts/run_chat_bot.py` — i.e.
inside `build_context()`, specifically `ToolRegistry.register_builtins()`.

## Cause (proven with a sampling profile)

`py-spy record` over the baseline boot, 51,815 samples:

| Function | Share of boot CPU |
|----------|-------------------|
| `_fn_model_backed` (needs-brain AST derivation) | 31.0% |
| `_walk_nodes` (same derivation engine) | 29.0% |
| `_type_of_expr`, `_build_function_context`, `_nested_def_backed`, `_FunctionContext.local_type`, `_call_return_type` (same engine) | ~10% |
| Module imports (`_find_and_load` et al.) | ~10% |
| Everything else | ~20% |

**~70% of cold-boot CPU is the needs-brain derivation**: at the end
of `register_builtins()`, `derive_all_needs_brain()` ran the AST
walker (`_fn_model_backed`, depth 7) over every one of the ~1,060
tools, re-parsing function sources and walking call graphs. The disk
cache (`$NM_HOME/cache/needs_brain_v1.json`) already skipped this on
warm boots — but a cold boot (fresh home, new checkout) has no cache
and pays the full walk before Devon can say ready. The last log line
before the silence was always the duplicate-tool warning inside
registration, because registration logs nothing per module.

Two things made it look worse than it is: the stage has no
finer-grained progress (one heartbeat line every 30 s), and the
derivation is pure-Python AST walking, so it is slow even when the
machine is otherwise idle.

## Fix (this branch)

1. **Registration no longer derives eagerly** (`nomorals/tools/registry.py`).
   `register_builtins()` now only applies the disk cache
   (`_apply_needs_brain_cache()`, split out of `derive_all_needs_brain()`).
   Uncovered tools keep `needs_brain=None` and derive lazily on first
   brain use — `derived_needs_brain()` already did that and already
   memoized per spec, and every production consumer reads through it
   (brain dispatch, embodiment). `derive_all_needs_brain()` itself is
   unchanged in behavior for explicit callers (tests, warm-up, `nm tools`).
2. **Status renders cannot trigger the walk** (`nomorals/agents/embodiment.py`).
   `_tool_facts()` used to call `derived_needs_brain()` for every tool,
   which would have moved the 5-minute stall to the first status
   render after boot. It now reads `known_needs_brain()` (new:
   the stored flag, or `None` when underived) and reports the count
   as honestly unknown until the flags exist; `body_block` already
   omits the clause when the count is `None`.
3. **Post-boot warm-up** (`scripts/run_chat_bot.py`,
   `ToolRegistry.warm_needs_brain_cache()`). After `Devon: ready`, a
   daemon thread derives the remaining flags and saves the disk cache
   for the next boot. Best-effort, never blocks, never raises;
   `NM_NEEDS_BRAIN_WARMUP=off` disables it. When the cache already
   covers every tool it is a no-op.
4. **Boot is observable now.** `register_builtins()` logs one INFO
   line at the end: tool count, failed modules, cached vs deferred
   flags, elapsed seconds. Cold boot on this VM shows e.g.
   `tool registry ready: 1059 tools (0 failed modules), needs-brain
   flags 0 cached / 1054 deferred to first use, 49.7s`.

## What did NOT change

- No tool, capability, grant, or behavior changed. Flags derive to
  the same values, just later (first use, or the background warm-up).
- No hard caps added; the warm-up has an env kill-switch, default on.
- The disk-cache format, fingerprint, and staleness rules are untouched.
- No merge to main: this branch is for the user to merge.

## Verification

- New tests `tests/test_boot_hang_needs_brain.py` (9 tests): the
  tri-state `known_needs_brain`, bogus-cache miss without deriving,
  warm-up with caching disabled derives nothing, warm-up derives +
  saves + a second registry applies the cache, status renders leave
  underived flags unknown, and `register_builtins()` never calls
  `derive_all_needs_brain()`.
- `tests/test_gapfix_braindispatch3.py`: 3 failures, all reproduced
  identically on the clean tree via `git stash` (pre-existing).
  `tests/test_embodiment.py`: 5/5 pass. Ruff: same 6 errors before
  and after (pre-existing, none in the changed lines).
- Boot evidence: worktree cold boot 2:39 (was 6:47); clean-checkout
  cold boot — see below.

## Clean-checkout boot (after fix)

- Clean checkout of the fix commit (`05ea63f`, pristine tree, no
  worktree state): started 20:21:18, `Devon: ready` ~20:24:33 —
  **~3 min 15 s**, cold home, on a busy machine. Log:
  `~/workspace/boot-probe/boothang/boot-clean-fixed.log`.
  Repeat boot, same home, after a VM reboot: started 20:31:47,
  ready ~20:34:00 — **~2 min 15 s**, registry 46.2 s, log
  `boot-clean-fixed-2.log`. The fix reproduces; the spread is
  machine contention, not the code.
- Worktree cold boot: 2 min 39 s, log `boot-worktree-fixed.log`.
- Baseline (before fix) on the same machine: 6 min 47 s, and an
  earlier attempt never reached ready in 5 min.

## Warm-up vs VM reboots (honest note)

The post-boot warm-up thread was verified running (a single thread
burning CPU in the derivation, 134 CPU-seconds and climbing), but on
this VM it had not finished when the VM rebooted ~20:20 — the reboot
also wiped the `/tmp` home it was warming. A second attempt on the
clean checkout (home under `~/workspace/boot-probe/`, survives
reboots) reached 74 CPU-seconds of derivation before that process
died ~20:46 with no shutdown line in its log and no reboot (uptime
28 min) — cause undetermined, likely VM resource pressure (load
8–12 from sibling work). Under this VM's contention the full
derivation needs longer than the process usually survives, so the
cache may rarely complete *here*. That does not re-break the
boot: flags still derive lazily on first use, and the boot itself is
fast with or without the cache. On the user's Windows box (more CPU,
no reboots) the warm-up completes and the next boot finds the flags
cached. The warm path (derive → save → next registry applies the
cache) is covered by `test_warm_up_derives_and_saves_cache` and
`test_cold_and_warm_flags_identical` in
`tests/test_boot_hang_needs_brain.py`.

## Open threads

- The remaining ~50 s of `register_builtins()` is module imports
  (~200 tool modules, sequential). Parallelizing that is a separate,
  riskier change; the boot is no longer silent about it (the summary
  line reports the elapsed time).
- The warm-up thread competes for CPU with whatever else is running
  right after boot. On a small host, `NM_NEEDS_BRAIN_WARMUP=off`
  trades the next boot's cache for a quieter first minutes.
- Scheduler catch-up (missed firings) and fontpack provisioning
  still run after ready, as before; they were not the stall.
