# museum_failures department — standalone corporation

`nomorals/museum_failures/` is the Museum failure-ledger
department package, one module per sub-department — `model`
(failure record + fingerprint), `state`, `writer` (coalescing
writer lane with save-failure backoff + restart), `ledger`
(record/query/groups/prune), `analytics` (trend, alert status,
site/fingerprint reports, retention plan), `interchange`
(acknowledge, export/import bundles with dedupe), `lanes`,
`corporation` (health/QA/proof/CLI). The Museum degrades instead of raising; this ledger is
the other half of that contract — every caught failure is
recorded (never re-raised, `record_failure` itself never raises),
grouped by fingerprint (`groups()`), queryable by site/type/time/
text (`query()`), and readable back (`recent_failures`,
`format_failures`, `export_failures`).

Persistence is a durable ring via `core.failure_store` (owner cap
`NM_CORE_FAILURES_MAX_ENTRIES`, 0 = unlimited) written by a
coalescing writer lane: recording never waits on disk, bursts
collapse into the fewest snapshot saves, a failing store backs
off exponentially (never a busy-spin) and `restart_writer()`
recovers it, and `flush()` is the explicit durability barrier
(also run at exit; sync-mode flush saves pending entries).
`record_failure` never raises, even on pathological site/detail;
owner message cap `NM_MUSEUM_FAILURES_MAX_MESSAGE` (0 =
unlimited). Acknowledged fingerprints, trend/alert analytics and
export/import bundles (deduped, malformed counted) ride the same
ledger.
`NM_MUSEUM_FAILURES_SYNC=1` restores synchronous write-through.
`prune(keep_last=, older_than=)` is owner retention, epoch-guarded
so neither a pending writer snapshot nor the store's
cross-process merge resurrects pruned entries; `failure_count()`
(ever recorded) survives pruning. Metrics census all kept entries
(by site/type, top fingerprints, rates, writer health) and fan
out on parallel lanes for large ledgers
(`NM_MUSEUM_FAILURES_WORKERS`, 0 = unlimited; capability is
invariant, only width adapts).

Learning: every recorded failure teaches
`core.department_learning` under its true label
(`museum_failure`, failure, `errored`); prune/flush/QA record
their own success/failure. Fail-open throughout.

Run it alone, no live system, credentials or network:

```bash
python -m nomorals.museum_failures          # demo proof (burst + round-trip, net-zero)
python -m nomorals.museum_failures doctor   # QA gate + health JSON
python -m nomorals.museum_failures health
python -m nomorals.museum_failures recent   # newest failures, human block
python -m nomorals.museum_failures groups   # fingerprint groups
python -m nomorals.museum_failures metrics
python -m nomorals.museum_failures trend
python -m nomorals.museum_failures alerts
python -m nomorals.museum_failures learning
python -m nomorals.museum_failures specialists
```

Tests: `tests/test_wave14_museum_failures.py` plus the wave-13 /
wave-5 museum suites.

Truly free: the ledger records, it never gates, filters or
moralises; caps and retention are the owner's to set or lift.
