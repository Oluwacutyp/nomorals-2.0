# Slice 84 — chat/complete raise-expectations + OCR stub budget gate

Scope: the slice-82/83 leftover in `tests/test_chat_capability_routing.py` —
the two raise-expectations named in the task, plus the third failure in the
same file, which turned out to share the slices 82/83 stub-`zero_cost`
root cause. Only that one test file changed (plus this doc).

## Baseline (pristine base c199b88, before any edit)

`tests/test_chat_capability_routing.py`: **3 failed, 4 passed** (7 total).
Log: `~/workspace/cap-sweep-scratch/s84/before.log`.

```
FAILED test_chat_with_only_ocr_raises_no_chat_provider
FAILED test_complete_never_selects_ocr
FAILED test_vision_still_routes_to_ocr
```

Reproduced verbatim:

- `test_chat_with_only_ocr_raises_no_chat_provider`:
  `AssertionError: ModelError not raised` (test file line 85).
- `test_complete_never_selects_ocr`:
  `AssertionError: ModelError not raised` (line 93).
- `test_vision_still_routes_to_ocr`:
  `AssertionError: False is not true` on `self.assertTrue(resp.ok)`
  (line 119).

## The H-15 contract, confirmed by probe (not assumed)

Probe: `~/workspace/cap-sweep-scratch/s84/probe.py`. Evidence in code:
`nomorals/llm/router.py:1858` — `# H-15: routing failures are typed
errors, never raises.` — inside `_dispatch`, where a capability-filtered
chain that comes up empty returns an `LLMResponse` with
`failure_class="config"` naming the required capability and every
registered provider (`router.py:1867-1878`). The H-15 merge is `957615f`
("Merge feat/llm-standalone: LLM standalone follow-up: budget gate
filters paid not free, ..."). `embed()` carries the same "never raise
(H-15)" guarantee (`router.py:1425`).

What the router returns now, per case (probe output):

| case | raise? | `ok` | `error` | `failure_class` | traceback? | OCR called? |
|---|---|---|---|---|---|---|
| chat, only OCR registered | no | False | `no registered provider supports chat; registered: ocr(ocr)` | `config` | no | `chat_calls == 0` |
| complete, only OCR registered | no | False | `no registered provider supports complete; registered: ocr(ocr)` | `config` | no | `complete_calls == 0` |
| describe_image, only OCR stub | no | False | `no daily LLM budget configured (budget_mode='required'): ...` | `budget` | no | `image_calls == 0` |

The chat/complete error text is identical to the old raise's message —
only the delivery changed (typed response instead of `ModelError`).
Both named tests therefore pin a genuinely different behaviour than the
current contract for the same reason slice 82's Group B test did, and
neither pins a different behaviour for a genuinely different reason:
each is the H-15 typed-error case, so both were fixed the slice-82 way,
not listed as leftovers.

The vision case is a different root cause (see below), diagnosed on its
own merits — it is NOT a raise-expectation at all.

## Fix 1 — the two raise-expectations (typed-error contract)

Same fix slice 82 applied to `test_text_only_model_returns_typed_vision_error_cleanly`
(commit `609f07f`, `tests/test_vision.py`): assert the current typed-error
contract with equal strength, and rename the tests to describe it. No
assertion deleted or softened — every old assertion has a typed-response
counterpart (message text, provider naming, OCR-never-called), plus the
new `failure_class == "config"` and no-traceback checks slice 82 added.

- `test_chat_with_only_ocr_raises_no_chat_provider` →
  `test_chat_with_only_ocr_returns_typed_no_chat_provider_error`:
  `resp = r.chat(...)`; `assertFalse(resp.ok)`;
  `"no registered provider supports chat"` and `"ocr(ocr)"` in `resp.error`;
  `resp.failure_class == "config"`; no `"Traceback"` in `resp.error`;
  `ocr.chat_calls == 0`.
- `test_complete_never_selects_ocr` →
  `test_complete_with_only_ocr_returns_typed_no_complete_provider_error`:
  same shape for `r.complete("hi")` (`"no registered provider supports
  complete"`, `failure_class == "config"`, `complete_calls == 0`).

`ModelError` import removed (now unused — `ProviderError` is still used
by `_StubOCR`); ruff stays clean. Restoring the raise would contradict
the deliberate H-15 design and the no-raise empty-router guarantee
(`test_empty_router_does_not_explode`, referenced in the `_dispatch`
comment), so the tests track the current contract.

## Fix 2 — `test_vision_still_routes_to_ocr` (stub budget gate)

The probe shows this failure is the H-15 budget gate, not routing: the
stub has no `zero_cost`, so it is treated as spendable and `_budget_block`
(`router.py:1717-1757`) returns the typed budget error before the OCR
stub is ever reached (`image_calls == 0`, `failure_class == "budget"`).
The stub spends nothing (scripted `LLMResponse("HELLO")`, no network),
exactly like the real provider it stands in for, which declares
`zero_cost = True` — `nomorals/llm/providers/ocr.py:104` ("local
tesseract spends nothing") — and like `MockProvider` (`mock.py:52`).

Fix, following slices 82/83 exactly: `_StubOCR.zero_cost = True` with a
comment citing the H-15 gate and the real provider. No original
assertion changed (`resp.ok`, `resp.text == "HELLO"`,
`ocr.image_calls == 1` all pass unmodified once the gate lifts), so no
masked failure underneath. No cap or limit touched; the budget gate
itself is unchanged.

## Scope check — other raise-expectations in the same file

`grep assertRaises tests/test_chat_capability_routing.py` on the base
finds only the two fixed tests (lines 85, 93). No other stale
raise-expectation in the file; nothing else to fix or list.

## After

`tests/test_chat_capability_routing.py`: **7 passed, 0 failed** (was 3
failed, 4 passed). Log: `~/workspace/cap-sweep-scratch/s84/after.log`.

## Neighbours (routing/capability files)

8 files, 178 tests: `test_llm_router_failures.py`,
`test_router_failover.py`, `test_router_select_strategies.py`,
`test_capability_matrix.py`, `test_agents_router_select_failures.py`,
`test_image_router.py`, `test_vision.py`, `test_vision_native.py`:
**176 passed, 2 failed** after. Log:
`~/workspace/cap-sweep-scratch/s84/neighbours_after.log`.

The 2 failures are pre-existing, not regressions — both fail identically
on the pristine base `c199b88` (verified in a throwaway worktree at
`~/workspace/cap-sweep-scratch/s84/base-wt`, since removed; same 2 test
ids, `test_llm_router_failures.py` 41 passed / 2 failed there too):

- `test_llm_router_failures.py::test_store_concurrent_saves_never_raise_and_never_tear`
  — `assert len(entries) == 50` gets 400 (concurrent-save merge semantics,
  unrelated to this slice: a store-concurrency expectation, not routing).
- `test_llm_router_failures.py::test_pin_brain_down_emit`
  — expects `"boom"` in the dispatch error but gets the typed budget error
  (`failure_class='budget'`, no budget configured); a budget-gate
  interaction in that test's own router setup, also untouched by this
  slice (only the test file changed here).

Note: pytest's `-q` summary counts line did not appear in the captured
output for these runs; totals above are counted from the progress dots
(178 tests, 2 `F`s) and the FAILED list. Zero neighbour regressions: the
after FAILED set is the baseline FAILED set.

## Boot check

`python -m nomorals doctor` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s84/nmhome`): **exit 0**
(log `~/workspace/cap-sweep-scratch/s84/doctor.log`; run took ~6.5 min,
heavy native probing). It prints the doctor report (NoMorals Core 0.1.0,
profile=workstation, database schema v0 with 96 pending in the fresh
home, disk ok, optional-package/binary/native-accelerator tables).
`doctor` does NOT print "Devon: ready" — no ready claim is made. It
warns no LLM provider is configured, so Devon runs on the scripted mock
provider in this VM, as usual here.

## Ruff

`ruff check tests/test_chat_capability_routing.py`: **all checks passed
before and after** (0 findings either way). No new findings introduced.

## Leftovers (not widened here, per scope)

1. The 2 pre-existing neighbour failures in `test_llm_router_failures.py`
   above (`test_store_concurrent_saves_never_raise_and_never_tear`,
   `test_pin_brain_down_emit`) were not diagnosed or fixed — different
   root causes, outside this slice's scope.
2. The slice-83 neighbour leftovers (`test_caption_vision_voices`,
   `test_gapfix_braindispatch`, `test_gapfix_vision_fusion` ×3) were not
   re-run here; this slice's neighbour set was the routing/capability
   files.
3. No live-box proof (Telegram/WhatsApp taps, user's Windows box) —
   this VM only, as always.
