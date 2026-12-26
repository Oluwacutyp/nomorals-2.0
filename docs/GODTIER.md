# God-tier scorecard studio (`nomorals/godtier/`)

The completeness audit corporation: every module and department is
graded against the universal god-tier corporation contract — a
complete system standing alone, composing into one coherent whole,
super fast, never designed down. Signals are proxies, not proof;
the scorecard advises and never gates the owner.

## Departments (submodules)

| Department | Module | Mandate |
|---|---|---|
| Direction | `studio.py` | Brief, weights, pipeline, parallel parsing lanes, incremental cache, metrics/health/learning, sign-off |
| Inventory | `inventory.py` | Discover + AST-parse every module (target code never imported), test-evidence mapping |
| Grading | `grading.py` | Seven specialists, one per signal, independently judged |
| Aggregation | `aggregation.py` | Package/layer rollups, weakest/strongest rankings |
| QA | `qa.py` | Verifies the studio's own proxies; failure reported, never hidden |
| Reporting | `reporting.py` | Human text; versioned JSON lives on `Scorecard` |
| Records | `records.py` | Schema, weights, layers, shared dataclasses |
| Contract | `contract.py` | Ten-dimension department contract + evidence vocabularies |
| Evidence | `evidence.py` | Bounded text/AST evidence, learning-wiring measurement, dimension grading |
| Profile/runtime | `profile_runtime.py` | Synthetic profile-runtime department checklist |
| Departments studio | `dept_studio.py` | Parallel/incremental department build, metrics, self-proof |
| Facades | `scorecard.py`, `departments.py` | Public API + CLI (`nm godtier`), standalone scripts |

## Speed architecture

- **Parallel parsing lanes**: per-file AST inventory is pure, so
  cache misses fan out over a size-balanced process pool and
  reassemble in deterministic file order. Serial, parallel, and
  incremental reports are byte-identical. Pool failure falls back
  to the serial lane (recovery), never a partial audit.
  `NM_GODTIER_WORKERS=1` forces serial; default scales with the
  machine and is never capped to a weakest profile.
- **Incremental cache**: per-file facts/evidence keyed by
  (path, size, mtime, test mapping); an unchanged file is never
  re-parsed, a changed file always is. Test index, docs/api text,
  and the whole card are fingerprint-cached the same way.
- **Exact prefilters**: regex evidence groups run only when a
  required trigger substring is present; learning-wiring AST
  evidence is one iterative pass, not three tree walks.

## Surfaces

- Tool: `godtier_scorecard` (`summary|weakest|package|module|json|
  departments|health`), read-only.
- CLI: `nm godtier …`, `python -m nomorals.godtier.scorecard …`,
  `python nomorals/godtier/scorecard.py selftest`,
  `python nomorals/godtier/departments.py selftest`.
- JSON schemas `nomorals.godtier.scorecard/v1` and
  `nomorals.godtier.departments/v1`, each with a ranked `work_queue`
  for the failure/evolution/learning organs.
- Learning: build/self-proof outcomes record into
  `core.department_learning` under department `godtier` with true
  labels (errored=failure), fail-open. `health()` / `metrics()`
  expose cache, pool, and ledger state.

## Recovery

Unreadable/vanished files degrade to flagged parse-error facts;
pool failure falls back serially; `clear_caches()` forces a full
re-parse; QA failure is printed on the card, never hidden.

## Parity surface (wave 270)

`GET/POST /v1/devon/godtier`, `python -m nomorals.godtier
<action>`, `nm godtier` and the existing `godtier_scorecard`
brain tool delegate to `nomorals.godtier.query` — catalog reads
paged, create-nothing and scan-free (counts only),
scorecard/department content, filters and writes (qa/proof/
clear_cache) POST-only behind tenant+owner, garbage/`"false"`/
bare-string/falsy-zero types named (workers 0 = every machine
lane, min_modules/min_score 0 honoured), absolute path/tenant/
filter identity stripped, symlinked/corrupt learning ledger
refused/unavailable for builds and never emptied or overwritten
(scoped `store` names the damage). Scores are static proxies,
never capability proof, with unknown labelled unknown. Legacy
CLI verbs summary/weakest/package/module/json/departments/
health/selftest and legacy brain-tool shapes are preserved.

Tests: `tests/test_godtier_query.py` (wave 270) plus the
godtier scorecard/departments suites.
