# execbox department — standalone corporation

The execbox department (`nomorals/execbox/`) is the complete
code-execution corporation: language registry + detection (16
languages), sandboxed runner pipeline (bwrap → unshare → rlimit,
network off by default, L2 only via egress token, stdin via pipe),
CI repair loop (`run_until_green`), whole-project green criteria
(`run_project_until_green`: pytest / unittest / npm / go / cargo /
make / mvn / gradle test, atomic fix writes with backup and
restore-on-red), parallel
batch lanes (`run_many`, per-key ordered, error-isolated),
metrics/health, department-learning wiring, QA gate, standalone
proof and `query` (validated paged parity composition, wave 263).

Run it alone, no live system, credentials or network:

```bash
python -m nomorals.execbox          # demo proof (serial vs parallel)
python -m nomorals.execbox doctor   # QA gate + health JSON
python -m nomorals.execbox health   # health/status JSON
python -m nomorals.execbox json     # proof as JSON
python -m nomorals.execbox languages
```

Speed: a single owner run executes immediately on the caller's lane
and never waits behind a batch. Batches fan out on lanes sized by
the profile-aware runtime tune; `NM_EXECBOX_WORKERS` / `workers=` is
an unlimited owner override (`0` = sized to the work). Capability is
invariant across profiles — same languages, sandbox and repair loop
everywhere; only lane width adapts (scheduling adapts, capability
never shrinks).

Learning: every run, batch, repair loop and project verdict records
success AND failure under its true label into
`core.department_learning.record_outcome("execbox", ...)`; the
`run_code` tool exposes `run | until_green | languages | detect | batch |
health | metrics`.

State: run workdirs are durable sandbox session dirs with harvested
files; the learning ledger is the shared
`$NM_HOME/department_learning` journal+snapshot store with recovery.

Truly free: execbox never filters or moralises the owner's code;
isolation, timeouts and egress tokens are reliability and owner
control, and every limit is owner-overridable. See
`nomorals/execbox/README.md` for the department map.


Owner caps (0 = unlimited on each): `NM_EXECBOX_WORKERS` lane width,
`NM_EXECBOX_MAX_TIMEOUT`, `NM_EXECBOX_MAX_OUTPUT` (resolved live),
`NM_EXECBOX_MAX_ROUNDS`, `NM_EXECBOX_MAX_FILES` harvest scan bound.
Explicit `env=` passes deny-only (PATH/HOME/TMPDIR and LD_/DYLD_/
PYTHON* injection keys stay scrubbed); ambient env is never inherited.


Evidence department (`nomorals/execbox/evidence/`): `RunJournal` durable JSONL run history (code hash by default, replay specs, per-language aggregates), test-report parsers (pytest/unittest/JUnit/go/cargo/coverage; unparseable is unverified, never green), and `ArtifactCache` content-addressed compile cache (LRU/TTL, hit-rate metrics, fail-open miss). Wire journaling with `CodeRunner.attach_journal(...)`; parse suite output via `run_code action=report`.

Parity surface (wave 263): `GET/POST /v1/devon/execbox`,
`python -m nomorals.execbox <action>` and plain `execbox <verb>`
delegate to `nomorals.execbox.query` — catalog reads paged and
create-nothing (counts only, no code), scoped reads/writes
POST-only behind tenant+owner, garbage/bare-string/`"false"`/
falsy-zero types named (timeout 0 = owner ceiling, workers 0 =
unlimited). `file=`/`project=`/`env=`/egress stay on the
code/tool surface, never JSON. The department brain tool
delegates query reads only; execution stays owner-surface.

Tests: `tests/test_execbox_query.py` (wave 263) plus the wave-5 /
wave-13 / wave-14 execbox suites.
