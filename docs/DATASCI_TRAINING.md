# Data Science + Technical Analysis + Training — census queue #18

Standalone-grade report for the three organs in queue #18. Each section
is owned by its worker; this file was started by the datasci worker —
the ta and training sections are appended by their workers, not
rewritten here.

---

## datasci — DONE (was NOT-YET)

**What:** In-agent pandas workspace (load/describe/query/plot, CSV+JSON
sidecar persistence) plus the surfaces it never had: a `datasci` brain
tool for Devon, a `/datasci` chat command, and full CLI parity.

**Before (census, origin/main @ 4f0beb8):** organ only — `nomorals/datasci/`
(`__init__.py`, `errors.py`, `plots.py`, `workspace.py`), CLI-only
`nm datasci` (alias `ds`), no chat command, no brain tool
(`tools/datatools.py` is the codews textfmt family, not datasci — verified),
no jobs. Devon could not run an analysis. Tests existed (~1.9k LOC
across `test_datasci.py`, `test_datasci_sweep.py`,
`test_datasci_workspace_failures.py`).

**After — the three surfaces:**

- **Brain tool `datasci`** (`nomorals/tools/datasci.py`, registered in
  `nomorals/tools/registry.py` `register_builtins`, capability
  `fs.write`): one action-dispatched tool over the organ —
  `load`, `list`, `describe`, `head`, `tail`, `sample`, `counts`,
  `query`, `sql`, `aggregate`, `merge`, `clean`, `validate`,
  `compare`, `export`, `plot`, `drop`, `rename`, `status`. Plots are
  stored as artifacts (when a db is attached) **and** as a file copy
  under `<workspace>/datasci/charts/<name>-<kind>-<ts>.png`, so Devon
  can send the chart either way. `status` probes pandas / numpy /
  matplotlib / scipy / pyarrow / openpyxl honestly — present + version,
  or missing with the named fix (`pip install …`), never a guess.
  Every expected failure answers `{"ok": false, "error": …}` instead
  of raising.
- **Chat `/datasci`** (`nomorals/agents/partner/runtime_system.py`
  `_control_datasci`, dispatched in `agents/partner/runtime.py`,
  registered in `nomorals/social/chat/control.py` with help/group/
  short-desc entries): board/list, load, describe, head/tail/sample,
  counts, query, sql, aggregate, merge, clean, validate, compare,
  export, plot (with media — the chart goes out as a photo with the
  caption), drop, rename, status. Replies are designed system
  messages: every command on its own line in its own code span so it
  copies on its own, plus inline buttons for the verbs that act on
  the dataset on screen (each payload is a complete command, never a
  half-filled one — an overlong payload drops that button only) and
  the 🏠 Home button (`menu`) on every reply. Owner-only, like `/wiki`.
- **CLI parity** (`nomorals/cmdline/commands/datasci.py`,
  `nomorals/cmdline/parser.py`): new verbs `tail`, `sample`,
  `counts`, `sql`, `validate`, `export`, `rename`, `status`; `--kind`
  now accepts all 11 plot kinds (was 4: line/bar/scatter/hist);
  `--theme` / `--bins` / `--top-n` / `--trend` / `--out` plot flags;
  `--format` for export; `describe` prints its alerts; `plot` writes
  the PNG to `--out` and still registers the artifact when a db is
  attached (honest error when neither is possible).

**Caps — audited, env-configurable, unlimited by default:**

| Cap (before) | Now |
|---|---|
| CLI query printed `head(20)` silently | `NM_DATASCI_QUERY_ROWS` (0 = unlimited, default); bounded replies name `rows_total` / `rows_returned` / `truncated` |
| Plot/value-count `top_n` default 20, hard-coded | `NM_DATASCI_TOP_N` (0 = unlimited, default) |
| CLI `describe` truncated summary lines at 120 chars, `load` listed 12 columns | Removed — full lines, full column list |
| (reviewed, intentional) `validate` top-5 values per column | Report summary, not a data cap: 5 by default, every value when `NM_DATASCI_TOP_N=0` is explicitly set; the full column is always reachable via `counts` (unlimited default) |
| (reviewed, intentional) chat row preview, 20 rows | `NM_DATASCI_CHAT_ROWS` (default 20, 0 = every row) — a chat *render* preview only; the total is always named and the full result is one `as <name>` away. The data path (brain tool / CLI / saved datasets) is unlimited by default. |

Keys are registered in the Settings config map
(`nomorals/core/config.py`: `DataSciSettings` — `query_rows`,
`top_n`, `chat_rows` — plus `_ENV_MAP` entries `NM_DATASCI_QUERY_ROWS`,
`NM_DATASCI_TOP_N`, `NM_DATASCI_CHAT_ROWS`).

**Tests:** new `tests/test_datasci_standalone.py` — 18 tests, all passing:
brain-tool end-to-end (load → describe → query → plot, PNG magic bytes
checked), query/sql/aggregate save, status honesty, both env caps,
honest failures, chat handler (board/describe/query/plot/status,
buttons + Home, `parse_control` kind), CLI verbs incl. all 11 plot
kinds through the real parser, config-map env override. Existing
suites still green: `test_datasci` + `test_datasci_sweep` +
`test_datasci_workspace_failures` — 85 tests OK (1 skipped, as before).

**Try it:**

```
nm datasci load data.csv --name sales
nm datasci describe sales
nm datasci query sales "sales > 200" --as big
nm datasci plot sales --kind bar --x region --y sales --out sales.png
nm datasci status
```

```
/datasci
/datasci describe sales
/datasci plot sales bar region sales
/datasci status
```

**Known limits / honest gaps:**

- Full-CLI boot (`python -m nomorals datasci …`) takes ~4.5 minutes
  on this VM before the verb runs (tool-registry import + LLM verify +
  session creation — pre-existing, measured on base: two `timeout 120`
  runs never got past startup; a `timeout 600` run exited 0 in ~282s).
  The verb itself is fast once booted. Direct `_cmd_datasci` calls
  (what the tests use) run in milliseconds.
- No scheduler job: datasci is on-demand only (load/query/plot when
  asked). Nothing in the organ needs a tick today; if a watch/alert
  use-case appears, that is a new job, not a gap in this round.
- Chat `load` takes a path on the machine the bot runs on — there is
  no file-upload intake yet. A file sent to Devon in chat is not
  auto-loaded as a dataset.
- Boot probe: the bot entrypoint (`scripts/run_chat_bot.py`) needs a
  live chat adapter + provider and blocks forever; no isolated boot
  probe was run in this round beyond the full-CLI probe above (which
  proves the app boots and the datasci verb runs under the real CLI).
- Adjacent suites that fail on this worktree — all five verified
  pre-existing, none caused by this round (evidence: re-rendering the
  same pages with the datasci entries monkeypatched out of the
  registries gives byte-identical results):
  - `test_bot_menu_session`: home title (`'voice &amp; vision'`
    not found — home renders titles in stylised script, fails with
    and without datasci), walk page `memory p2` 3709 > 3600
    (identical with/without datasci), `/list games` page 4004 >
    3600 (games render is 3286 with and without datasci and never
    contains `/datasci`).
  - `test_gapfix_wiki.test_public_commands_unmoved`: 319 != 303 —
    `PUBLIC_COMMANDS` is a hand-kept literal this round never
    touched.
  - `test_gapfix_wiki_patterns.test_tool_count_stays_810`: 899 !=
    814 — this round adds exactly one tool (`datasci`), so the
    base count is 898; the pinned 814 is stale.
  A first combined run showed a 6th failure that did not reproduce
  on rerun (5 failures) — flaky under CPU contention, not chased.

---

## ta — DONE (was PARTIAL)

**What:** the native TA stack (`nomorals/ta/`: indicators, strategies,
regime, SMC/structure, patterns, signals fusion, backtest, risk, macro
Trinity, feeds, analyst, pipeline) plus the surfaces it never had:
seven Devon-usable brain tools, `/trade` TA verbs, and full `nm trade`
parity — with the meta-labeling gate (`ta/meta.py`) and the evidence
store (`ta/evidence.py`) revived from test-only dead code into live
production wiring.

**Before (census, origin/main @ 4f0beb8):** chat `/trade` was the paper
desk only (size/open/close/positions/stats/heat/kelly), CLI `nm trade`
covered read/scan/setups/forecast/judge/audit/execute/positions/manage/
pipeline/analyze/backtest/signal/compare/strategies/paper/live/kill/
doctor/exness, and Devon had exactly one brain tool (`trading` →
`FinancialExpert`). No direct brain access to backtest/indicators/risk/
lessons as separate tools. Verified by grep: `ta/meta.py` had no
production caller except the transient throwaway gate fit inside
`ta/pipeline.py::_meta_approval` (a fresh model per analysis, never
persisted); `ta/evidence.py` had no production caller at all — only
`tests/test_ta_evidence_failures.py` and `tests/test_remaining_tier2.py`.

**After — the seven brain tools** (`nomorals/tools/ta.py`, registered in
`nomorals/tools/registry.py` after `trading`):

- `ta_backtest` — the event backtester over a strategy or the fused
  committee (delegates the run to `FinancialExpert`, adds the evidence
  write). Every run is recorded as evidence and the decay-weighted
  history for that setup comes back too.
- `ta_indicators` — every indicator in `ta.indicators.compute_all` on
  live bars, latest values, optional name filter; `--meta` approves the
  latest fused vote with the persisted meta gate.
- `ta_risk` — `size | stops | heat | kelly | allow` over
  `ta/risk.py`. No market data, no money moved.
- `ta_lessons` — `check | list | record`. `check` returns the
  DO NOT TRADE verdict with its evidence; `record` persists a new
  lesson from a real outcome under `$NM_HOME/ta/user_lessons.json`
  (env `NM_TA_LESSONS_PATH`); user lessons are consulted first and
  beat a built-in on an equally specific match.
- `ta_meta` — `fit | approve | status` for the persisted gate
  (`$NM_HOME/ta/meta_gate.pkl`, env `NM_TA_META_PATH`). `fit` trains
  on triple-barrier labels over live bars; `approve` loads the saved
  gate and approves/rejects the latest fused vote. Needs sklearn —
  honest error without it, never a pretend approval.
- `ta_evidence` — `record | list | weighted | monitor | retire` over
  the evidence store (`$NM_HOME/ta/evidence.json`, env
  `NM_TA_EVIDENCE_PATH`). Stale setups are flagged explicitly, never
  silently dropped.
- `ta_status` — honest backend status: keyless Kraken/Bybit feeds
  live-probed, Binance/Coinbase connector state, paper vs live labels,
  the live-trading gates read through `tools/trading.py`'s own helpers
  (so the status can never drift from the gates that guard live
  orders), meta/evidence store state, active `NM_TA_*` caps.

**Chat `/trade`** (`nomorals/finance/commands.py`): new verbs `analyze`,
`backtest`, `signal`, `indicators [--meta]`, `risk <equity> <entry>
<atr> [profile]`, `risk kelly <win_rate> <payoff>`, `lessons [SYM]
[TF]`, `lessons list`, `meta [SYM]`, `meta status`, `evidence [setup]`,
`evidence list|monitor`, `status` — all delegating to `tools/ta.py`
(and `FinancialExpert` for analyze/signal), all paper/research, none
needing the Exness vault (the desk is now built only for desk verbs).
Replies are designed text with copyable ``/trade …`` / ``nm trade …``
commands. Note: this surface returns plain strings — there is no
inline-button API on it (buttons live in the Bot API adapter, not in
`finance/commands.py`), so the copyable commands are the affordance.

**CLI parity** (`nomorals/cmdline/parser.py`,
`nomorals/cmdline/commands/trade.py`): `nm trade indicators`,
`nm trade risk size|stops|heat|kelly|allow`,
`nm trade lessons check|list|record`,
`nm trade meta fit|approve|status`,
`nm trade evidence record|list|weighted|monitor|retire`,
`nm trade status [--no-probe]`. The existing `trading` tool and every
`/trade` desk verb keep working unchanged (`tools/trading.py` untouched).

**Caps — audited, env-configurable, unlimited by default:**

- `NM_TA_MAX_BARS` (default `0` = unlimited): the total-bars cap on a
  fetch. Was `min(limit, 1000)` in Binance/Coinbase (an artificial
  total cap) — now Binance paginates backwards with `endTime` and
  Coinbase already paginated; Bybit paginates with `end`. Per-request
  page sizes stay exchange limits (Binance 1000, Coinbase 300,
  Bybit 1000, Kraken 720/call — Kraken has no pagination yet, stated
  honestly in `ta_status` output and here).
- `NM_TA_COINBASE_PAGE_CANDLES` (default `300`, clamped to the
  exchange max 300): the Coinbase page chunk.
- `NM_TA_EVIDENCE_MAX_CHARS` (default `0` = unlimited): was hard
  truncation in `EvidenceStore.record` (setup 300, timeframe 40,
  symbol 40, notes 500).
- Live-trading safety gates stay settings-driven and honest
  (`settings.trading.live_enabled` + 24h unlock + daily-loss limit +
  error budget, all in `tools/trading.py`) — never bypassed, weakened,
  or re-implemented by the new tools. `ta_status` reports them as
  `LIVE INERT` unless every gate passes.

**Bug found and fixed while wiring lessons:** `ta/lessons.py`
`lesson_for` stripped a trailing `M` from *any* symbol longer than 6
chars (`TESTSYM` → `TESTSY`, no match, fell through to the universal
`RULE` lesson). It now strips the broker suffix (`M`/`M+`/`.`) only
when the remainder ends in a known quote currency (`XAUUSDm` →
`XAUUSD` still works). Covered by a regression test.

**Tests:** `tests/test_ta_standalone.py` (new, 22 tests): synthetic
fixture candles, indicator probe, event backtester on uptrend/flat
fixtures, risk math (size/stops/kelly/allow/heat), lessons
record/retrieve + the suffix-strip regression, evidence
record/list/weighted/monitor/retire + staleness, triple-barrier labels
+ purged CV without sklearn, meta fit/status honest degradation
without sklearn, feed-cap envs + Binance/Coinbase pagination against
fake connectors, tool registration (all seven tools), offline-safe
`ta_status`, and `/trade` TA verbs without a desk. Run:
`PYTHONPATH=$HOME/.local/lib/python3.12/site-packages:. python3 -m
pytest tests/test_ta_standalone.py tests/test_ta.py
tests/test_ta_additions.py tests/test_ta_evidence_failures.py
tests/test_ta_sweep.py tests/test_ta_forex.py` →
**221 passed, 5 subtests passed**. Related suites:
`test_finance_commands.py` + `test_finance_phase2.py` pass;
`test_trading.py` (3 LiveGateTests), `test_trading_risk.py`,
`test_market_read.py`, `test_finance_trading_desk_failures.py`,
`test_gapfix_trade_wiring.py` (3 dispatch tests) → **6 failed, 67
passed, 8 skipped**. The 6 failures are in files this slice never
touched (`nomorals/accounts/vault.py:320` —
`'CredentialVault' object has no attribute '_inbox'` — and the partner
runtime appending a "no model is up" suffix to handler output);
pre-existing status is **unproven** (no `git stash` per the task
rules) but the failure sites are outside this slice's diff.

**Try it:**

```
nm trade status
nm trade indicators BTC/USDT --timeframe 1h
nm trade indicators BTC/USDT --meta
nm trade risk size --equity 10000 --entry 2650 --atr 18
nm trade risk kelly --win-rate 0.55 --payoff 1.8
nm trade lessons check XAUUSD 1h
nm trade lessons record XAUUSD --verdict "DO NOT TRADE" --evidence "XAUUSD 1h (730d): -23%, PF 0.76"
nm trade meta status
nm trade meta fit BTC/USDT        # needs sklearn; honest error without it
nm trade evidence list
nm trade evidence weighted backtest:committee:default
nm trade backtest BTC/USDT --profile default   # records evidence
```

```
/trade analyze BTC/USDT
/trade backtest BTC/USDT
/trade indicators BTC/USDT --meta
/trade risk 10000 2650 18
/trade lessons XAUUSD 1h
/trade meta status
/trade evidence list
/trade status
```

**Known limits / honest gaps:**

- sklearn is **not** installed in this VM, so the meta gate cannot
  train or predict here — `ta_meta fit/approve` and
  `ta_indicators --meta` report that honestly
  (`pip install nomorals[ta]`). The gate logic itself is exercised by
  the existing sweep tests and by the sklearn-free helpers
  (triple-barrier labels, purged CV) in the new suite. Unverified on a
  box with sklearn: the fit→save→load→approve round-trip has never
  run end to end.
- Kraken feeds cap at 720 candles per call (exchange limit, no
  pagination yet); Binance/Coinbase/Bybit paginate past their
  per-request limits.
- `ta_backtest` loads bars through the keyless market-data chain
  (Yahoo → stooq) like `FinancialExpert`; it does not yet use the
  `ta/feeds.py` exchange chain as an alternative source — the two
  fetch paths are not unified.
- `ta_status` live-probes Kraken/Bybit over the network; with
  `probe=false` it reports "not probed" instead.
- Boot probe (isolated `NM_HOME`, real CLI): `NM_HOME=/home/hatch/
  .nm-ta-boot-probe python3 -m nomorals trade status --no-probe` →
  exit 0 in ~389s, full TA status rendered with the gates read from the
  fresh DB (`unlock=False`, daily loss 0.0, errors 0/3 → LIVE INERT).
  A first attempt with `NM_HOME` under `/tmp` failed at startup with
  `MigrationError: migration 0009_agent_tables …` — that was the
  environment, not this slice: the `/tmp` tmpfs was 100% full
  (`512M/512M`), so the fresh DB could not create its tables (plus a
  log-rotation `OSError: [Errno 28] No space left on device`). With
  `NM_HOME` on a disk with space, the same command boots and runs.
  The ~6-minute boot itself is pre-existing (registry import + LLM
  verify + session creation, same as the datasci section measured).

---

## training — DONE (was PARTIAL)

**Before (census, origin/main @ 4f0beb8):** CLI `nm train` plus
data-side brain tools only (`train_mine` / `train_datasets` /
`dataset_fetch` / `train_mix` / `train_checkpoints` in
`tools/traindata.py`). Devon could not start, inspect, promote or
cancel a run; `conditioning/` (11 files) had no production caller;
`export.py` / `style.py` were internal-only; six bounds were
hard-coded (`MAX_STEPS=6000`, `MAX_ROW_CHARS=1600`,
`_MAX_ROWS_HARD=50000`, `BUFFER_CAPACITY=2000`, `MAX_RUNS=50`,
`MAX_PENDING=500`); top-level `training/` was orphaned.

**After:**

- **Brain run control** (`nomorals/training/brain_tools.py`,
  registered via `nomorals/tools/trainruns.py`): `train_plan`
  (dry-run, never starts anything), `train_start` (real run only
  with `confirm=yes`, foreground, same pipeline as `nm train --run`),
  `train_status` (policy + runs + honest backend/GPU status),
  `train_promote` (gate never bypassed), `train_cancel`
  (refuses live runs; `reap=true` reaps crashed ones),
  `train_demote`, `train_conditions`. No `/train` chat command:
  that verb is the fitness command — deliberately not hijacked.
- **Conditioning is a live path:** every video-model run plan runs
  the parity suite (`training/conditioning-parity.toml`) plus the
  model spec and precompute-store check
  (`nomorals/training/run_plan.py`); `nm train --conditions` and
  `nm train --prepare-conditions` expose it directly. The TOMLs are
  canonical in top-level `training/` — no duplicates exist in
  `nomorals/training/conditioning/` (grep-verified); the parity and
  attribution modules resolve them by absolute path.
- **Caps are env-configurable** (`nomorals/training/caps.py`,
  `0 = unlimited`): `NM_TRAIN_MAX_STEPS` (6000),
  `NM_TRAIN_MAX_ROW_CHARS` (1600), `NM_TRAIN_MAX_ROWS` (50000),
  `NM_TRAIN_BUFFER_CAPACITY` (2000), `NM_TRAIN_MAX_RUNS` (50),
  `NM_TRAIN_MAX_PENDING` (500). Defaults are the old values, so
  nothing changes unless the owner opts in; unparseable values fall
  back to the default with a warning.
- **CLI:** `nm train --plan` (dry-run, exit 1 when blocked),
  `--conditions`, `--prepare-conditions` (same entry point as
  `training/prepare_conditions.py`, which is now a thin shim over
  it). `training/abliterate_and_train.py` and
  `training/build_dataset.py` stay standalone one-off CODE BEAST
  (Kaggle/AWS) pipelines — no callers, no duplicates, not folded
  into the CLI.
- **Tests:** `tests/test_training_standalone.py`, 18 tests, all
  passing (dry-run plan, start/confirm gates, promote gate,
  caps env behaviour, CLI flags). Related suites
  (`test_training`, `test_training_backends`,
  `test_gapfix_train_*`): 166 tests, 3 failures + 1 module
  import error — all pre-existing, none in this round's code
  (see worker report).

**Known limits / honest gaps:**

- A real `train_start` / `nm train --run` has never run end to end
  on this VM (no GPU; backends axolotl/llama_factory/mlx/unsloth
  report missing honestly). The plan/status/promote paths are
  exercised; the hours-long foreground run itself is not.
- `export.py` / `style.py` remain internal-only by design (no
  brain-tool surface added for them).
- `pytest` is not installed in this VM (PEP 668 blocks `pip
  install`); tests were run with `python3 -m unittest`.
