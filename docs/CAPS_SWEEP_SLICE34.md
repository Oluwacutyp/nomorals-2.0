# Caps sweep, slice 34 — config-only cap keys + autoscale tick + parity streaming (round 12)

Branch `feat/games-classes-improve-slice34`, worktree
`~/workspace/nomorals-2.0-gc-s34`, base `4657173` on
`feat/games-classes-improve-slice33` (slices 1–33). Commit on the
branch only; do not merge to main; do not push yet.

## Worktree incident

The worktree initially appeared with 7,750 status entries, mostly
thousands of deleted files, consistent with an interrupted
checkout; the parent's `git worktree add` was still running
(`git status` at 50% CPU, `index.lock` held). After it finished,
`git status --short` reported 0 entries at HEAD `4657173`, branch
`feat/games-classes-improve-slice34`, working tree clean, before
edits. `df /tmp` was 1% used (60 KB of 512 MB) at slice start.
All test runs used `TMPDIR=~/workspace/cap-sweep-scratch/s34/tmp`
(workspace disk) and
`PYTHONPATH=/home/hatch/.local/lib/python3.12/site-packages`
(pytest lives in the `~/.local` install, not system Python).

Note for the coordinator: origin/main has moved (slices 1–30
merged at `a679560`, later merges reportedly reaching `8fbf9f6`);
slices 31–33 are not in main. This slice keeps the assigned base
`4657173` unchanged; no rebase, no merge of main.

## Census

Live re-measurement before edits (isolated `NM_HOME`,
`python3 -m nomorals core caps --json`, exit 0):

* Registry caps: **994** (unlimited 256, protective 279, areas
  96), `unavailable: []` — matching slice 33's after-state.
* None of the five config-only keys was registered (live probe:
  count 994, no matches).
* The five keys were each probed live at their enforcement point
  (probe script
  `~/workspace/cap-sweep-scratch/s34/probe_keys.py`, output
  `probe_keys_out.txt`): default, env override, and the 0
  contract. Verdict: **3 convert, 2 exclude with evidence**
  (below).

## Conversions (3 new registry keys)

All three follow the slice-33 parties pattern: the knob is
registered with its honest default, and the enforcement point
re-reads the env at call/construction time when the knob is set,
so it takes effect without a restart; when unset, the settings
value (config file or default) applies. An explicit argument
still wins where one exists.

### Agents (2)

* `NM_DELEGATION_MAX_WORKERS` — 0, area `agents`.
  `agents/delegation_manager.py`: new module constant
  `DELEGATION_MAX_WORKERS = register_cap(...)` plus a live
  resolver `delegation_max_workers(context)` (env wins when set,
  else settings `delegation.max_workers`, else 0). `__init__`
  resolves through it when no explicit `max_workers` is given.
  Enforcement: 0 → `_UnboundedExecutor` (one thread per submitted
  run, no queueing cap); positive → bounded `ThreadPoolExecutor`.
  Probed: settings default 0, env 3 → 3, manager at 0 uses the
  unbounded executor, at 2 the bounded pool.
* `NM_NEWS_CATCHUP_MAX` — 10, area `agents`, protective.
  `agents/news.py`: new module constant `NEWS_CATCHUP_MAX =
  register_cap(...)`; `catchup_max()` re-reads the env knob at
  call time when set (else the settings value via
  `_news_setting`, falling back to the slice-27 registered
  default `NM_AGENTS_NEWS_CATCHUP_MAX_DEFAULT`). Slice 27 had
  already made 0 mean unlimited (`take()` honours 0); this slice
  makes the user-facing knob live. Probed: settings default 10,
  env 2 → 2, env 0 → 0, and `pick_catchup` shows 2 of 5 at cap
  2, all 5 at cap 0.

### Social (1)

* `NM_CHAT_MEDIA_MAX_MB` — 20.0, area `social`, protective.
  `social/chat/telegram.py`: new module constant
  `CHAT_MEDIA_MAX_MB = register_cap(...)` plus a live resolver
  `media_max_mb_live(fallback)` (env wins when set, else the
  adapter's configured value). The four `media_download_allowed`
  call sites now pass `media_max_mb_live(self.media_max_mb)`.
  Enforcement is the truthiness-guarded gate
  (`media_max_mb > 0 and doc_size > media_max_mb * MiB`). The
  registry default is 20.0, the `ChatSettings.media_max_mb`
  default — the env knob's default. Note the 25.0
  direct-construction defaults on `TelegramBotAdapter` /
  `TwoBotConfig`, which predate the settings path and are not the
  env knob; they survive as the fallback when env is unset.
  Probed: 21 MiB refused at cap 20, admitted at 19; 500 MiB
  admitted at cap 0.

## Exclusions (2, with evidence)

* `NM_MAX_SUBAGENTS` — 0 does NOT mean unlimited. The executor
  derives the bound when 0: `self.max_in_flight =
  max_in_flight or max(self.threads, self.processes) * 2`
  (`agents/runtime.py:233`). Probed: `HybridExecutor(threads=8,
  processes=0, max_in_flight=0)` ends up bounded at 16, not
  unlimited. No single honest default either: settings say 64,
  the executor's own fallback is the derived value. Not
  registered; the exclusion is pinned by test.
* `NM_NET_MAX_PROBE_PORTS` — 0 means deny-all, not unlimited.
  `tools/network.py:522-532`: `if len(port_list) > max_ports:
  raise ToolError("too many ports ...")`, so at 0 any non-empty
  port list is refused. Probed via a fake tool registry: 1 port
  at max_ports 0 → `ToolError: too many ports (1 > 0)`; the same
  scan runs at 100. Also two defaults: settings 100 vs the
  no-settings fallback 1024. Not registered; the exclusion is
  pinned by test.

## Autoscale tick (slice 30 tested only the resolvers)

`workspace/workspace.py:autoscale_tick()` is now unit-tested with
a white-box harness (IDLE vcpus, no threads started; `_busy_ema`
and queue depth driven directly; scale clock pre-expired).
Harness trap found while testing: spawned vcpus auto-start their
worker threads (`VirtualCPU.__init__` defaults `auto_start=True`),
and a live thread wakes every 0.5 s and executes whatever sits in
`_queue` — direct appends were consumed mid-test (non-
deterministic pressure: 50% / 75% / 83% across runs; vcpus driven
to `error`), which failed the step-0 test only under the full
suite's load. The harness now `pause()`s every vcpu after marking
it IDLE (paused cores still count as alive for the fleet
averages, never steal, never pop), and the dummy queue entries
are distinct `object()` sentinels, not one shared `None`
(`steal_from()` dedups by `id(entry[2])`, so a shared payload
would make one steal wipe the whole queue). The step test then
passed 5/5 repeated runs with slice 30 loaded.
Covered: disabled autoscale returns ""; the interval gate holds
a second hot decision; a hot fleet (busy 0.95) scales up +1 and
logs the decision; the first hot tick only arms the timer; the
step-0 whole-jump rule (desired +3: default step 2 allows +2,
step 0 takes all 3) vs the default step; idle scale-down (default
step 1, step 0 shrinks to `min_vcpus`); the deadband (busy 0.5
changes nothing, arms neither timer); envelope edges (hot at
`max_vcpus`, idle at `min_vcpus`); the aggressive memory posture
(busy 0.8 scales under the default posture, not under aggressive
— up line 0.85).

## Parity streaming (slice 30 tested only the non-streaming path)

`storage/parity.py:check_document_parity_streaming()` is now
tested with a fake paged cursor (`find()` honouring `after_id` +
`limit`). Covered: agreement with the non-streaming comparator
(same counts, byte-identical checksums, same divergent-id lists
— a1..a3 differ, a6/a7/a8 only in a); paging across boundaries
(7 docs a side, page=2, exact counts, `truncated=False`, 4 page
fetches per side); `max_reported` caps the divergent-id lists
and 0 lists all of them; `limit=0` on the plain entry point
routes to streaming (exact, never truncated) while `limit=2`
truncates; an out-of-order store raises `ValueError` (the seam
contract); two empty collections agree exactly.

## Wiring

* `CAP_OWNER_MODULES` (`nomorals/tools/core_surfaces.py`):
  317 → **319** modules. Added 2:
  `nomorals.agents.delegation_manager`,
  `nomorals.social.chat.telegram`. Already present (not
  re-added): `nomorals.agents.news`.
* `_ENV_MAP` (`nomorals/core/config.py`): unchanged — all three
  keys were already mapped as settings paths
  (`delegation.max_workers`, `news.catchup_max`,
  `chat.media_max_mb`); they stay settings paths, not `direct:`
  entries, so settings resolution is unchanged.
* Slice-19 guard stays green: every `register_cap` /
  `_register_cap` call-site module is in `CAP_OWNER_MODULES`.

## Tests

New: `tests/test_caps_slice34.py` (32 tests), covering

* registry totals (997 / 257 / 281 / 96 areas) and the full
  `EXPECTED_AREAS` dict (agents 133 → 135, social 60 → 61);
* all 3 specs with default / area / protective / owning module;
* `_ENV_MAP` membership for all 3 keys, settings-path form;
* owner-module coverage for every spec module;
* `cap_value` default / override / `0` for every knob;
* fresh-interpreter subprocess probes for the three bound
  constants (env `default+1` → `default+1`, env `0` → 0);
* resolver tests for delegation workers (env wins / settings
  fallback / explicit wins / executor type follows), news
  catch-up (live env + settings fallback; `pick_catchup` binds
  at 2 and lifts at 0 in one process), chat media (live resolver
  + pure gate + a real `_inbound_media` call site with a stubbed
  API: env 5 refuses a 21 MiB photo, env 0 admits it, env unset
  leaves the adapter's 25 MiB cap);
* exclusions-not-registered (max subagents, net probe ports)
  plus the behavioural evidence for each (derived 16, deny-all
  ToolError);
* autoscale-tick behaviour (9 tests) and parity-streaming
  behaviour (6 tests) as above.

Totals pins in the 16 prior cap test files
(`test_caps_slice13.py`, `test_caps_slice19.py`–
`test_caps_slice33.py`) were updated by the slice-34 updater
script (`~/workspace/cap-sweep-scratch/s34/update_totals.py`):
count 994 → **997**, unlimited 256 → **257**, protective 279 →
**281**, agents 133 → 135, social 60 → 61, slice-19 display pins
`+954 more` → `+957 more`, `+992 more` → `+995 more`, `caps:
994` → `caps: 997`, `NM_` count 994 → 997. 84 replacements,
no stale pins left.

Results:

* Cap suites before edits (clean tree, slices 6/13/19–33):
  **534 passed, 0 failed** (slice-33 figure; the re-run's
  tail-only output showed exit 0 with all dots).
* New slice-34 tests alone: **32 passed, 0 failed.**
* Cap suites after edits (slices 6/13/19–34): **566 passed, 0
  failed** (534 + 32 new). One intermediate run failed a single
  test (`test_autoscale_tick_scale_up_step_zero_takes_whole_jump`)
  — the vcpu-thread race above; after the pause-harness fix it
  passed 5/5 repeated runs with slice 30 loaded and the full
  suites went green.
* Focused batch before edits (18 files touching the converted
  areas): **273 passed, 9 failed** (pre-existing failures —
  `test_env_knobs_map` (autonomy knob resolves 0, not 2),
  news_pass8 notifier/ledger ×2, news-failures store/ledger
  ×4, watchers CLI subprocess timeouts ×2; exact list in
  `~/workspace/cap-sweep-scratch/s34/focused_before.txt`).
* Focused batch after edits (same 18 files): **273 passed, 9
  failed** — the FAILED-id set is identical to the baseline
  (9 = 9, no new failures, none fixed). The failures are
  pre-existing and untouched by this slice.

Scans after edits: not re-run (no scan literal was converted;
the registry-only changes cannot move the scan counts).

## Boot probe

Isolated `NM_HOME=~/workspace/cap-sweep-scratch/s34/nm_home_boot`:

* `python3 -m nomorals core caps --json` — exit 0, `ok: true`,
  count **997**, unlimited **257**, protective **281**, areas
  **96**, `unavailable: []`.
* `python3 -m nomorals --help` — exit 0, full usage printed.
* The usual mock-provider warning is present (no
  `NM_LLM_PROVIDER` configured in this cell — Devon runs on the
  scripted mock provider). "Devon: ready" was not observed
  and is not claimed; the probe above is the caps view only.

## Leftovers for later slices

* The 187 scan constants remain as seams/exclusions; do not
  re-convert them without new evidence (slice 33).
* `NM_MAX_SUBAGENTS` and `NM_NET_MAX_PROBE_PORTS` remain
  unregistered for the evidence above. Fixing them would mean
  changing the 0 semantics, not registering them: the executor
  would need an explicit unlimited sentinel distinct from 0, and
  the port scan would need 0 to mean "no port-count check" — both
  are behaviour changes for a later slice to propose, not
  registry work.
* The 25.0 direct-construction defaults on `TelegramBotAdapter` /
  `TwoBotConfig` still differ from the 20.0 settings default for
  `NM_CHAT_MEDIA_MAX_MB`; unifying them is a later-slice
  decision (the live resolver preserves each path's value when
  env is unset, so nothing is silently changed by this slice).
* Any live-box verification still owed from prior slices
  remains owed; this slice does not claim user-box proof.
