# tier0_rollback department — standalone corporation

`nomorals/tier0_rollback.py` is the Tier 0 promotion/rollback
department: a layer-0 leaf (stdlib only, any layer may import it)
that records every Tier 0 promotion with its rollback function and
rolls it back exactly once — including under concurrency, where
one caller executes and the rest share the verdict. A failed
attempt lands in `rollback_failed` with the error and attempt
count kept and is retryable; an optional `verify_rollback` step
must pass before success is claimed. Promotions declare
`depends_on`; `rollback(cascade=True)` rolls dependents first and
`rollback_many`/`rollback_all` fan independent promotions out on
dependency-wave parallel lanes (results in record order, one
failure never sinks the rest, `workers=1` is the deterministic
serial LIFO stack, `workers=0`/`NM_TIER0_WORKERS=0` is the owner's
unlimited override). A single owner rollback never queues behind
a batch.

State: the registry is in-process (rollback functions are code),
and every event is journaled append-only to
`$NM_HOME/tier0_rollback/journal.jsonl`
(`NM_TIER0_JOURNAL_PATH` overrides, `NM_TIER0_JOURNAL=0` disables).
`recover()` reports last-known state and orphans — promotions a
previous process left active whose owner never re-registered.
Metrics/history cover action counters, rollback latency, status
census and the audit trail (`NM_TIER0_HISTORY_MAX`, 0 = unlimited).

Learning: record, rollback success, rollback failure (`errored`),
unknown-name (`denied` access slice) and batch verdicts record
into `core.department_learning` under true labels whenever the
composition root has loaded it (a layer-0 leaf never imports
upward; absence is reported honestly, never faked).

Run it alone, no live system, credentials or network:

```bash
python -m nomorals.tier0_rollback          # demo proof (serial vs parallel + recovery)
python -m nomorals.tier0_rollback doctor   # QA gate + health JSON
python -m nomorals.tier0_rollback health
python -m nomorals.tier0_rollback list     # recorded promotions
python -m nomorals.tier0_rollback recover  # journal state + orphans
python -m nomorals.tier0_rollback history  # audit events
```

Truly free: nothing gates or moralises a promotion; journal,
verification and dependency machinery are owner sovereignty and
reliability, and every limit is owner-overridable.
