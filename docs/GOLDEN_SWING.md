# Golden Swing — the trading desk

Golden Swing is Devon's trading system: a paper/demo-first desk that can
go live only behind explicit gates, with analysis, forecasting, judgment,
execution, and supervision built in. This is the user-facing guide. Every
command, verb, and knob named here exists in code or in the Focus 1–5
run logs listed at the end; nothing here is invented.

> **Landing note.** This guide describes Golden Swing as built across
> Focuses 1–6, which land on `main` in order (Focus 1, then 2, 3, 4, 5,
> then this doc). Surfaces are tagged `[F1]`–`[F5]` with the Focus that
> built them. If you are reading this on a checkout where an earlier
> Focus has not landed yet, that Focus's surface is not live yet.

## 1. What Golden Swing is — and is not

Golden Swing is **two things**, and the old docs conflated them (the
correction is in `docs/INFRASTRUCTURE_SPEC.md` §0 and §8.5):

- **The Devon-side trading system (this guide).** It lives in this repo:
  `nomorals/finance/` (the trading desk behind `/trade`),
  `nomorals/agents/marketdesk/` (the markets desk behind `/markets`),
  the market-read / forecast / judgment / execution pipeline
  (`nomorals/agents/market_read.py`, `forecast.py`, `judgment.py`,
  `execution.py`), the MT5 bridge (`nomorals/connectors/mt5_bridge.py`),
  and the Wave 15 supervision that observes the external product. This
  system IS part of Devon.
- **The external product** — the `Oluwacutyp/goldenswing` repo, the MT5
  terminal home. Its code is NOT merged into this repo. Devon consumes it
  via state bundles (`gs-desk-card`, `journal-state` / `gs-evidence`) and,
  when explicitly configured, supervises it as an external process.
  Devon never owns, kills, or restarts that process — observation only
  (§6). The MT5 terminal lives with Golden Swing's own stack, on the RDP,
  not on the machines Devon runs on.

Names that are **not** Golden Swing: `/desk` is the **betting** desk
(crash games — see §2), `missions/golden.py` is mission drills,
`arena/markets.py` is in-game markets, and `betdesk/` is betting.

What Golden Swing is not:

- **Not a live-trading free-for-all.** Demo/paper is the default. Live
  needs the mode flip, the unlock phrase, `live_enabled` in config, and
  a per-order confirmation — every one of them, every time (§3, §4).
- **Not an MT5 executor (yet).** The MT5 rung is honest-shape only: the
  bridge's six desk-protocol methods raise `MT5Unavailable` with no MT5
  terminal present, and there are no simulated fills and no hidden
  fallback. The working execution home is the Exness REST rung. A real
  MT5 terminal is needed to verify the MT5 rung live (Focus 7).
- **Not a black box.** Every open, close, refusal, flip, and kill is
  journaled (§7), and every gate refusal names its reason.

## 2. How to reach it

All of these are owner-only.

| You type / run | What it is |
|---|---|
| `/trade` | The trading desk. Bare `/trade` shows the usage card plus the current mode + account line (`mode: demo · account …` — the mode line is Focus 1's; before it lands, the mode shows on `/trade status` only). |
| `/trade status` | Feeds, live gates, paper-vs-live. Renders `mode: paper (default) — live is inert unless every gate passes` plus `live gates: enabled=… · unlock=… · daily loss … vs max … · errors …/3 → LIVE INERT / LIVE ARMED`. |
| `/trade positions`, `/trade open …`, `/trade close …` | Positions and orders on the desk. Open/close route by mode: demo runs the paper simulator; live runs the live-mode desk and needs `--confirm`. |
| `/trade stats`, `/trade heat`, `/trade kelly`, `/trade size …` | Journal stats, portfolio heat, Kelly sizing, position sizing. |
| `/trade analyze`, `/trade backtest`, `/trade signal`, `/trade indicators`, `/trade risk …`, `/trade lessons …`, `/trade meta …`, `/trade evidence …` | The TA brain — paper/research, never executes. |
| `/markets` | The markets desk (BTCUSD + US-major stocks): `status | study | signals | library | collect | sources`. Analysis only — it never trades. |
| `/fx 100 USD to NGN`, `/fx list` | Currency conversion (free keyless rates). |
| `/desk trade …` | The trading desk, from the betting desk's command (§2.1). |
| `nm trade …` | The box CLI: `read | scan | setups | forecast | judge | judgments | audit | execute | positions | manage | pipeline | analyze | backtest | signal | compare | strategies | indicators | risk | lessons | meta | live | kill | doctor | exness …` (see `nm trade --help`). |
| `nm trade live unlock`, `nm trade live order` | The CCXT live path from the CLI (§4). |
| `nm trade exness <action>` | The Exness desk from the CLI: `snapshot | positions | size | open | close | mark | stats | journal | unlock | risk` (+ `live_status` [F2]). |
| `python -m nomorals.finance demo` | A self-proof demo of the finance package (not a trading-mode switch). |
| Brain tools | `finance_trade` (the canonical Exness desk surface: `stats | size | open | close | positions | heat | kelly | …`, plus `unlock` and `live_status` [F2]) and `trading` (whose `exness_*` verbs are aliases delegating to the same desk; `live_order` for the CCXT path, `live_status` + `live_audit` [F2]). |

### 2.1 The `/desk` collision

`/desk` is the **betting** desk (crash games, analysis only, never
places bets). Golden Swing lives at `/trade` (trading) and `/markets`
(analysis). A bare `/desk` now says so on its first lines — it names
both desks and points at `/trade` — instead of silently answering as
the betting desk. Two designs, both live (Focus 6):

1. **Disambiguation.** Bare `/desk` and `/desk help` open with the two
   desks and their commands. An unknown `/desk` verb ends with the
   pointer: trading lives at `/trade` (or `/desk trade …`).
2. **Alias + verb routing.** `/desk trade …` is `/trade …` (so
   `/desk trade` shows the trading card with its mode line, and
   `/desk trade status` is trading status). Unambiguous `/trade` verbs
   also route from here: `/desk positions`, `/desk open …`,
   `/desk close …`, `/desk stats`, `/desk mode …`, `/desk live`,
   `/desk demo`, `/desk supervision`, `/desk policy …`, and the TA
   verbs (`analyze`, `backtest`, `signal`, `indicators`, `risk`,
   `lessons`, `meta`, `evidence`).

Betting verbs keep their existing meaning: `/desk status` is still the
betting desk's status, `/desk signals` still its signal calls — those
two words are shared, so they stay with the desk you addressed.
Trading's status is `/trade status`; its signals are `/markets signals`.
Nothing about the betting desk was removed or renamed.

## 3. The demo/live switch [F1]

Demo is the default and a restart can never silently become live: the
mode is one persistent, chat-visible state (`demo` | `live`), read from
`trading_mode.json` in the finance home (file source, the default) or
from config (`NM_TRADING_MODE_SOURCE=config` reads
`settings.trading.mode` and refuses chat flips). Missing, corrupt, or
unknown state reads as `demo`.

| Command | What it does |
|---|---|
| `/trade mode` | Show the mode card: mode, source, account, live gates, how to flip. |
| `/trade mode live "I understand the risks"` | Flip to live. Needs the exact phrase **and** `live_enabled` in config for non-demo accounts (demo accounts keep their documented exemption). Without them the flip is refused loudly, naming the exact command/config step still needed. Desk unreachable → refused (fail closed). |
| `/trade mode demo` | Flip to demo. Always works, no confirmation. |
| `/trade live` / `/trade demo` | Shorthands for the above. |

Flips are journaled as `mode_flip`. The mode + account id are visible
on the bare `/trade` card, on `/trade mode`, on `/trade stats`, and on
every order confirmation (`mode: demo|live · account <id> · DEMO account |
REAL account — real money | account kind unknown`).

**Structured demo detection [F1].** Whether an account is a demo
account is read from pinned fields only: `settings.trade_mode` /
`trade_mode` exactly `"demo"`, or a boolean `demo` / `is_demo` flag.
A server label, nickname, or any other field containing "demo" is NOT
demo — a live account whose server is called `Exness-Demo2` does not
get the demo exemption. Unknown/absent fields, a non-dict payload, or a
connector failure = NOT demo (fail closed). One read-only check against
the owner's real live Exness account is still owed to confirm the real
payload carries `settings.trade_mode` (§8).

Live orders need, all together: mode `live` + the unlock phrase +
`live_enabled` in config (`NM_TRADING_ALLOW_LIVE=1`) + `--confirm` on
the order (`/trade open … --confirm`). Demo mode is paper simulation —
no broker order is placed.

## 4. One live state [F2]

There used to be two parallel live mechanisms with different unlocks,
stores, and phrases (the Exness desk's `unlock_live` and the CCXT
path's 24-hour `live_unlocks` table). Now there is one live state:

- **One phrase:** `"I understand the risks"`. The old CCXT phrase
  `"I understand"` is still accepted but recorded as deprecated, and
  the result names the canonical phrase. Old `live_unlocks` rows still
  authorise until they expire.
- **One store** (`LiveUnlockStore`, `nomorals/finance/live_unlock.py`):
  the `live_unlocks` DB table when a DB handle is present, else
  `live_unlock.json` in the finance home for DB-less desks. A grant
  made through either path authorises the other; `revoke()` clears
  both. Default TTL 24h (`settings.trading.unlock_ttl_hours`). The desk's `live_unlocked` mirror is never persisted and a hand-edited state file cannot arm it; restart/expiry re-locks (bare-desk fallback is in-memory, same 24h TTL).
- **One status:** `/trade live status` and `/trade live unlock <phrase>`
  in chat; `nm trade live status`; `finance_trade` `live_status`;
  `trading` `live_status`. Status reports live/unlocked, expiry, the
  phrase, the store, the chat mode, and `live_enabled`.

**Every live CCXT order goes through the desk's risk policy [F2].**
`live_order` now runs: live gates → entry resolution → doctrine sizing
when `risk_pct` is given (`size_position` from real contract specs +
equity + entry/SL) → the desk's `_check_risk` (HALT, loss streak,
instrument, side, SL required + geometry, min RR, position count,
daily/weekly loss kills) → journal intent → broker call → journal
fill. A stop-loss is required either way, and sizing is exactly one of
explicit `size` or `risk_pct` (both → refused). A desk refusal is
journaled (`live_order_refused`) and raised — it does NOT bump the
consecutive-error budget or trip the auto-kill, because a gate doing
its job is not an engine error. `nm trade live order` takes
`--stop-loss / --take-profit / --entry / --risk-pct`.

**One journal [F2].** Live orders, fills, attempts, refusals, unlocks,
and kills from the CCXT path now journal to the shared desk JSONL
journal (`trading_journal.jsonl`), the same record family as the Exness
desk. No NEW live rows go to the DB `trade_journal` table (old rows are
still read for the daily-loss baseline and audit, and kill rows are
still written there). `trading` `live_audit` folds both brokers plus
the legacy rows, newest first. Desk journal streaks/P&L now read across
both brokers — a loss streak on one broker halts the other.

## 5. Caps — configurable, unlimited by default [F3]

No hard cap remains unconfigurable. Every limit below is an env knob
with `0 = unlimited/off`, registered in `_ENV_MAP` with a template
line. Defaults are the old numbers — configurability changed, defaults
did not.

| Knob | Default | What it gates | `0` means |
|---|---|---|---|
| `NM_AGENTS_EXECUTION_FRICTION_LIMIT` | `0.10` | Execution friction gate (spread) | gate off — any spread passes |
| `NM_AGENTS_EXECUTION_MAX_DRAWDOWN_PCT` | `15.0` | Live-account drawdown halt in the execution engine | no drawdown halt |
| `NM_AGENTS_JUDGMENT_MAX_TARGET_R` | `3.0` | Judgment payoff clamp | uncapped payoff |
| `NM_AGENTS_JUDGMENT_MIN_TARGET_R` | `0.25` | Judgment payoff floor | no floor |
| `NM_TOOLS_TRADING_ERROR_BUDGET` | `3` | Live auto-kill on consecutive errors | never auto-kill on errors |
| `NM_FINANCE_FEED_MAX_WORKERS` | `32` | Feed-validation worker pool | one worker per symbol |
| `NM_TRADING_MAX_DRAWDOWN_PCT` | `20.0` | Backtest verdict line (`max drawdown ≤ 20%`) | — (reporting threshold) |

**The two drawdowns are not the same number and were not merged.**
`15.0` is the only drawdown number that can refuse real money (the
execution engine's halt before any order). `20.0` only grades a backtest
report — it never gates an order. Merging them would let a reporting
threshold halt live trading (or a halt threshold pass a bad backtest).
Both stay, both are configurable, and the distinction is documented at
both sites in code.

**RiskPolicy surface [F3].** The desk's risk policy (1% risk/trade,
max 3 positions, 3%/7% daily/weekly loss kills, and the rest) is now
readable and settable from chat and CLI, owner-gated, persisted to the
desk state file, and journaled as `policy_change` (field, old, new,
actor):

- `/trade policy` — show every field with its 0-reading.
- `/trade policy set <field> <value>` — set one field (percents 0–100,
  ints whole, bools, instruments comma-separated; floor ≤ cap enforced).
- `nm trade risk policy` / `nm trade risk set <field> <value>`.

`live_unlocked` is refused as a policy edit — the live unlock goes
through `unlock_live()` and its exact phrase only; a policy edit must
never be a back door into live money. Setting `max_daily_loss_pct` /
`max_weekly_loss_pct` to `0` turns that kill off (previously a stored
`0` killed on any flat or losing day — a landmine, fixed in Focus 3).
The system desk's policy is code-owned and is not a `risk set` target.

## 6. Supervision + hang detection [F4]

Wave 15 built the supervisor; Focus 4 wired the observation feed, hang
detection, and the status surface.

**What is observed.** The external GoldenSwing process is observed
through what it exports — state bundles (`journal-state`) and desk
bundles (`gs-desk-card`) — because no bundle carries a failure/health
field. The watcher (`nomorals/agents/goldenswing_watch.py`,
`GoldenSwingBundleWatcher.check`) processes a new state bundle exactly
once and evaluates freshness on every run; a fresh bundle is also a
heartbeat. It banners (once, coalesced) on: a bundle that fails
verification, a journal with unreadable lines / bad timestamps / bad
P&L, a verified bundle with no trade-journal member, and — after two
silent days — no new bundle at all ("may be wedged", never a claim of
a dead process). A desk bundle that claims its kind but fails
verification at arrival banners instead of only logging. The scheduled
job is `goldenswing watch`, default `every 15m`
(`NM_GS_WATCH_SPEC` overrides).

**Hang detection — two designs, both built [F4].**

- **Heartbeat file** (`NM_GS_HEARTBEAT_FILE`): a file the GoldenSwing
  process touches while it works; its mtime is a beat.
- **Explicit beats** (`note_external_beat` / `SupervisedProcess.beat`):
  a watcher that observed fresh output notes a beat. The last beat is
  the newest of file mtime, explicit beats, and (supervised) spawn time.

For a **supervised** (owned) process, a wedge past the threshold kills
the child through the same fenced path as `stop()` and runs the loss
through the exact exit flow (failure counted, restart with backoff,
circuit after N in the window); the banner names the hang distinctly
(`goldenswing_hang`, event kind `wedged`). For the **external**
process, a stale beat banners once (`goldenswing_hang`, "observed only
— never killed, never restarted") and a fresh beat recovers it. No
handle exists, so no kill/restart path is reachable at all. Before ANY
beat there is no baseline and no verdict — silence from birth is "never
observed alive", not a hang.

**Knobs [F4]** (env, read by `GoldenSwingConfig.from_env`; the
`NM_GS_*` keys are deliberately NOT in the `.env` template or
`_ENV_MAP` — adding them would grow the pre-existing
`test_template_keys_all_mapped` failure — they are documented in the
config docstring and here):

| Knob | Default | Meaning |
|---|---|---|
| `NM_GS_ENABLED` / `NM_GOLDENSWING_ENABLED` | off | Supervision off unless configured; nothing launches without `NM_GS_*`. |
| `NM_GS_MODE` | `off` | `off` / `external` (observe) / supervised launch. |
| `NM_GS_COMMAND` / `NM_GS_PATH` | — | What to launch (supervised mode). |
| `NM_GS_HEARTBEAT_FILE` | `""` | Heartbeat file to watch. |
| `NM_GS_HEARTBEAT_INTERVAL_S` | `60` | How often the watchdog evaluates. |
| `NM_GS_WEDGED_AFTER_S` | `600` | Silence past this is a wedge; `0` = detection off. |
| `NM_GS_BUNDLE_STALE_AFTER_S` | `172800` (48h) | No new bundle past this banners "may be wedged"; `0` = off. |
| `NM_GS_BUNDLE_BAD_LINES_MAX` | `0` | Any corrupt journal line banners. |
| `NM_GS_WATCH_SPEC` | `every 15m` | The watcher job's cadence. |

**Status surface [F4].** `/trade supervision` (status),
`/trade supervision start [force] | stop | reset` in chat;
`nm trade supervision status | start | stop | reset` on the box.
`start` on external observes; `stop` reports "no owned process to
stop; external processes are never touched". The status card carries
mode, state, circuit, banner counts, heartbeat (last beat, age, source,
threshold, detection on/off/no-baseline/not-running, wedged flag), and
the last banner. The CLI has no live supervisor, so its status is
config truth + the durable own-process registry; its `reset` honestly
reports it cannot reach the in-memory circuit and points at
`/trade supervision reset`.

**The fence, restated.** Devon supervises a GoldenSwing process only
when the owner configured it to (`NM_GS_*` + an explicit launch), and
kills/restarts only a process it owns, through the fenced registry
kill. The external GoldenSwing process is observed, never owned,
never killed, never restarted. Nothing in Focuses 1–6 weakens that
fence or any live gate.

## 7. The pipeline + execution [F5]

The standing pipeline tick (`trading pipeline`, default `every 15m`,
`settings.trading.pipeline_tick_spec` overrides) runs, per symbol:
market read → shadow pass (setup detection + lifecycle) → resolve due
forecast outcomes → forecast pass (trained rung where a fresh fitted
model exists, empirical otherwise) → shadow judgment pass → execution
stage [F5] → management poll over open positions (per-playbook
profiles). Scheduled ticks are slot-keyed and idempotent — a slot whose
tick record already exists returns `already_ran` with no stage re-run.
The `trading audit` job (`every 6h`) grades the journal's forecasts,
judgments, and playbooks against their outcomes.

**The execution stage [F5].** After judgment, the stage calls the SAME
`ExecutionEngine.execution_pass` the manual `nm trade execute` action
uses — no second execution path, every gate identical. Paper fills are
simulated; demo fills go to the verified demo account.

- **ON by default in paper/demo modes.** A triggered ACT setup is
  executed by the tick; the intent is journaled before the fill, and
  every autonomous record carries `autonomous: true`.
- **Manual-only mode:** `pipeline_execute=false`
  (`NM_TRADING_PIPELINE_EXECUTE`). The tick runs read → shadow →
  forecast → judgment → manage and never opens; the stage reports
  `manual_only` ("manual-only by design").
- **Live mode is manual-only by default.** `pipeline_mode=live` with
  no opt-in → the stage reports `skipped`, naming the reason: the owner
  has not opted autonomous-live in. Autonomous live trading is a bigger
  step than a single live order and is never implied by unlocking live.
- **The autonomous-live opt-in — two designs, either arms it:**
  1. Journaled control: the `pipeline_autonomous_live` brain action
     (`state=enable|disable`, `confirm=` carries the phrase), or
     `nm trade pipeline autonomous-live enable|disable [--confirm …]`.
     Enable needs the exact phrase **`I understand autonomous live
     trading`** — distinct from the live-unlock phrase, which is
     explicitly refused here. Disable needs no phrase and is never
     refused. A refused enable never changes the standing state.
  2. Env/config knob: `NM_TRADING_PIPELINE_AUTONOMOUS_LIVE` →
     `settings.trading.pipeline_autonomous_live` (bool, default off).
- **Rails:** HALT is checked before any stage runs and re-checked inside
  `execute_setup`; per-tick cap `NM_TRADING_PIPELINE_MAX_NEW_PER_TICK`
  (unset = unlimited, `0` = the stage opens nothing that tick — setups
  past the cap are `cap_skipped`, never journaled as refusals, so a cap
  never terminally kills a setup); daily budget
  `NM_TRADING_PIPELINE_DAILY_AUTONOMOUS_BUDGET` (int, `0` = unlimited,
  default unlimited — manual opens do not count). A setup executed in
  one tick is not re-executed in the next (lifecycle state, not a
  parallel store); a doubled tick is slot-idempotent on top of that.

The pipeline status surface shows the execution block: enabled, mode,
autonomous-live state, per-tick cap, daily budget, opened-today count,
and the last tick's per-symbol execute outcome.

**Placement quirk (pre-existing, not moved).** The five older
`pipeline_*` fields (`pipeline_symbols`, `pipeline_market`,
`pipeline_mode`, `pipeline_tick_spec`, `pipeline_audit_spec`) live on
`DataSciSettings`, not `TradingSettings` — but `pipeline_config()`
reads `settings.trading.pipeline_*`, so in production those fields are
unread and the pipeline runs on its code defaults. Nothing in the repo
reads `datasci.pipeline_*`. The four Focus 5 fields live on
`TradingSettings`, where the reads resolve. If `pipeline_mode` is ever
to be settable, the whole family should move to `TradingSettings`
together.

## 8. Journals, audit, and proof surfaces

- **Trading journal** (`trading_journal.jsonl` in the finance home):
  every open/close, paper or live, plus intents (journaled BEFORE the
  broker call), refusals with a reason category, mode flips
  (`mode_flip`), policy changes (`policy_change`), unlocks, and kills.
  `/trade stats` reports per-instrument win rate, profit factor, and
  expectancy from it.
- **Audit:** `nm trade audit` (forecasts, judgments, playbooks graded
  against outcomes — chronological walk-forward + locked holdout;
  verdicts are recommendations only); `trading` `live_audit` [F2];
  `/trade evidence` (decay-weighted results) and `/trade lessons`
  (pre-trade lesson check; `DO NOT TRADE` blocks carry evidence).
- **Health:** `nm trade doctor`, `/trade status`, `/trade supervision`
  [F4]. `nm trade kill` engages the kill switch (journaled).

## 9. What still needs the user's box

None of this was verified against a real broker or a real MT5 terminal
in this cell — all Focus 1–6 verification used fakes/simulated feeds.
Still owed, in order:

1. **The real Exness account-details payload field check.** One
   read-only `GET /v1/configuration/accounts/{id}/account` against the
   owner's live account, to confirm `settings.trade_mode` is really
   `"demo"` / `"real"` there. Until then the structured check fails
   closed, which is the safe direction — but if the real payload uses a
   different field, `_details_are_demo()` needs that field pinned.
2. **Demo end-to-end:** `/trade mode` on the owner's chat, flip to live
   with the phrase on the demo account, and a
   `/trade open … --confirm` round-trip against the real Exness demo
   account.
3. **Unification live proof:** unlock once on chat/CLI and place one
   live order on each broker (Exness demo account + a CCXT exchange) —
   each must see the other's unlock, and the CCXT order must refuse
   without a stop-loss.
4. **Caps live proof:** set a knob in the owner's env and confirm the
   gate moves; `/trade policy set max_daily_loss_pct 5` on the owner's
   chat with a `/trade policy` read-back.
5. **Supervision live proof:** a real state-bundle export landing (clean
   → no banner; corrupt → exactly one banner); a supervised launch
   against the real `goldenswing` entry point with
   `NM_GS_HEARTBEAT_FILE` pointed at a file it touches, left silent
   past `NM_GS_WEDGED_AFTER_S` (hang banner + restart); an external
   GoldenSwing quiet for 48h (stale-output banner, nothing else);
   `/trade supervision` on the owner's chat.
6. **Pipeline live proof:** a real tick on the owner's box in demo mode
   with a triggered ACT setup — the demo order should land on the
   Exness demo account with `autonomous: true` in the journal; the
   opt-in refused without the phrase, enabled with it, and a live-mode
   tick while opted out skipped with the reason named — on the demo
   account first, never on the live account until the owner explicitly
   wants it.
7. **MT5 rung:** a machine with an MT5 terminal (Focus 7). No live
   feed proof exists in this cell either — collectors/forecast depend
   on the keyless provider chain (Binance/Yahoo/Stooq), never exercised
   against the live network here; the desk Library starts empty until a
   real collect succeeds.

Also pre-existing and not this round's to fix:
`tests/test_config_mapping.py::TestConfigMapping::test_template_keys_all_mapped`
fails on main (645 template keys with no `_ENV_MAP` entry) — a real red
test, recorded by every Focus run log.

## 10. Sources

- Census: `~/workspace/golden-swing/CENSUS.md` (Priority 6–7) and
  `~/workspace/golden-swing/census/D-tests-docs-wiring.md` (§2–§4, §8).
- Focus run logs (branches, heads, verification counts):
  Focus 1 `feat/goldenswing-mode-switch` `374fd1dd` —
  `~/workspace/golden-swing/focus1-mode-switch-RUNLOG.md`;
  Focus 2 `feat/goldenswing-live-unify` `b28dd00a` —
  `focus2-live-unify-RUNLOG.md`;
  Focus 3 `feat/goldenswing-caps` `180328f0` —
  `focus3-caps-RUNLOG.md`;
  Focus 4 `feat/goldenswing-supervision` `d2a7b61a` —
  `focus4-supervision-RUNLOG.md`;
  Focus 5 `feat/goldenswing-pipeline-execute` `0be17d0e` —
  `focus5-pipeline-execute-RUNLOG.md`;
  Focus 6 (this doc + the `/desk` collision) —
  `~/workspace/golden-swing/focus6-docs-desk-RUNLOG.md`.
- Code: `nomorals/finance/commands.py` (`control_trade`),
  `nomorals/finance/trading_desk.py`, `nomorals/finance/trading_mode.py`
  [F1], `nomorals/finance/live_unlock.py` [F2],
  `nomorals/finance/trading_jobs.py`, `nomorals/agents/trade_pipeline.py`,
  `nomorals/agents/execution.py`, `nomorals/agents/judgment.py`,
  `nomorals/connectors/mt5_bridge.py`,
  `nomorals/agents/goldenswing_watch.py` [F4],
  `nomorals/tools/trading.py`, `nomorals/tools/ta.py`,
  `nomorals/agents/partner/runtime_games.py` (`_control_desk`,
  `_control_markets`), `nomorals/social/chat/control.py`.
