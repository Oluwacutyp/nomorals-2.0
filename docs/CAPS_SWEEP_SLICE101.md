# CAPS SWEEP — Slice 101

## Focus

`tests/test_batchb_registry_identity.py` fails 8/10 at base `97bc1152`
(slice 100). Slice 100 fixed the registration side (CR-7 strict
`capability_mode`: the `"effect"` / `"slow"` / `"flaky"` stubs declare
`capability="fs.write"` / `"net.out"` / `"fs.read"`); this slice
diagnoses the call-time side.

## Baseline (re-measured at base `97bc1152`, not trusted from memory)

Worktree copy verified before trusting any result:
`nomorals.__file__` = `/home/hatch/workspace/nomorals-2.0-gc-s101/nomorals/__init__.py`
(`PYTHONPATH=<worktree>`, `~/.venv-s10/bin/python`).

### `tests/test_batchb_registry_identity.py`: 2 passed / 8 failed

Passing at base:

- `test_stale_claim_is_reported_uncertain_never_reexecuted`
- `test_fresh_foreign_claim_waits_then_reports_uncertain`

Failing at base — every one with a call-time grant denial
(`policy.denied`), i.e. slice 100's "same sorted failure list, cause
is call-time grant" re-measures exactly:

| test | base error |
|---|---|
| `test_record_is_published_before_the_reservation_is_released` | `entered.wait(timeout=10)` is False — the effect never ran, so the blocking store was never entered. Underneath: `actor 'alice' lacks 'fs.write'` |
| `test_second_registry_instance_cannot_duplicate_a_claimed_key` | `started.wait(timeout=10)` is False — same cause, `actor 'alice' lacks 'fs.write'` |
| `test_failed_call_frees_the_key_for_a_retry` | second call is `Err(policy.denied: actor 'alice' lacks 'fs.write')` |
| `test_dict_protocol_failure_is_typed_and_not_memoized` | `first.error.retryable` is False — `Err(policy.denied: actor 'a' lacks 'net.out')` |
| `test_opresult_partial_is_typed_and_not_a_terminal_success` | `first.ok` is False — `Err(policy.denied: actor 'a' lacks 'net.out')` |
| `test_opresult_failed_and_uncertain_become_typed_errors` | `'no such dataset' in "actor 'a' lacks 'net.out'"` |
| `test_ok_field_is_plain_data_without_the_protocol` | `out.ok` is False — `Err(policy.denied: actor 'a' lacks 'fs.read')` |
| `test_real_accounts_tool_failure_is_not_a_success` | `'provider down' in "actor 'a' lacks 'net.out'"` |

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

## Diagnosis

### The shared root (6 of 8): the test actors hold no grant

`ToolRegistry.call()` takes `capabilities: CapabilitySet | None`
(`nomorals/tools/registry.py:5270`) and `_call_inner` denies the call
when the grant does not cover the tool's declared capability
(`registry.py:4622`). Under strict `capability_mode` (the default) a
bare registry with no context carries an empty grant — deny-closed.
Every failing test calls with `actor="alice"` / `actor="a"` and no
`capabilities=`, so the grant gate fires before the tool body ever
runs. The declarations themselves are honest in all six cases, so the
fix is the minimal honest grant at each call site, not a declaration
change and not a gate change:

- `"effect"` / `"slow"` / `"flaky"` (F01) declare `fs.write` — the
  stubs mutate state (append to `calls`); same capability the
  identical sibling stubs carry in `test_fix17_weaknesses.py`
  (`:40`, `:90`, `:134`, slice-100 convention).
- `"flaky"` / `"partial"` / `"failed"` / `"uncertain"` (F08) declare
  `net.out` — dict-protocol / OpResult stubs standing in for
  network tools.
- `"data"` declares `fs.read` — a plain-data read stub.
- The real `"temp_email"` declares `Capability.NET_OUT`
  (`nomorals/tools/accounts.py:335`); it hits 1secmail/GuerrillaMail
  over the network, so `net.out` is honest.

The convention used is the suite-wide one for a minimal grant at the
call site — `capabilities=CapabilitySet.of("<declared cap>")` (e.g.
`tests/test_gapfix_pumpdesk_board.py:294` uses
`CapabilitySet.of("db.read")`). Deliberately NOT used:

- `CapabilitySet.all()` — a blanket grant would hide a wrong
  declaration.
- `ToolRegistry(enforce=False)` (the neighbouring
  `test_fix17_weaknesses.py` tests 13/14 do this) — that bypasses the
  call-time policy gate in the test entirely; these tests should keep
  exercising the gate with the exact grant the tool needs.
- No change to either CR-7 gate, no default capability, no mode
  switch, no production grant.

### Why the other two tests pass at base

`test_stale_claim_is_reported_uncertain_never_reexecuted` and
`test_fresh_foreign_claim_waits_then_reports_uncertain` pass because
`call()` checks the seeded idempotency claim and returns
`tool.idempotency_uncertain` *before* `_call_inner` runs the grant
check (`registry.py:5360-5380` claim path precedes the `_call_inner`
grant gate). They never reach the gate — they pass for a reason
unrelated to grants, and needed no change.

### The second root (2 of 8): F08 vs CR-10 contract contradiction

Once the grant is supplied, six tests pass and two fail on a different
cause — the result-translation contract in
`ToolRegistry._translate_result` (`nomorals/tools/registry.py:4860`).
These two do NOT share the grant root, so per the slice brief they
are diagnosed here and left as leftovers, not fixed by trading one
file's failures for another's.

**`test_opresult_partial_is_typed_and_not_a_terminal_success`**
expects `OpResult.partial(...)` → `Ok(OpResult)` (`first.ok`,
`first.value.status == "partial"`, second call re-executes because a
partial is not a terminal success). Production returns
`Err(tool.result_partial: 2 of 5 sources answered)`.

**`test_ok_field_is_plain_data_without_the_protocol`** expects a dict
`{"ok": False, "error": "just a data row"}` returned with NO
`result_protocol` declared → plain data (`out.ok`, value is the dict).
Production returns `Err(tool.error: just a data row)`.

The F08 side (this file) is backed by three docstrings that all say
the same thing:

- `OpResult` class docstring (`registry.py:2909`): `partial` →
  "`Ok(self)` — the caller sees the degraded state in the type;
  never memoized as a terminal success".
- `ToolSpec.result_protocol` field docstring (`registry.py:270`):
  `""` = "the return value is data, passed through untouched.
  … Opt-in per tool: an arbitrary dict that merely CONTAINS an `ok`
  field is data, never a protocol."
- `_translate_result` docstring (`registry.py:4860`): "Every other
  value — including dicts that merely contain an `ok` field — is data
  and passes through untouched."

The `call()` idempotency code agrees with F08: it treats a partial as
non-terminal by checking `isinstance(outcome.value, OpResult) and
outcome.value.status != "success"` (`registry.py:5383-5386`) — a
check that is dead code if partial always arrives as `Err`.

The CR-10 side is backed by production code plus three passing tests
in `tests/test_audit_fix_registry.py` (§ "CR-10: result translation"):

- `test_partial_opresult_is_err_not_ok` — partial → `not outcome.ok`
- `test_dict_ok_false_is_err_by_default` — `{"ok": False}` with NO
  `result_protocol` → `not outcome.ok`
- `test_dict_ok_true_is_ok` — `{"ok": True}` → ok

and the two inline comments in `_translate_result`:

- "CR-10: partial is NOT success — Err/uncertain, never Ok, never
  memoised as a terminal success." (`registry.py:4873`)
- "CR-10: dict_ok is the default for a dict carrying an `ok` key
  (result_protocol=`dict_ok` is now redundant but kept);
  result_protocol=`raw` opts a tool out explicitly."
  (`registry.py:4885`)

History: both CR-10 lines come from one bulk commit,
`73e1daf7 "Fix audit 2026-12-09"` (2026-12-10), which is NEWER than
this file's last touch (`e6a9545e`, 2026-12-08). CR-10 overrode the
F08 contract after these tests were written, changed the code and
added its own tests, but left the F08-facing docstrings (and the
idempotency-layer partial check) contradicting the new behaviour. No
test anywhere else pins `tool.result_partial`, and no doc in `docs/`
records a CR-10 rationale.

Same inputs, opposite expected outputs, no distinguishing factor in
the tool spec (both sides register with no `result_protocol` and call
without distinguishing flags): the two contracts cannot both hold in
one `_translate_result`. Flipping production to F08 would break the
two passing CR-10 tests — a zero-sum trade, not a fix — and deciding
which contract governs is a design decision above this slice's scope.
Left as leftovers (see below).

## What changed

One file, test-only: `tests/test_batchb_registry_identity.py`.

- Import: `CapabilitySet` added to the `nomorals.tools.registry`
  import.
- Each of the 8 previously-failing call sites now passes the minimal
  honest grant matching the tool's declared capability:
  `capabilities=CapabilitySet.of("fs.write")` (F01 `"effect"` /
  `"slow"` / `"flaky"`, 5 call sites), `CapabilitySet.of("net.out")`
  (F08 `"flaky"` / `"partial"` / `"failed"` / `"uncertain"` and the
  real `"temp_email"`, 7 call sites),
  `capabilities=CapabilitySet.of("fs.read")` (`"data"`, 1 call site).
- No production code touched. No gate weakened. No declaration
  changed. The two claim-path tests were already passing and are
  unchanged.

## After

### `tests/test_batchb_registry_identity.py`: 8 passed / 2 failed

Fixed (6):

- `test_record_is_published_before_the_reservation_is_released`
- `test_second_registry_instance_cannot_duplicate_a_claimed_key`
- `test_failed_call_frees_the_key_for_a_retry`
- `test_dict_protocol_failure_is_typed_and_not_memoized`
- `test_opresult_failed_and_uncertain_become_typed_errors`
- `test_real_accounts_tool_failure_is_not_a_success`

Still failing (2) — the CR-10 contradiction, see Diagnosis:

- `test_opresult_partial_is_typed_and_not_a_terminal_success` —
  now `Err(tool.result_partial: 2 of 5 sources answered)`, test
  expects `Ok(OpResult)` with status `"partial"`.
- `test_ok_field_is_plain_data_without_the_protocol` —
  now `Err(tool.error: just a data row)`, test expects `Ok` with the
  dict as plain data.

Failure-name diff before/after: exactly the 6 fixed names removed,
zero new failures.

### Order dependence

File run in reverse order (all 10 node ids reversed on the command
line): same result — 8 passed / 2 failed, same two failures. No
order dependence.

### Neighbours after: 111 passed / 4 failed, 115 total — unchanged

Same 4 known leftovers as at base (see Baseline). Zero new failures.

### Ruff

`ruff check` on the touched file plus its HEAD copy: all checks
passed, 0 findings before and after.

## Boot check

`python -m nomorals doctor` in isolated fresh `NM_HOME`s
(`PYTHONPATH=<worktree>`, `TMPDIR=<scratch>/tmp`):

- Attempt 1: interrupted by a VM/runtime restart after ~3m51s; no
  confirmed result, no output captured (exec log empty). Not counted
  as a pass or a fail.
- Attempt 2 (`timeout 240`): exit **124** — doctor did not finish
  within 240s. Output shows startup progressing, not a completed
  health report: scripted-mock LLM provider warning (no
  `NM_LLM_PROVIDER` configured), native libs missing
  (`libvecsim.so`, `libmlptrain.so`, `libbpe.so`, `libmemextract.so`
  — pure-Python fallback), `kind solver for 'geetest' replaced`,
  `Error Intelligence System initialized`, then `interrupted` by the
  timeout kill. No "Devon: ready" — doctor is a health report, not a
  boot, and it never prints that; nothing here claims ready.
- Attempt 3 (`timeout 600`, fresh home): exit **0** — doctor completed
  in ~4 minutes. `NoMorals Core 0.1.0 profile=workstation`;
  database schema v0 (latest v96, 96 pending, read-only — `nm doctor
  --migrate` applies), 0 tables, integrity ok; executor 3 process
  workers, pools on; disk 93.8GB free; python 3.12.3. Same
  scripted-mock LLM provider warning and native-accelerator
  pure-Python fallbacks as attempt 2; optional packages missing with
  fallbacks (`yt_dlp`, `torch`, `transformers`, `huggingface_hub`,
  `peft` — `numpy` and `PIL` present); external binaries present
  (`ffmpeg`, `ffprobe`, `git`, `bwrap`, `unshare`) except `yt-dlp`
  and `llama-server`; pairing-page rungs api-page ✓ / in-chat ✓ /
  php-web ✗ (no PHP runtime); reverse-engineering engines mixed
  (elf/pe/mach-o/strings/rizin/traffic-native/mitm-addon/re-missions/
  dynamic-sandbox ✓; temurin-jdk/ghidra/unblob/binwalk/tshark/frida/
  gdb ✗, all provision-on-demand). No "Devon: ready" — doctor is a
  health report, not a boot, and it never prints that; nothing here
  claims ready.

## Leftovers

1. **`test_opresult_partial_is_typed_and_not_a_terminal_success`**
   and **`test_ok_field_is_plain_data_without_the_protocol`** — the
   F08 vs CR-10 contract contradiction above. Needs a design
   decision: does `_translate_result` follow F08 (partial →
   `Ok(OpResult)`; dict `ok`-field translated only when
   `result_protocol="dict_ok"` is declared) or CR-10 (partial → Err;
   dict_ok default-on, `raw` opts out)? Whichever side wins, the
   losing tests AND the contradicting docstrings must be updated
   together (`OpResult` docstring, `ToolSpec.result_protocol`
   docstring, `_translate_result` docstring, the CR-10 inline
   comments, and the idempotency-layer partial check at
   `registry.py:5383-5386`, which is dead code under CR-10). A later
   slice should take the decision and update both test files, not
   flip one side silently.
2. The four slice-99/100 neighbour leftovers (listed in Baseline) —
   untouched, out of scope.
