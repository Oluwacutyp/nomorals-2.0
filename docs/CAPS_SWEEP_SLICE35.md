# Caps sweep, slice 35 — the two unconvertible keys + media default unification (round 13)

Branch `feat/games-classes-improve-slice35`, worktree
`~/workspace/nomorals-2.0-gc-s35`, base `1aaa095` on
`feat/games-classes-improve-slice34` (slices 1–34). Commit on the
branch only; do not merge to main; do not push yet.

## Worktree incident

Same as slice 34: the worktree arrived with thousands of deleted
files (an interrupted checkout); `git checkout -- .` restored it
and `git status` reported a clean tree at HEAD `1aaa095`,
branch `feat/games-classes-improve-slice35`, before edits.
`df /tmp` was 0% used (512 MB tmpfs) at slice start. All test
runs used `TMPDIR=~/workspace/cap-sweep-scratch/s35/tmp`
(workspace disk) and
`PYTHONPATH=/home/hatch/.local/lib/python3.12/site-packages`
(pytest lives in the `~/.local` install, not system Python).

Note for the coordinator: origin/main has moved (slices 1–31
merged; slices 32–34 are not in main). This slice keeps the
assigned base `1aaa095` unchanged; no rebase, no merge of main.

## Census

Live re-measurement before edits (isolated `NM_HOME`,
`python3 -m nomorals core caps --json`, exit 0):

* Registry caps: **997** (unlimited 257, protective 281, areas
  96) — matching slice 34's after-state.
* Neither `NM_MAX_SUBAGENTS` nor `NM_NET_MAX_PROBE_PORTS` was
  registered (live probe: only `_ENV_MAP` entries).
* Both keys were re-probed live at their enforcement points
  (probe script `~/workspace/cap-sweep-scratch/s35/probe_keys.py`):
  `HybridExecutor(threads=8, processes=0, max_in_flight=0)` ends
  up bounded at 16; a single-port scan at cap 0 raises
  `ToolError: too many ports (1 > 0)`; `TelegramBotAdapter` /
  `TwoBotConfig` default `media_max_mb` is 25.0 while
  `TelegramAdapter` (userbot), `ChatSettings.media_max_mb`, and
  the registry default are all 20.0. Slice 34's evidence
  reproduced exactly.

## Conversions (2 new registry keys — behaviour changes, not registry-only)

Both follow the slice-33/34 pattern: the knob is registered
with its honest default, and a live resolver re-reads the env
at call/construction time when set, so it takes effect without
a restart; when unset, the settings value (config file or
default) applies. An explicit argument still wins where one
exists.

### Agents (1)

* `NM_MAX_SUBAGENTS` — 64, area `agents`, protective.
  `agents/runtime.py`: new module constant `MAX_SUBAGENTS =
  register_cap(...)` plus a live resolver
  `max_subagents_live(fallback)` (env wins when set, else the
  fallback). The constructor signature changed from
  `max_in_flight: int = 0` to `max_in_flight: int | None = None`:
  **None = derive** `max(threads, processes) * 2` (the old 0
  behaviour, now only when unset), **0 = unlimited** (every
  ready task dispatches at once), **positive = bound**,
  negative clamps to 0. The run loop computes `ready =
  graph.ready()` once and dispatches `len(ready)` tasks at 0
  instead of a negative slot count that dispatched nothing.
  `agents/context.py` now builds the executor through
  `max_subagents_live(settings.concurrency.max_subagents)`, so
  the env knob is live at construction time. The settings
  validator already said 0 = unlimited
  (`core/config.py:4211-4212`); the executor was the part that
  disagreed, and it no longer does. Proved live
  (`prove_slice35.py`): 40 x 0.05 s tasks at cap 0 finish in
  0.26 s (serial 2.00 s); the same at cap 1 takes 0.24 s
  (serial 0.20 s) — the bound still binds; unset still derives
  16; env 0 → live 0, env 3 → 3, unset → settings fallback 64.

### Tools (1)

* `NM_NET_MAX_PROBE_PORTS` — 100, area `tools`, protective.
  `tools/network.py`: new module constant
  `NET_MAX_PROBE_PORTS = register_cap(...)` plus a live
  resolver `max_probe_ports_live(net)` (env wins when set,
  else settings, else the 1024 no-settings fallback). The
  `port_scan` guard is now `if max_ports > 0 and len(port_list)
  > max_ports` — **0 = no port-count check** (was deny-all).
  The 1024 fallback survives for the no-settings case only;
  it is not the knob. Proved live: a single-port scan passes
  at 0 (was `ToolError: too many ports (1 > 0)`), a 3-port
  scan passes at 0, a 150-port scan passes at env 0 (over the
  settings default 100), and 3 ports at cap 2 still refuse.

## Media default unification (decision)

**20.0 wins everywhere.** `TelegramBotAdapter` and
`TwoBotConfig` carried 25.0 direct-construction defaults that
predated the settings path; `TelegramAdapter` (userbot), the
settings default (`ChatSettings.media_max_mb`), and the
registry default (`NM_CHAT_MEDIA_MAX_MB`, slice 34) all say
20.0. The 25.0 had no separate rationale — it was the older
number, not a different policy — so the settings value wins:
both 25.0 defaults are now 20.0 (`social/chat/telegram.py`,
`social/chat/two_bots.py`), with a comment at each site naming
the decision. An explicit `media_max_mb=25.0` argument still
wins on both classes, and `TwoBotConfig.from_settings` still
reads the settings value. Nothing else in the repo depended on
25.0 (only the slice-34 doc and its comments mention it, as
history).

## Wiring

* `CAP_OWNER_MODULES` (`nomorals/tools/core_surfaces.py`):
  319 → **321** modules. Added 2:
  `nomorals.agents.runtime`, `nomorals.tools.network`.
* `_ENV_MAP` (`nomorals/core/config.py`): unchanged — both keys
  were already mapped as settings paths
  (`concurrency.max_subagents`, `net.max_probe_ports`); they
  stay settings paths, not `direct:` entries, so settings
  resolution is unchanged.
* Slice-19 guard stays green: every `register_cap` /
  `_register_cap` call-site module is in `CAP_OWNER_MODULES`.
* The slice-34 test file's exclusion section was updated, not
  deleted: the two exclusion tests now assert the new behaviour
  at the exact points the old tests pinned (0 = unlimited, 0 =
  no port-count check), and the header notes both keys as
  converted in slice 35. The media test there still passes an
  explicit 25.0 and is unchanged.

## Tests

New: `tests/test_caps_slice35.py` (18 tests), covering

* registry totals (999 / 257 / 283 / 96 areas) and the full
  `EXPECTED_AREAS` dict (agents 135 → 136, tools 43 → 44);
* both specs with default / area / protective / owning module;
* `_ENV_MAP` membership for both keys, settings-path form;
* owner-module coverage for every spec module;
* `cap_value` default / override / `0` for every knob;
* fresh-interpreter subprocess probes for the two bound
  constants (env `default+1` → `default+1`, env `0` → 0);
* executor semantics (None derives 16, 0 is unlimited, 64
  binds, negative clamps to 0), the unlimited live run (40
  tasks, 0.26 s vs 2.0 s serial), the bound-1 live run
  (~serial), the live resolver, and the context wiring (env 0
  → executor 0, env unset → executor 64);
* probe-ports resolver (env / settings / no-settings 1024),
  single- and 3-port scans at 0, the bound still refusing at
  2, and a 150-port scan at env 0;
* media unification (all three defaults 20.0; explicit 25.0
  still wins; `from_settings` still reads the settings value).

Totals pins in the 17 prior cap test files
(`test_caps_slice13.py`, `test_caps_slice19.py`–
`test_caps_slice34.py`) were updated by the slice-35 updater
script (`~/workspace/cap-sweep-scratch/s35/update_totals.py`):
count 997 → **999**, protective 281 → **283**, agents 135 →
136, tools 43 → 44, slice-19 display pins `+957 more` →
`+959 more`, `+995 more` → `+997 more`, `caps: 997` →
`caps: 999`, `NM_` count 997 → 999. 72 replacements, no stale
pins left. Unlimited 257 is unchanged (both new defaults are
finite).

Results:

* Cap suites before edits (clean tree, slices 6/13/19–34):
  **566 passed, 0 failed** (slice-34 figure, re-run: 566 dots,
  exit 0).
* New slice-35 tests alone: **18 passed, 0 failed.**
* Cap suites after edits (slices 6/13/19–35): **584 passed, 0
  failed** (566 + 18 new).
* Focused batch before edits (test_agents, test_two_bots,
  test_schedincident_fixes): **90 passed, 3 failed**
  (pre-existing failures in test_schedincident_fixes.py —
  hanging-tool-call wording, failure-alert stamp count,
  help-answered-once; exact list in
  `~/workspace/cap-sweep-scratch/s35/focused_before.txt`).
* Focused batch after edits (same 3 files): **90 passed, 3
  failed** on the third run — the FAILED-id set is identical
  to the baseline (3 = 3, no new failures, none fixed). Two
  earlier after-edits runs showed a fourth failure,
  `ExecutorTests::test_wall_time_speedup_at_defaults` (wall
  2.94 s vs 75%-of-serial 2.85 s): investigated, not a
  regression. The probe runs `HybridExecutor()` at defaults,
  and the default path is bit-identical before/after (None
  derives exactly as the old 0 did; the positive-bound loop
  is unchanged). Direct probe runs on the new tree gave
  wall/serial ratios 0.78 / 0.63 / 0.50 — straddling the 0.75
  bar on this 1.5-shared-CPU cell — the test passed alone on
  the new tree, passed on a clean-checkout base worktree at
  `1aaa095` (90 passed, 3 failed, same trio), and passed on
  the third after-edits run. It is the load flakiness the
  test's own comment documents (ratio drifts 0.60 → 0.76
  under contention). The failures are pre-existing and
  untouched by this slice.

Scans after edits: not re-run (no scan literal was converted;
the registry-only changes cannot move the scan counts).

## Boot probe

Isolated `NM_HOME=~/workspace/cap-sweep-scratch/s35/nm_home_boot`:

* `python3 -m nomorals core caps --json` — exit 0, `ok: true`,
  count **999**, unlimited **257**, protective **283**, areas
  **96**, `unavailable: []`.
* `python3 -m nomorals --help` — exit 0, full usage printed.
* The usual mock-provider warning is present (no
  `NM_LLM_PROVIDER` configured in this cell — Devon runs on the
  scripted mock provider). "Devon: ready" was not observed
  and is not claimed; the probe above is the caps view only.

## Leftovers for later slices

* The 187 scan constants remain as seams/exclusions; do not
  re-convert them without new evidence (slice 33).
* No new exclusions were created by this slice: both slice-34
  exclusions are now converted, and the media-default split is
  resolved. The only surviving dual-default note is the
  no-settings 1024 fallback for `NM_NET_MAX_PROBE_PORTS`,
  which applies only when no settings object exists at all
  and is documented at the resolver.
* Any live-box verification still owed from prior slices
  remains owed; this slice does not claim user-box proof.
  On the user's box the checks are: `NM_MAX_SUBAGENTS=0`
  lets a wide fan-out run unbounded (and the default 64 still
  bounds it when unset), and a port scan with
  `NM_NET_MAX_PROBE_PORTS=0` runs instead of refusing.
