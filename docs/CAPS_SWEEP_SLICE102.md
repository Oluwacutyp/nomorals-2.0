# CAPS SWEEP — Slice 102

## Focus

Adjudicate the F08 vs CR-10 contract contradiction in
`ToolRegistry._translate_result` (`nomorals/tools/registry.py:4860`),
diagnosed in slice 101: the same inputs (a partial `OpResult`, a dict
carrying an `ok` field, no `result_protocol` declared) had opposite
expected outputs under the two contracts, with no distinguishing
factor. Coordinator decision: **CR-10 governs**. This slice aligns
everything to CR-10 — the two failing F08 tests, the four
contradicting docstrings/comments, and a survey for other dependents.
No production behaviour is changed anywhere in this slice.

## Adjudication rationale — verified independently, not taken on trust

Each leg of the coordinator's rationale was re-checked against the
repo before acting; any leg failing would have stopped the slice.

1. **CR-10 is the newer contract.** `git log -S` on this line:
   commit `73e1daf7 "Fix audit 2026-12-09"` (2026-12-10) introduced
   both CR-10 production lines — its diff of `registry.py` adds the
   `partial → Err(tool.result_partial)` branch and flips the dict
   condition from opt-in (`if spec.result_protocol == "dict_ok"`)
   to default-on. The F08 docstrings predate it: `e6a9545e`
   (2026-12-08) is an ancestor of `73e1daf7` and is the commit that
   introduced the `partial → Ok(self)` docstring line. (A parallel
   commit `4abbd478`, same date, also contains a `result_partial`
   line, but it is not an ancestor of this line's HEAD — on HEAD's
   ancestry the introducer is `73e1daf7`.)
2. **CR-10 is what production actually does.** Read
   `_translate_result` (`registry.py:4860-4900`): partial →
   `Err(ToolError(..., code="tool.result_partial"))`; dict with an
   `ok` key → translated unless `spec.result_protocol == "raw"`.
   The base failure output proves it live: the old F08 tests fail
   with `Err(tool.result_partial: 2 of 5 sources answered)` and
   `Err(tool.error: just a data row)`.
3. **CR-10 has 3 passing tests; F08 has only the 2 failing ones.**
   `tests/test_audit_fix_registry.py` § "CR-10: result translation"
   — `test_partial_opresult_is_err_not_ok`,
   `test_dict_ok_false_is_err_by_default`,
   `test_dict_ok_true_is_ok` — re-measured 3/3 passing at base.
   No rationale for CR-10 exists in `docs/` (grep finds nothing
   outside slice 101's diagnosis); the decision rests on the three
   legs above, now recorded here.

## Baseline (re-measured at base `eaa8a377`, not trusted from memory)

Worktree copy verified before trusting any result:
`nomorals.__file__` = `/home/hatch/workspace/nomorals-2.0-gc-s102/nomorals/__init__.py`
(`PYTHONPATH=<worktree>`, `~/.venv-s10/bin/python`).

### `tests/test_batchb_registry_identity.py`: 8 passed / 2 failed

- `test_opresult_partial_is_typed_and_not_a_terminal_success` —
  `assert first.ok` fails: `Err(tool.result_partial: 2 of 5
  sources answered)`.
- `test_ok_field_is_plain_data_without_the_protocol` —
  `assert out.ok` fails: `Err(tool.error: just a data row)`.

### CR-10 tests: 3/3 passing

`tests/test_audit_fix_registry.py::test_partial_opresult_is_err_not_ok`,
`::test_dict_ok_false_is_err_by_default`,
`::test_dict_ok_true_is_ok` — `3 passed in 0.77s`.

### Neighbours (re-measured): 111 passed / 4 failed, 115 total

- `test_agency_adapters_proactive.py`: 49 collected
- `test_agency_authority.py`: 19 collected, 0 failed
- `test_fix17_weaknesses.py`: 47 collected

The 4 failures are exactly the known slice-99/100 leftovers, untouched
by this slice:

- `test_agency_adapters_proactive.py::test_shift_job_idempotent_and_stale_replaced`
- `test_fix17_weaknesses.py::test_3_settings_carry_location_defaults`
- `test_fix17_weaknesses.py::test_9_boomplay_search_live`
- `test_fix17_weaknesses.py::test_16_layering_green`

## What changed

### 1. The two F08 tests re-pinned to CR-10 (`tests/test_batchb_registry_identity.py`)

Neither test was deleted; each keeps its intent and fixes the
mechanism it asserts.

- `test_opresult_partial_is_typed_and_not_a_terminal_success`
  (name unchanged — still accurate under CR-10: the partial is
  typed and never a terminal success). Now asserts: first call is
  `Err` with `error.code == "tool.result_partial"` and message
  `"2 of 5 sources answered"`, `retryable is False`; second call
  is the same `Err` and `len(calls) == 2` — the partial was not
  memoized as a terminal success, so a retry re-executes.
- `test_ok_field_is_plain_data_without_the_protocol` →
  renamed `test_ok_field_is_protocol_by_default_and_raw_opts_out`
  (the old name states the F08 contract, so keeping it would lie
  about what the test proves). Now asserts both halves of CR-10:
  the undeclared `"data"` tool's `{"ok": False, ...}` is a typed
  `Err` (`code == "tool.error"`, message `"just a data row"`), and
  a second tool with `result_protocol="raw"` returning the same
  dict passes through as plain data (`out.ok`, value is the dict).
  The `raw` half is what proves the opt-out mechanism the old test
  only gestured at.

### 2. New test: the nested-OpResult defence in depth

- `test_nested_opresult_partial_is_not_memoized` — a tool returning
  `OpResult.success(OpResult.partial(...))` (a malformed nested
  return) yields `Ok` whose value is the partial `OpResult`, and
  the second call with the same idempotency key re-executes
  (`len(calls) == 2`) instead of replaying a memoized partial.
  This pins the behaviour the idempotency-layer check exists for
  (see §3).

### 3. Four docstrings/comments aligned to CR-10 (`nomorals/tools/registry.py`)

Docstring/comment changes only — verified by inspection of the full
diff: every removed line is docstring or comment text, no production
code line changed, added, or removed.

- `ToolSpec.result_protocol` field comment (~line 268): was "`""`
  = data passed through untouched; `dict_ok` opt-in; a dict that
  merely CONTAINS an `ok` field is data". Now: `dict_ok` is the
  DEFAULT for a dict carrying an `ok` key; `"dict_ok"` declares it
  explicitly (redundant but kept); `"raw"` is the only opt-out;
  `""` is the default-on behaviour, not raw data; `OpResult`
  returns are translated independently of this field.
- `OpResult` class docstring (~line 2919): was "`partial` →
  `Ok(self)`". Now "`partial` → `Err` with code
  `tool.result_partial` (CR-10: partial is NOT success)".
- `_translate_result` docstring (~line 4860): was "a tool
  registered with `result_protocol="dict_ok"` speaks the legacy
  dict protocol … Every other value — including dicts that merely
  contain an `ok` field — is data". Now states the CR-10 rules:
  `success → Ok(value)`; `partial → Err(tool.result_partial)`;
  `failed`/`uncertain → typed Err`; dict with an `ok` key is
  protocol by default, `"dict_ok"` redundant, `"raw"` the only
  opt-out.
- Idempotency-layer comment (~line 5383): see §4 — kept, annotated.

### 4. The idempotency partial check — verdict: NOT dead, kept

Slice 101 called the check at `registry.py:5383-5386` dead code
under CR-10:

```python
if outcome.ok and not (
        isinstance(outcome.value, OpResult)
        and outcome.value.status != "success"):
    self._idempotency_store(...)
```

**Independent verification (probe
`~/workspace/cap-sweep-scratch/s102/probe_partial_check.py`,
run against the worktree copy, before and after the edits —
identical output):**

- `_call_inner` is the single dispatch funnel; every tool result
  passes through `_translate_result` (`registry.py:4664`), and
  `_translate_result` never returns `Ok(OpResult)` for a top-level
  `OpResult` — `success` returns `Ok(result.value)`, partial /
  failed / uncertain return `Err`. So a plain partial arrives at
  the check as `Err`, `outcome.ok` is False, and the record is
  skipped on the first conjunct alone. The Err path — not this
  check — is what keeps plain partials unmemoized (probe path 1:
  two calls, two executions, both `Err(tool.result_partial)`).
- The check is therefore unreachable for every well-formed return.
  It IS reachable for exactly one shape: a nested return,
  `OpResult.success(OpResult.partial(...))`, where
  `_translate_result` returns `Ok` whose value is the non-success
  `OpResult` (probe path 2: first call `Ok`, value is an `OpResult`
  with status `"partial"`; second call re-executes, `calls == 2` —
  the check fired and withheld the record). No production tool
  returns `OpResult` at all (grep: no `OpResult` use in
  `nomorals/` outside `registry.py`), let alone a nested one, so
  the shape is malformed-only — but the check is the ONLY thing
  stopping that nested partial from being memoized as a terminal
  success (without the `isinstance` clause, `outcome.ok` is True
  and the record would be stored and replayed).
- Control (probe path 3): a plain `OpResult.success` is memoized
  (`calls == 1`), so the check does not interfere with normal
  success memoization.

**Verdict: strict unreachability could NOT be proved, so the code
stays** (per the slice brief: do not remove production logic on an
unproven claim). The comment is now annotated honestly as
defence-in-depth for the nested-OpResult shape, citing the probe,
instead of the old bare "a partial OpResult is not a finished
effect" which read as if plain partials still arrived as `Ok`.
The new `test_nested_opresult_partial_is_not_memoized` pins the
behaviour so a later removal attempt fails loudly.

## Survey for other dependents

- **Test suite:** grep for `OpResult` / `result_protocol` /
  `result_partial` across `tests/` finds, besides the two
  re-pinned tests and the three CR-10 tests: explicit
  `result_protocol="dict_ok"` declarations in
  `tests/test_deadthings_jobs.py:616` (browser stub) and
  `tests/test_tool_registry_routine.py` (several tick tools) —
  explicit declarations, still valid under CR-10 (redundant but
  kept), no F08 semantics asserted, no change needed;
  `tests/test_triggers_standalone.py:195` asserts a fake
  registry records `"dict_ok"` for the trigger tool's declaration
  — a declaration check, not a translation-contract assertion, no
  change needed; `tests/test_registry_failures.py:103` only checks
  `"OpResult"` is exported in `__all__`. No other test asserts
  partial → Ok or dict-`ok`-field-as-plain-data-by-default.
  No production code outside `registry.py` uses `OpResult`.
- **`docs/`:** grep for `result_protocol` / `OpResult` finds only
  `docs/CAPS_SWEEP_SLICE101.md` — the diagnosis record of the
  contradiction itself. It is a historical slice record, not a
  statement of the live contract, so it is left as written; this
  document supersedes it as the adjudication record.

## Fail-on-base — stated honestly

- The OLD versions of the two F08 tests fail on base `eaa8a377`
  for the diagnosed reason (recorded in Baseline above).
- The NEW re-pinned versions pass on base too — verified
  directly, not assumed: the new test file was copied into a
  detached temp worktree at base `eaa8a377` (removed afterwards)
  and run there: **11 passed**. That is expected and honest: the
  slice changes no production behaviour (docstrings/comments
  only), and the new tests pin CR-10 behaviour production already
  implemented. No claim is made that the new tests fail on base.

## After

### `tests/test_batchb_registry_identity.py`: 11 passed / 0 failed

(10 original tests — both F08 tests now pass — plus the new
nested-OpResult test.) Failure-name diff before/after: exactly the
2 fixed names removed, zero new failures.

### CR-10 tests: 3/3 passing — unchanged

`3 passed in 1.12s` after the edits.

### Order dependence

File run in reverse order (all 11 node ids reversed on the command
line): same result — 11 passed. No order dependence.

### Neighbours after: 111 passed / 4 failed, 115 total — unchanged

Failure-name lists before/after diffed and identical — the same 4
known leftovers as at base (see Baseline). Zero new failures.

### Ruff

`ruff check` on the two touched files, before (HEAD copies) and
after: **2 findings both times, identical** — B905 `zip()` without
an explicit `strict=` (`registry.py:4339`) and SIM102 nested `if`
(`registry.py:4900` after / `4888` before — the line number moved
with the docstring edits; same finding). Both pre-existing, both
outside this slice's scope, untouched.

## Boot check

`python -m nomorals doctor` in an isolated fresh `NM_HOME`
(`~/workspace/cap-sweep-scratch/s102/nm_home`,
`PYTHONPATH=<worktree>`, `TMPDIR=<scratch>/tmp`, `timeout 600`):
exit **0** — doctor completed in ~5 minutes (single attempt, no
infra kill this time). `NoMorals Core 0.1.0 profile=workstation`;
database schema v0 (latest v96, 96 pending, read-only — `nm doctor
--migrate` applies), 0 tables, integrity ok; executor 3 process
workers, pools on; disk 93.6GB free. Same warnings as slice 101:
scripted-mock LLM provider (no `NM_LLM_PROVIDER` configured),
native libs missing (`libvecsim.so`, `libmlptrain.so`, `libbpe.so`,
`libmemextract.so` — pure-Python fallback), optional packages
missing with fallbacks (`yt_dlp`, `torch`, `transformers`,
`huggingface_hub`, `peft` — `numpy` and `PIL` present); external
binaries present (`ffmpeg`, `ffprobe`, `git`, `bwrap`, `unshare`)
except `yt-dlp` and `llama-server`; pairing-page rungs api-page ✓ /
in-chat ✓ / php-web ✗ (no PHP runtime); reverse-engineering
engines mixed (elf/pe/mach-o/strings/rizin/traffic-native/
mitm-addon/re-missions/dynamic-sandbox ✓; temurin-jdk/ghidra/
unblob/binwalk/tshark/frida/gdb ✗, all provision-on-demand). No
"Devon: ready" — doctor is a health report, not a boot, and it
never prints that; nothing here claims ready.

## Leftovers

1. The four slice-99/100 neighbour leftovers (listed in Baseline)
   — untouched, out of scope:
   `test_shift_job_idempotent_and_stale_replaced` (`ensure_job`
   identity), `test_3_settings_carry_location_defaults` (Lagos
   default), `test_9_boomplay_search_live` (live site),
   `test_16_layering_green` (`games.ambitious -> limits` import).
2. The two pre-existing ruff findings in `registry.py` (B905,
   SIM102) — out of scope, left for a lint pass.
3. The F08/CR-10 contradiction itself is now closed: CR-10
   governs, recorded here. No further adjudication is owed; the
   only remaining F08 trace is the historical slice-101 diagnosis
   doc, deliberately left as written.
