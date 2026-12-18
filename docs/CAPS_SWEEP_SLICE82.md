# Caps sweep — slice 82: the 12 remaining `test_vision.py` failures

Base: `46f3c1b` (slice 81 head). Branch: `feat/games-classes-improve-slice82`.
Scope: the 12 failures slice 81 left in `tests/test_vision.py` only.
Only file changed: `tests/test_vision.py`.

## Before / after

| Suite | Before (base `46f3c1b`) | After |
|---|---|---|
| `tests/test_vision.py` (37 tests) | **12 failed, 25 passed** | **37 passed, 0 failed** |
| Neighbour vision/image/caption files (15 files) | 7 failed | 7 failed — identical FAILED set (see below) |

Full before-failure output: `~/workspace/cap-sweep-scratch/s82/before_failures.txt`.
Probe: `~/workspace/cap-sweep-scratch/s82/probe.py`.
Neighbour log: `~/workspace/cap-sweep-scratch/s82/neighbours_after.log`.

## The 12 failures (verbatim, base)

Every failing test showed the same signature: the routed call returned
empty and the stub provider was never invoked (`stub.seen` empty). The
router warning appeared in every failing test's captured log:

> `LLM router built with no daily budget configured
> (budget_mode='required'): dispatches to spendable providers will
> return a typed budget error until a budget is set (set_daily_budget /
> daily_budget_usd); zero-cost providers (mock) are exempt`

- `RouterVisionTests::test_vision_routes_to_capable_provider` —
  `AssertionError: False is not true` (`resp.ok` False).
- `RouterVisionTests::test_text_only_model_raises_model_error_cleanly` —
  `AssertionError: ModelError not raised`.
- `DescribeTests::test_describe_returns_model_tokens_and_metadata` —
  `AssertionError: '' != '[stub] a red square'`.
- `DescribeTests::test_downscale_before_send` — `IndexError: list index
  out of range` on `stub.seen[0][0]`.
- `DescribeTests::test_no_downscale_for_small_images` — `IndexError`
  on `stub.seen[0][0]`.
- `DescribeTests::test_cache_avoids_second_model_call` —
  `AssertionError: 0 != 1` (`len(stub.seen)`).
- `IdentityPassthroughTests::test_who_is_this_passes_through_untouched`
  and `test_ordinary_prompt_untouched` — `IndexError` on `stub.seen[0][1]`.
- `ReadTextTests::test_read_text_returns_text_and_confidence_note` —
  `AssertionError: '' != 'INVOICE #123\nTotal: $45.00'`.
- `LocateTests::test_locate_returns_bbox_confidence_disclaimer` —
  `AssertionError: False is not true` (`result["found"]`).
- `LocateTests::test_locate_clamps_out_of_range` — `KeyError: 'x'`.
- `CompareTests::test_compare_side_by_side` — `AssertionError: 'extra
  tree' not found in ''`.

These tests call `V.*` / `router.describe_image` directly (no
registry/policy gate), so the fixture-capabilities defect slices 80–81
fixed cannot be their cause — confirmed here.

## Traced call path and root cause

`V.describe` → `_vision_call` (`nomorals/tools/vision.py:576`) →
`router.describe_image` (`nomorals/llm/router.py:1512`) → `_dispatch`
(`:1815`) → `_budget_filter` (`:1788`) → `_budget_block` (`:1719`).

The router's H-15 budget gate (`budget_mode="required"`, the default)
blocks any dispatch whose chain contains no `zero_cost` provider while
no daily budget is configured, returning a typed budget error
(`failure_class="budget"`, empty text) **before any provider is
attempted**. `LLMProvider` defines no `zero_cost` attribute, so
`getattr(p, "zero_cost", False)` is False for any provider that does
not declare it. `StubVisionProvider` did not declare it, so the router
treated the scripted, no-network stub as spendable and blocked every
call. `_vision_call` then took the non-ok response's empty `text` as
the description (no exception is raised on a typed error response),
which is why every result was empty rather than an error.

Probe evidence (`probe.py`, run against the pristine base):

- Stub as-is: `zero_cost` False → `ok=False`, error `no daily LLM
  budget configured (budget_mode='required')…`, `failure_class="budget"`,
  `seen=0`.
- Same stub with `zero_cost = True` → `ok=True`, text `[stub] a red
  square`, `seen=1`.
- Spendable stub (`zero_cost = False`, explicit) → still blocked,
  `ok=False`, `failure_class="budget"`, `seen=0` — the gate is intact
  for real providers.

History check (why this used to pass): at `e6a9545`, when
`test_vision.py` was written, `_budget_block` returned None whenever
`daily_budget_usd <= 0` — no budget configured meant no blocking — and
`_dispatch` raised `ModelError` when no provider could do the job. The
H-15 redesign (merge `957615f`, "budget gate filters paid not free")
changed both behaviours. The failures are therefore two groups with
two different root causes, both traceable to that one redesign:

### Group A — 11 tests: fixture defect (stub misdeclared as spendable)

The stub spends nothing (scripted reply, no network), but was not
declared zero-cost, so the router legitimately blocked it. This is a
test-side defect, not a production defect: the budget gate is working
as designed, and every real local provider declares the exemption
itself (`MockProvider`, OCR, Ollama, LlamaCpp all set
`zero_cost = True`; `OpenAICompatProvider` computes it per model).

**Fix:** one line on the fixture — `zero_cost = True` on
`StubVisionProvider`, with a comment citing the evidence. This follows
the `MockProvider` convention and keeps the production-default
`budget_mode="required"` exercised (the alternative,
`LLMRouter(budget_mode="unlimited")`, used in
`test_llm_budget_gate.py` / `test_llm_standalone_round.py`, would have
masked the gate entirely). No production code changed; no cap or limit
was added, removed, or altered — the gate still blocks genuinely
spendable providers, as the probe proves.

### Group B — 1 test: stale raise-expectation vs the deliberate H-15 contract change

`test_text_only_model_raises_model_error_cleanly` expected
`router.describe_image` to raise `ModelError` when no vision-capable
provider is registered. That raise existed at `e6a9545`
(`_dispatch` raised `ModelError("no registered provider supports …")`)
but H-15 deliberately replaced it with a typed error response —
"routing failures are typed errors, never raises"
(`nomorals/llm/router.py`, `_dispatch`). The probe confirms the
current contract: text-only router → `ok=False`, error `no registered
provider supports ocr, vision; registered: text(chat, complete, embed,
stream, tools)`, `failure_class="config"`, no raise.

**Fix:** the test now asserts the current contract with the same
strength as before — response not ok, error names vision,
`failure_class == "config"`, no traceback in the error text — and is
renamed to `test_text_only_model_returns_typed_vision_error_cleanly`
(the old name would lie). The module docstring line was updated to
match. This is not a weakening: no assertion was deleted or softened,
and the acceptance substance (clean domain error, no traceback leak)
is preserved. Restoring the raise in production was rejected: it would
contradict the deliberate H-15 design and the no-raise empty-router
guarantee (`test_empty_router_does_not_explode`). Corroborating
evidence that the raise contract is gone router-wide, not just for
vision: the sibling raise-expectations for `chat`/`complete` in
`tests/test_chat_capability_routing.py`
(`test_chat_with_only_ocr_raises_no_chat_provider`,
`test_complete_never_selects_ocr`) fail the same way on this base —
pre-existing neighbour failures, out of scope here.

## Neighbouring vision/image/caption files

Same 15 files slice 81 used (`test_vision_audit_fixes.py`,
`test_vision_seer.py`, `test_vision_stack.py`, `test_vision_sweep.py`,
`test_vision_native.py`, `test_gapfix_vision_fusion.py`,
`test_captions.py`, `test_caption_vision_voices.py`,
`test_gapfix_wordcaptions.py`, `test_image_command.py`,
`test_image_router.py`, `test_image_document.py`, `test_media_gen.py`,
`test_gapfix_braindispatch.py`, `test_gapfix_braindispatch2.py`):
**7 failed, identical FAILED set to slice 81's after-log** (diffed by
test id — no additions, no removals). Zero neighbour regressions, as
expected: only `tests/test_vision.py` changed.

The 7 (pre-existing, unchanged):

- `test_caption_vision_voices.py::test_vision_subcommand_read_text`
- `test_gapfix_braindispatch.py::DerivationTests::test_declared_flag_wins`
- `test_gapfix_vision_fusion.py::ExtractFusionTests::test_extract_empty_ocr_flags_model_numbers`
- `test_gapfix_vision_fusion.py::ExtractFusionTests::test_extract_hallucinated_number_is_flagged`
- `test_gapfix_vision_fusion.py::ExtractFusionTests::test_extract_without_tesseract_is_honest`
- `test_vision_native.py::CompareToolTests::test_compare_with_router_adds_semantic`
- `test_vision_native.py::ReadTextStrategyTests::test_auto_chains_to_model_when_no_tesseract`

## Boot check

`python -m nomorals doctor` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s82/nmhome`): **exit 0**
(log `~/workspace/cap-sweep-scratch/s82/doctor.log`).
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
`typing` instead of `collections.abc`). No new findings introduced.
(Before measured on the pristine file from `HEAD` at
`~/workspace/cap-sweep-scratch/s82/tmp/pristine/test_vision.py`.)

## Leftovers (not widened here, per scope)

1. **Same fixture defect in `tests/test_vision_native.py`** — the two
   neighbour failures there (`test_auto_chains_to_model_when_no_tesseract`,
   `'' != 'HELLO'`; `test_compare_with_router_adds_semantic`) use local
   `class Stub(LLMProvider)` vision stubs with no `zero_cost`
   declaration — the same Group A defect class, one-line fix each, but
   in a neighbour file outside this slice's scope. A follow-up slice
   can apply the same `zero_cost = True` fix there.
2. **Raise-expectations in `tests/test_chat_capability_routing.py`** —
   `test_chat_with_only_ocr_raises_no_chat_provider` and
   `test_complete_never_selects_ocr` expect `ModelError` raises from
   `router.chat` / `router.complete`; they fail the same H-15 way as
   the Group B test fixed here. Same test-side contract update would
   apply, but that file is outside this slice's scope.
3. The remaining 5 neighbour failures
   (`test_caption_vision_voices`, `test_gapfix_braindispatch`,
   `test_gapfix_vision_fusion` ×3) were not diagnosed here.
4. No live-box proof (Telegram/WhatsApp taps, user's Windows box) —
   this VM only, as always.
