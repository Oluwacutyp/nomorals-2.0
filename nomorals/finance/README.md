# Finance department

Complete corporation around naira-first personal finance (ledger,
budgets, alerts, goals, insights, digest, FX, guard, mandate, send,
subscriptions, trading desk, overview, commands, tools, jobs,
standalone, limits). Integer-kobo truth everywhere; sub-kobo
remainders round half-up, never truncate.

- **Pipeline**: alert price/FX fetching prefetches in parallel,
  deduplicated per symbol (`alerts.evaluate_alerts`, firing
  semantics exactly serial); FX endpoints hedge-race
  (`NM_FINANCE_FX_HEDGE_MS`, default 350, `0` = race all) instead
  of queueing behind a slow primary, and `convert_many` batches
  conversions per-base in parallel; `department.log_many` prepares
  entries in parallel and appends in input order;
  `summarize_many`/`audit_many` run per-ledger in parallel.
  Per-key FIFO, reserved owner-interactive lane, aging,
  backpressure (`department.parallel_map`).
- **State**: append-only ledger (copy-on-read snapshot parse,
  case-insensitive category truth), JSON stores, atomic FX disk
  cache; `department.audit_ledger` names malformed/duplicate/
  non-positive/future-dated rows instead of silent zeros.
- **Learning**: every outcome records into
  `core.department_learning` under its true label (denied =
  access path, never success); amounts/notes/recipients never
  enter learning detail.
- **Owner override**: `NM_FINANCE_WORKERS` (`0` = a lane per
  item); every cap env-configurable, `0` = unlimited; profile
  sizing adapts lane width only — capability invariant.
- **Standalone**: `python -m nomorals.finance [demo|doctor|health|json|tool-spec]`
  (isolated temp state, fake quote/FX seams; no network,
  credentials or money movement). Tool surface:
  `nomorals.tools.finance_department` (`finance_department`,
  coordinator registers).
- **Feed validation / MT5 integration** (`feed_validation`, wave
  14J): GoldenSwing (separate repo) owns the root-cause fix for
  its worker spread bug; quarantine is not a fix. Nomorals owns
  correct units — MT5 candle `spread` is POINTS, so
  `normalize_mt5_quote` converts with symbol point size/digits
  (XAUUSD 30 points = 0.30 price ≈ 1.1 bps, sane) — plus honest
  labelling/isolation: one symbol's genuinely garbage dataframe
  (absurd-after-conversion spread, stale/future tick, inverted
  bid/ask or candle, NaN, absurd price jump, empty/garbled frame,
  provider exception) is labelled and isolated to that symbol —
  the signal engine starts
  degraded-honest listing quarantined symbols with plain reasons,
  auto-retry backoff and self-provision hints, instead of
  "MT5 engine FAILED to start". Recovery needs a sane streak
  inside a stricter spread band (hysteresis; flapping raises the
  bar; a stable new price level after a genuine gap is accepted).
  Owner force-include is always available and recorded
  (learning label `permission`, never a data success); every
  threshold is `NM_FINANCE_FEED_*` env-configurable, `0` disables
  a check, per-symbol spread/point-size overrides win. Wired via
  `connectors.mt5_bridge.start_signal_engine` and department
  `health()["feed"]`. Standalone:
  `python -m nomorals.finance.feed_validation`.
