# tier0_rollback department — standalone corporation

`nomorals/tier0_rollback/` is the Tier 0 promotion/rollback
department: a layer-0 leaf package (stdlib only, any layer may
import it), one module per sub-department — `state` (metrics/
learning), `journal` (checksummed append-only journal, verify +
compaction), `registry` (promotions, validation, forget),
`engine` (exactly-once rollback, cascade), `lanes` (dependency-
wave parallel batches with blocked-base honesty), `planning`
(dry-run rollback plan, dependency graph, promotion audit),
`supervision` (retry with backoff, stuck watchdog, prune,
export), `corporation` (health/QA/proof/CLI), `query`
(validated paged parity composition, wave 262)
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
(`NM_TIER0_JOURNAL_PATH` overrides, `NM_TIER0_JOURNAL=0` disables)
with a per-event SHA-256 checksum and schema version.
`verify_journal()` names corrupt/tampered/future-schema lines;
`compact_journal()` rewrites to last-known state with a backup,
recover-identical. `recover()` reports last-known state and
orphans — promotions a previous process left active whose owner
never re-registered. Re-recording a promotion mid-rollback is
refused unless the owner forces it; a dependent's failure blocks
its base (named `blocked`, never silently rolled) unless forced.
`rollback_plan()` dry-runs waves/cycles/unknowns before anything
moves; `rollback_with_retry()` retries with capped backoff
(attempts 0 = unlimited, owner choice). Metrics/history cover
action counters, rollback latency, status census and the audit
trail (`NM_TIER0_HISTORY_MAX`, 0 = unlimited; `history(limit=None)`
is unlimited).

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
python -m nomorals.tier0_rollback plan     # dry-run rollback plan
python -m nomorals.tier0_rollback audit    # cycles/missing/stuck
python -m nomorals.tier0_rollback metrics
python -m nomorals.tier0_rollback learning
python -m nomorals.tier0_rollback specialists
python -m nomorals.tier0_rollback verify-journal
python -m nomorals.tier0_rollback compact-journal
```

Parity surface (wave 262): `GET/POST /v1/devon/tier0-rollback`,
`nm tier0-rollback`, `python -m nomorals.tier0_rollback <action>`
and plain `tier0 rollback <verb>` delegate to
`nomorals.tier0_rollback.query` — catalog reads paged and
create-nothing (counts only, no promotion names), scoped
reads/writes POST-only behind tenant+owner, registry bound to
one home (cross-home refused), symlinked/corrupt journal
refused/unavailable and never emptied or compacted over
(scoped verify/recover name the damage), garbage/bare-string/
`"false"`/falsy-zero types named. `record` is named
unavailable from JSON — a rollback function is code and is
never faked with a no-op; recording stays on
`record_promotion`. The brain tool delegates query reads
only; rollback execution stays on the owner surface.

Tests: `tests/test_tier0_rollback_query.py` (wave 262) plus
`tests/test_wave14_tier0_rollback.py` and the wave-13 /
remaining tier0 suites.

Truly free: nothing gates or moralises a promotion; journal,
verification and dependency machinery are owner sovereignty and
reliability, and every limit is owner-overridable.
