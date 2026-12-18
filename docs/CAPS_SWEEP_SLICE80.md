# Slice 80 — policy denials in the vision/image fixtures

## Scope

Fix the policy denials in `tests/test_image_pass36.py` and
`tests/test_gapfix_visiondoc.py` only. Slice 79 reported these as the
reason 7 `test_image_pass36.py` tests and 6 non-handler
`test_gapfix_visiondoc.py` tests fail on the base, and why the `/look`
stub was masked.

## Baseline (pristine base feda3a9, shared venv ~/.venv-s10)

41 tests total (15 in `test_image_pass36.py`, 26 in
`test_gapfix_visiondoc.py`): **15 failed, 26 passed**.
Log: `~/workspace/cap-sweep-scratch/s80/base_both.log`.

14 of the 15 failures are the same policy denial; the 15th is a
different, environmental failure (see below).

### `test_image_pass36.py` — 7 failures, all policy denials

| test | denial |
|---|---|
| `test_vision_screen_returns_look_contract` | `actor 'system' lacks 'model.call'` |
| `test_control_look_end_to_end` | `actor 'system' lacks 'fs.write'` |
| `test_tool_generate_writes_into_out_dir` | `actor 'system' lacks 'fs.write'` |
| `test_outpaint_direction_reaches_studio` | `actor 'system' lacks 'fs.write'` |
| `test_vision_to_base64_labels_jpeg_as_jpeg` | `actor 'system' lacks 'fs.read'` (outcome not ok) |
| `test_vision_to_base64_labels_png_as_png` | `actor 'system' lacks 'fs.read'` (outcome not ok) |
| `test_vision_to_base64_fallback_mime_for_unknown_bytes` | `actor 'system' lacks 'fs.read'` (outcome not ok) |

### `test_gapfix_visiondoc.py` — 8 failures, 7 policy denials + 1 environmental

| test | failure |
|---|---|
| `test_picture_to_document_end_to_end_word` | `ToolError: the document_word builder failed: actor 'system' lacks 'fs.write' — no document was made` |
| `test_picture_to_document_explicit_format_skips_choice` | `ToolError: the document_html builder failed: actor 'system' lacks 'fs.write'` |
| `test_picture_to_document_rejects_invented_number` | `ToolError: the document_text builder failed: actor 'system' lacks 'fs.write'` |
| `test_picture_to_document_multi_picture_one_document` | `ToolError: the document_text builder failed: actor 'system' lacks 'fs.write'` |
| `test_vision_document_tool_returns_text_and_listing_no_file` | `CapabilityDenied: actor 'system' lacks 'model.call'` |
| `test_handler_document_branch_sends_file` | `KeyError: 'path'` — downstream: no file was built/sent because the builder call was denied `fs.write` |
| `test_handler_read_text_delivers_document` | `KeyError: 'path'` — same downstream cause |
| `test_word_builder_makes_real_table` | **NOT a policy denial**: `ModuleNotFoundError: No module named 'docx'` — `python-docx` is absent from the shared venv (see Leftovers). Slice 79's "6 non-handler" count lumped this one in with the denials; it is a different root cause. |

## The gating mechanism

Chain, verified by reading the code and the failure traces:

1. **Which fixture builds the runtime/actor.** Both files build a bare
   `SimpleNamespace` as the registry context and never give it
   capabilities:
   - `test_image_pass36.py::_vision_registry` — `SimpleNamespace(router=...,
     settings=..., extras={})`, then `reg = ToolRegistry()` with
     `reg.context = context` afterwards.
   - `test_image_pass36.py::test_tool_generate_writes_into_out_dir`,
     `test_outpaint_direction_reaches_studio`,
     `test_outpaint_unknown_direction_rejected` — each builds its own
     `SimpleNamespace` context the same way.
   - `test_gapfix_visiondoc.py::_ctx` — `SimpleNamespace(settings=...,
     router=...)`, passed as `ToolRegistry(ctx)`; `_registry` and
     `_handler_fixture` both build on it.
   - Every `reg.call(...)` in these tests passes no explicit
     `capabilities`, and the actor defaults to `"system"`.
2. **Which policy/capability check denies.**
   `ToolRegistry.call` (`nomorals/tools/registry.py`, default-grant
   resolution): with `capabilities=None` and the default
   `default_grant_mode="context"`, the grant is taken from
   `self.context.capabilities`; a context with no `capabilities`
   attribute (or one that is not a `CapabilitySet`) resolves to
   `CapabilitySet.none()`. The fixture contexts also carry no
   `policy`, so the grant-only branch fires:
   `elif self.enforce and spec.capability ... and not
   grant.grants(spec.capability)` → `CapabilityDenied(f"actor
   {actor!r} lacks {spec.capability!r}")`.
   The nested path is the same grant: `picture_to_document`
   (`nomorals/tools/vision_document.py:653`) invokes the builder
   through `registry.call(...)` with no explicit capabilities, so
   the nested call inherits the (empty) context grant and dies on
   `fs.write`; the handler tests fail downstream with `KeyError:
   'path'` because no file was ever produced.
3. **What capability the test's actor actually needs.** The tools
   under test legitimately need `model.call` (`vision_screen`,
   `vision_document`), `fs.read` (`vision_screen`,
   `vision_to_base64`) and `fs.write` (`image_generate`,
   `image_outpaint`, the `document_*` builders) — exactly the
   capabilities declared on those tool specs
   (`nomorals/tools/vision.py`, `nomorals/tools/vision_document.py`,
   `nomorals/tools/media_gen.py`).

## Root cause — the fixtures were wrong, not production

Production's owner context already carries the full grant:
`AgentContext.capabilities` defaults to `CapabilitySet.all()`
(`nomorals/agents/context.py:83`), and the registry's own docstring
says "the owner context Devon runs under carries
`CapabilitySet.all()`". The fixtures modelled a bare, deny-closed
registry instead of the owner context Devon actually runs under —
they predate (or never caught up with) the CR-7 "context"
default-grant mode, under which a context with no capabilities is
deny-closed *by design*.

No production change was needed, and none was made: loosening the
registry default (e.g. defaulting a capability-less context to
`all`) would open the deny-closed posture CR-7 deliberately built
for bare registries, and the denial is the correct behaviour for a
context that genuinely holds no grant. The policy gate itself stays
covered by dedicated registry tests
(`tests/test_audit_fix_registry.py` asserts denials with explicit
narrow grants), so granting the fixture context does not weaken
any policy coverage. No test assertion was changed, deleted, or
softened.

## The fix

Give each fixture context the owner grant, mirroring production:

- `tests/test_image_pass36.py`:
  - `_vision_registry`: `capabilities=CapabilitySet.all()` on the
    context (fixes 5 tests: `vision_screen`, `/look` end-to-end, 3×
    `vision_to_base64`).
  - `test_tool_generate_writes_into_out_dir`,
    `test_outpaint_direction_reaches_studio`,
    `test_outpaint_unknown_direction_rejected`: same on their local
    contexts.
- `tests/test_gapfix_visiondoc.py`:
  - `_ctx`: `capabilities=CapabilitySet.all()` (fixes every
    registry/handler test built on it).

`CapabilitySet.all()` — not a minimal per-tool subset — is the
faithful model: it is exactly what production's `AgentContext`
carries by default, and the nested builder calls inside
`picture_to_document` can only inherit the context grant (they call
`registry.call` with no explicit capabilities), so a per-call grant
at the top level could not reach them. The grant is scoped to the
test fixtures' actor only; no production grant, role, or policy rule
changed. No cap/limit was touched, so the unlimited-default
convention is not engaged.

Also fixed as part of the same defect class in the same file:
`test_outpaint_unknown_direction_rejected` passed on the base for
the wrong reason — the call was denied at the policy gate before
direction validation ever ran. With the grant it now passes on the
real validation path (`direction="sideways"` rejected by the tool).

## After results

Same 41 tests, shared venv: **4 failed, 37 passed**
(log `~/workspace/cap-sweep-scratch/s80/after_both.log`).
11 of the 14 policy-denial failures are fixed. The 4 remaining
failures are all the `python-docx` environment gap, not denials:

| test | now fails with |
|---|---|
| `test_word_builder_makes_real_table` | `ModuleNotFoundError: No module named 'docx'` |
| `test_picture_to_document_end_to_end_word` | `ToolError: ... rendering .docx requires the optional 'python-docx' package` |
| `test_handler_document_branch_sends_file` | `KeyError: 'path'` (no .docx could be rendered) |
| `test_handler_read_text_delivers_document` | `KeyError: 'path'` (same) |

Proof the remaining 4 are purely environmental: re-running both
files under system python (which has `python-docx` 1.1.0) with the
same fix gives **41 passed, 0 failed**
(log `~/workspace/cap-sweep-scratch/s80/after_syspython.log`).

## Neighbouring vision/image/caption files

16 files run after the fix
(`test_vision.py`, `test_vision_audit_fixes.py`,
`test_vision_seer.py`, `test_vision_stack.py`,
`test_vision_sweep.py`, `test_vision_native.py`,
`test_gapfix_vision_fusion.py`, `test_captions.py`,
`test_caption_vision_voices.py`, `test_gapfix_wordcaptions.py`,
`test_image_command.py`, `test_image_router.py`,
`test_image_document.py`, `test_media_gen.py`,
`test_gapfix_braindispatch.py`, `test_gapfix_braindispatch2.py`):
**23 failures** — and the identical 23 failures on the pristine
base (measured in a throwaway worktree at feda3a9,
`~/workspace/cap-sweep-scratch/s80/pristine/`,
log `~/workspace/cap-sweep-scratch/s80/neighbours_base.log` vs
`neighbours_after.log`; the FAILED sets diff empty). Zero neighbour
regressions, as expected: this slice touches only the two test
files.

## Boot check

`python -m nomorals doctor` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s80/nmhome`):
**exit 0** (log `~/workspace/cap-sweep-scratch/s80/doctor.log`).
It prints the doctor report (NoMorals Core 0.1.0, profile=workstation,
database schema v0 with 96 pending in the fresh home, disk ok,
optional-package/binary/native-accelerator tables). `doctor` does
NOT print "Devon: ready" — no ready claim is made. Note: it warns
no LLM provider is configured, so Devon runs on the scripted mock
provider in this VM, as usual here.

## Ruff

`ruff check` on the two touched files: **7 findings before, 7 after**
— the same pre-existing findings (import-block sorting, unused
imports: `os`, `pytest` in `test_image_pass36.py`, and the local
`ToolRegistry` imports inside `test_control_look_end_to_end`,
`test_tool_generate_writes_into_out_dir`,
`test_outpaint_direction_reaches_studio`,
`test_outpaint_unknown_direction_rejected`); only line numbers
shifted. No new findings introduced.

## Leftovers (not widened here, per scope)

1. **`python-docx` missing from the shared venv ~/.venv-s10.**
   `python-docx` 1.1.0 is installed for system python but absent
   from the venv, so the 4 remaining tests above fail there and pass
   under system python. The repo's document builders declare it an
   optional dependency (`rendering .docx requires the optional
   'python-docx' package`), but the tests need it. Fixing it means
   provisioning the package into the venv (or the repo's test
   environment) — an environment step, not a code change, and out of
   this slice's policy-denial scope.
2. **Same fixture/gating defect in `tests/test_vision.py` (4 tests,
   same denial class, pre-existing on the base):**
   - `ScreenshotGateTests::test_allowed_with_both_gates` —
     `actor 'cli' lacks 'model.call'`
   - `ScreenshotGateTests::test_refused_without_per_call_confirm` —
     `actor 'cli' lacks 'model.call'`
   - `ScreenshotGateTests::test_refused_without_setting` —
     `actor 'cli' lacks 'model.call'`
   - `RegisteredToolTests::test_vision_read_text_tool` —
     `actor 't' lacks 'model.call'`
   These are the same wrong-side defect (fixture contexts without
   the capabilities the tools need) in another file; a follow-up
   slice can apply the same fixture-grant fix there. The other 19
   neighbour failures are different, pre-existing causes (e.g.
   `test_compare_side_by_side`: `'extra tree' not found in ''`;
   several `IndexError`/`KeyError`/assertion failures in
   `test_vision.py`, `test_vision_native.py`,
   `test_gapfix_vision_fusion.py`,
   `test_caption_vision_voices.py`,
   `test_gapfix_braindispatch.py`) — also pre-existing on the base,
   listed here only as observed, not diagnosed.
