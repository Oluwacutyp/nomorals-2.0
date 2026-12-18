# Slice 81 — grant fixture contexts the owner capabilities (fix `test_vision.py` policy denials)

Base: `6b2e9a5` (slice 80 head), branch `feat/games-classes-improve-slice81`,
worktree `~/workspace/nomorals-2.0-gc-s81`. `git status` clean at the base
before editing; no push, no merge, no rebase, no stash.

## The leftover (from slice 80)

Slice 80's doc listed the same fixture/gating defect in `tests/test_vision.py`
(4 tests, same denial class, pre-existing on the base) as a follow-up. This
slice applies the same fix there.

## Baseline failures (pristine base, shared venv `~/.venv-s10`)

`tests/test_vision.py`: **37 collected, 16 failed / 21 passed**
(log `~/workspace/cap-sweep-scratch/s81/base_vision.log`).

The 4 in-scope tests, with exact denial messages:

| Test | Denial |
| --- | --- |
| `ScreenshotGateTests::test_allowed_with_both_gates` | `AssertionError: False is not true : actor 'cli' lacks 'model.call'` |
| `ScreenshotGateTests::test_refused_without_per_call_confirm` | `AssertionError: 'confirm' not found in "actor 'cli' lacks 'model.call'"` |
| `ScreenshotGateTests::test_refused_without_setting` | `AssertionError: 'disabled' not found in "actor 'cli' lacks 'model.call'"` |
| `RegisteredToolTests::test_vision_read_text_tool` | `AssertionError: False is not true : actor 't' lacks 'model.call'` |

Note the two refusal tests failed *for the wrong reason* on the base: the
call was denied at the policy gate before the screenshot-gate logic
(`allow_screenshot` / per-call `confirm`) ever ran, so their assertions on
`"disabled"` / `"confirm"` could not match. The denial masked the real
gate behaviour — the same masking slice 80 found with
`test_outpaint_unknown_direction_rejected`.

## Gating chain confirmed for this file

Identical to slice 80's diagnosis, verified against this file:

1. `tests/test_vision.py::_context` (lines 69–75) built a bare
   `SimpleNamespace(settings=..., router=..., extras=...)` with **no
   `capabilities`**. Every context in the file flows through this one
   factory — both registry helpers (`ScreenshotGateTests._registry`,
   `RegisteredToolTests._registry`) call `_context(router)` and hand the
   result to `ToolRegistry(context=ctx)`.
2. `ToolRegistry`'s default-grant mode is `"context"`
   (`nomorals/tools/registry.py:3024`); a context with no `capabilities`
   resolves to `CapabilitySet.none()` (`registry.py:3025`, and the CR-7
   comment at `registry.py:2956-2962`: "a bare registry with no
   context/capabilities stays deny-closed").
3. Every capability-bearing `reg.call` therefore died at the policy gate
   with `actor 'cli'/'t' lacks 'model.call'`.
4. Production's owner context is the other side: `AgentContext`
   (`nomorals/agents/context.py:83`) defaults to
   `capabilities: CapabilitySet = field(default_factory=CapabilitySet.all)`.
   The fixtures simply didn't model it.

## The fix

`tests/test_vision.py` only — no production code changed, no assertion
changed, no cap/limit touched:

- Import `CapabilitySet` from `nomorals.core.policy`.
- Add `capabilities=CapabilitySet.all()` to the single shared `_context`
  factory, with a comment citing the chain above and slice 80.

The full owner grant (not a minimal subset) is used for the same reason
slice 80 gave: nested builder calls can only inherit the context grant.
Because every context in the file flows through `_context`, the one edit
covers both registry helpers. Direct `V.*` calls elsewhere in the file
never pass through the registry gate, so the grant is inert for them.

No masked failure underneath: all 4 tests now pass their *real*
assertions — the refusal tests match `"disabled"` / `"confirm"` from the
actual screenshot-gate errors, the allowed test asserts `outcome.ok` and
`source == "screenshot"`, and the read-text test asserts `"text"` and
`"confidence_note"` in the returned value.

## After results

`tests/test_vision.py`: **37 collected, 12 failed / 25 passed**
(log `~/workspace/cap-sweep-scratch/s81/after_vision.log`).
16 → 12 failed; the FAILED-set diff is exactly the 4 in-scope tests, and
the error-signature diff is exactly the 4 removed denial errors — nothing
else moved.

The 4 in-scope tests alone:
`ScreenshotGateTests` + `RegisteredToolTests::test_vision_read_text_tool`
— **4 passed, 0 failed**.

## Neighbouring vision/image/caption files

Same 16 files slice 80 used (`test_vision.py`,
`test_vision_audit_fixes.py`, `test_vision_seer.py`,
`test_vision_stack.py`, `test_vision_sweep.py`, `test_vision_native.py`,
`test_gapfix_vision_fusion.py`, `test_captions.py`,
`test_caption_vision_voices.py`, `test_gapfix_wordcaptions.py`,
`test_image_command.py`, `test_image_router.py`,
`test_image_document.py`, `test_media_gen.py`,
`test_gapfix_braindispatch.py`, `test_gapfix_braindispatch2.py`):

- Baseline on the pristine base (throwaway worktree at `6b2e9a5` in
  `~/workspace/cap-sweep-scratch/s81/pristine/`): **23 failures**
  (log `~/workspace/cap-sweep-scratch/s81/neighbours_base.log`).
- After the fix: **19 failures**
  (log `~/workspace/cap-sweep-scratch/s81/neighbours_after.log`).
- The FAILED-set diff is exactly the 4 in-scope tests. Zero neighbour
  regressions, as expected: this slice touches only `test_vision.py`.

## Boot check

`python -m nomorals doctor` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s81/nmhome`): **exit 0**
(log `~/workspace/cap-sweep-scratch/s81/doctor.log`).
It prints the doctor report (NoMorals Core 0.1.0, profile=workstation,
database schema v0 with 96 pending in the fresh home, disk ok,
optional-package/binary/native-accelerator tables). `doctor` does NOT
print "Devon: ready" — no ready claim is made. It warns no LLM provider
is configured, so Devon runs on the scripted mock provider in this VM,
as usual here.

## Ruff

`ruff check tests/test_vision.py`: **4 findings before, 4 after** — the
same pre-existing findings (B017 blind `Exception` assert, F401 unused
`json` import, I001 unsorted import block, UP035 `Sequence` from
`typing` instead of `collections.abc`). No new findings introduced. (The
I001 was already present before this change; the added
`from nomorals.core.policy import CapabilitySet` line itself sits in
correct alphabetical position.)

## Leftovers (not widened here, per scope)

1. **12 remaining failures in `tests/test_vision.py`** — different,
   pre-existing causes, identical error signatures before/after
   (verified by diffing the `^E ` error lines):
   - `RouterVisionTests` ×2 — `ModelError not raised` /
     `False is not true` (routed model returns empty / no dispatch).
   - `DescribeTests` ×4 — `'' != '[stub] a red square'`,
     `IndexError: list index out of range` ×2 (stub never called —
     `stub.seen` empty), `0 != 1` (cache test: first describe produced
     nothing to cache).
   - `IdentityPassthroughTests` ×2 — `IndexError` (stub never called).
   - `ReadTextTests` ×1 — `'' != 'INVOICE #123\nTotal: $45.00'`.
   - `LocateTests` ×2 — `KeyError: 'x'` / `False is not true` (stub
     never called).
   - `CompareTests` ×1 — `'extra tree' not found in ''`.
   These tests call `V.*` directly (no registry, no policy gate), so
   the fixture-capabilities defect cannot be their cause; the stub
   provider is never invoked (empty results / empty `stub.seen`). The
   router log line in the run — "LLM router built with no daily budget
   configured (budget_mode='required'): dispatches to spendable
   providers will return a typed budget error until a budget is set" —
   is a candidate lead for a follow-up slice, but it was not diagnosed
   here. None of these is a `python-docx` issue: `test_vision.py`
   imports no docx module.
2. **19 remaining neighbour failures** across the other 15 files —
   identical before/after (see neighbour diff above); pre-existing,
   different causes (same set slice 80 recorded).
3. **Same fixture defect in other files, if any** — not surveyed beyond
   the 16 neighbour files; any occurrence elsewhere is a follow-up,
   not widened here.
