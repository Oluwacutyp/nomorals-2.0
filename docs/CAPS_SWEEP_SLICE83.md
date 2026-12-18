# Caps sweep — slice 83: the 2 remaining `test_vision_native.py` failures

Base: `609f07f` (slice 82 head). Branch: `feat/games-classes-improve-slice83`.
Scope: the 2 failures slice 82 left in `tests/test_vision_native.py` only
(slice 82 leftover #1). Only file changed: `tests/test_vision_native.py`.

## Before / after

| Suite | Before (base `609f07f`) | After |
|---|---|---|
| `tests/test_vision_native.py` (32 tests) | **2 failed, 30 passed** | **32 passed, 0 failed** |
| Neighbour vision/image/caption files (15 files, 358 tests) | 7 failed | 5 failed — the baseline set minus exactly the 2 fixed here (diffed by test id; no additions, no removals) |

Full before-failure log: `~/workspace/cap-sweep-scratch/s83/before.log`.
Probe: `~/workspace/cap-sweep-scratch/s83/probe.py` (log `probe.log`).
Neighbour logs: `~/workspace/cap-sweep-scratch/s83/neighbours_before.log`,
`neighbours_after.log`.

## The 2 failures (verbatim, base)

Both failing tests showed the same signature as slice 82's Group A:
the routed call returned empty and the stub provider was never invoked.
The router warning appeared in both failing tests' captured logs:

> `LLM router built with no daily budget configured
> (budget_mode='required'): dispatches to spendable providers will
> return a typed budget error until a budget is set (set_daily_budget /
> daily_budget_usd); zero-cost providers (mock) are exempt`

- `ReadTextStrategyTests::test_auto_chains_to_model_when_no_tesseract` —
  `AssertionError: '' != 'HELLO'` (`tests/test_vision_native.py:293`).
- `CompareToolTests::test_compare_with_router_adds_semantic` —
  `AssertionError: 'changed' not found in ''`
  (`tests/test_vision_native.py:342`).

## Traced call path and root cause

Confirmed end to end for this file with the probe (not assumed from
slice 82): `V.read_text` (strategy `"auto"`) → `_vision_call`
(`nomorals/tools/vision.py`) → `router.describe_image`
(`nomorals/llm/router.py:1512`) → `_dispatch` (`:1815`) →
`_budget_filter` (`:1788`) → `_budget_block` (`:1719`).

The router's H-15 budget gate (`budget_mode="required"`, the default)
blocks any dispatch whose chain contains no `zero_cost` provider while
no daily budget is configured, returning a typed budget error
(`failure_class="budget"`, empty text) **before any provider is
attempted**. `LLMProvider` defines no `zero_cost` attribute, so
`getattr(p, "zero_cost", False)` is False for any provider that does
not declare it. Both local `class Stub(LLMProvider)` fixtures in this
file did not declare it, so the router treated the scripted, no-network
stubs as spendable and blocked every call. `_vision_call` then took the
non-ok response's empty `text` as the result (no exception is raised on
a typed error response), which is why both results were empty rather
than errors — the same mechanism slice 82 traced in `test_vision.py`.

Probe evidence (`probe.py`, run against the pristine base, replicating
`test_auto_chains_to_model_when_no_tesseract` both via direct
`router.describe_image` and via `V.read_text(..., strategy="auto")`):

- Stub as-is: `zero_cost` False → `ok=False`, error `no daily LLM
  budget configured (budget_mode='required')…`,
  `failure_class="budget"`, `seen=0`; `V.read_text` returns `text=''`,
  `method='vlm'`.
- Same stub with `zero_cost = True` → `ok=True`, text `HELLO`,
  `seen=1`; `V.read_text` returns `text='HELLO'`, `method='vlm'`.
- Spendable stub (`zero_cost = False`, explicit) → still blocked,
  `ok=False`, `failure_class="budget"`, `seen=0` — the gate is intact
  for real providers.

This is the same Group A fixture defect class slice 82 fixed: the stub
spends nothing (scripted reply, no network), but was not declared
zero-cost, so the router legitimately blocked it. Test-side defect,
not a production defect: the budget gate is working as designed, and
every real local provider declares the exemption itself (`MockProvider`,
OCR, Ollama, LlamaCpp all set `zero_cost = True`; `OpenAICompatProvider`
computes it per model).

**Fix:** one line on each fixture — `zero_cost = True` on both local
`Stub` classes, with the same comment convention slice 82 used on
`StubVisionProvider` (citing the `MockProvider` convention and the
`_budget_block`/`_budget_filter` gate). No production code changed; no
cap or limit was added, removed, or altered — the gate still blocks
genuinely spendable providers, as the probe proves.

No masked failure underneath: once the gate was lifted both tests pass
cleanly on their original assertions (`text == "HELLO"`,
`method == "vlm"`; `method == "side-by-side"`, `"changed"` in the
description), so no second diagnosis was needed.

## Neighbouring vision/image/caption files

Same 15 files slice 82 used (`test_vision_audit_fixes.py`,
`test_vision_seer.py`, `test_vision_stack.py`, `test_vision_sweep.py`,
`test_vision_native.py`, `test_gapfix_vision_fusion.py`,
`test_captions.py`, `test_caption_vision_voices.py`,
`test_gapfix_wordcaptions.py`, `test_image_command.py`,
`test_image_router.py`, `test_image_document.py`, `test_media_gen.py`,
`test_gapfix_braindispatch.py`, `test_gapfix_braindispatch2.py`):
**before 7 failed, after 5 failed** (351 passed, 2 skipped, 358 total).
Diffed by test id, the after set is the before set minus exactly the
2 tests fixed here. Zero neighbour regressions, as expected: only
`tests/test_vision_native.py` changed.

The 5 remaining (pre-existing, unchanged):

- `test_caption_vision_voices.py::test_vision_subcommand_read_text`
- `test_gapfix_braindispatch.py::DerivationTests::test_declared_flag_wins`
- `test_gapfix_vision_fusion.py::ExtractFusionTests::test_extract_empty_ocr_flags_model_numbers`
- `test_gapfix_vision_fusion.py::ExtractFusionTests::test_extract_hallucinated_number_is_flagged`
- `test_gapfix_vision_fusion.py::ExtractFusionTests::test_extract_without_tesseract_is_honest`

## Boot check

`python -m nomorals doctor` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s83/nmhome`): **exit 0**
(log `~/workspace/cap-sweep-scratch/s83/doctor.log`).
It prints the doctor report (NoMorals Core 0.1.0, profile=workstation,
database schema v0 with 96 pending in the fresh home, disk ok,
optional-package/binary/native-accelerator tables). `doctor` does NOT
print "Devon: ready" — no ready claim is made. It warns no LLM provider
is configured, so Devon runs on the scripted mock provider in this VM,
as usual here.

## Ruff

`ruff check tests/test_vision_native.py`: **1 finding before, 1 after**
— the same pre-existing finding (B007 unused loop variable `name` in
`test_missing_backends_have_install_hints`, line 253). No new findings
introduced.

## Leftovers (not widened here, per scope)

1. **Raise-expectations in `tests/test_chat_capability_routing.py`** —
   slice 82 leftover #2, still open: `test_chat_with_only_ocr_raises_no_chat_provider`
   and `test_complete_never_selects_ocr` expect `ModelError` raises from
   `router.chat` / `router.complete`; they fail the same H-15 way as the
   Group B test slice 82 fixed. Same test-side contract update would
   apply, but that file is outside this slice's scope.
2. The remaining 5 neighbour failures (`test_caption_vision_voices`,
   `test_gapfix_braindispatch`, `test_gapfix_vision_fusion` ×3) were not
   diagnosed here.
3. No live-box proof (Telegram/WhatsApp taps, user's Windows box) —
   this VM only, as always.
