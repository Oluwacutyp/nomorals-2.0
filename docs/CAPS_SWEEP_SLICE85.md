# CAPS SWEEP — SLICE 85

## Focus

One test only: `test_pin_brain_down_emit` in
`tests/test_llm_router_failures.py`, the slice-84 leftover recorded as a
pre-existing neighbour failure with a different root cause from the two
slice 84 fixed.

## What the test pins

`test_pin_brain_down_emit` pins the total-brain-failure path of
`LLMRouter._dispatch`: when the only provider's call raises
(`RuntimeError("provider boom")`), the dispatch must

1. return a typed error (never raise — the H-15 contract) whose text
   contains `"boom"`, and
2. record the `router.brain_down_emit` site, because the bus
   (`_RaisingBus`, whose `emit` raises) fails while emitting the
   `llm.brain_down` telemetry event, and the `except` in the dispatch
   tail calls `record_failure("router.brain_down_emit", exc)`
   (`nomorals/llm/router.py:2043`).

```python
def test_pin_brain_down_emit():
    r = _failing_router(_RaisingBus())

    def boom(p):
        raise RuntimeError("provider boom")

    last = r._dispatch("chat", boom)
    assert last.error != "" and "boom" in last.error
    assert "router.brain_down_emit" in _sites()
```

## Baseline failure (pristine base 94a294c, before)

```
tests/test_llm_router_failures.py: 37 passed, 2 failed
FAILED tests/test_llm_router_failures.py::test_store_concurrent_saves_never_raise_and_never_tear
FAILED tests/test_llm_router_failures.py::test_pin_brain_down_emit
```

`test_pin_brain_down_emit` exact output:

```
>       assert last.error != "" and "boom" in last.error
E       assert ("no daily LLM budget configured (budget_mode='required'):
        set daily_budget_usd or call set_daily_budget(), or pass
        budget_mode='unlimited' to explicitly opt in to uncapped spend"
        != '' and 'boom' in "no daily LLM budget configured ...")
E        +  where "no daily LLM budget configured ..." =
        LLMResponse(...).error
E        +  and   ... failure_class='budget' ...
tests/test_llm_router_failures.py:444: AssertionError
```

The dispatch never reached the provider at all: it returned the typed
budget error with `failure_class='budget'`, so neither the `"boom"`
text nor the `router.brain_down_emit` site could appear. The captured
log confirms the gate fired at router construction:

```
WARNING nomorals.llm.router:router.py:687 LLM router built with no daily
budget configured (budget_mode='required'): dispatches to spendable
providers will return a typed budget error until a budget is set ...
```

## Diagnosis — which candidate cause, with evidence

**It is the stub-`zero_cost` cause (candidate 2), the same root cause
as slices 82/83/84 — not the superseded-contract cause.**

* Not superseded: the test does NOT expect a raise and does NOT pin a
  `"boom"` string that H-15 replaced. It already asserts the H-15
  typed-error contract (merge `957615f`, "routing failures are typed
  errors, never raises"): a returned `LLMResponse` whose error text
  names the failure. The expectation is current; production just never
  gets far enough to produce that error.
* The gate: `_dispatch` calls `_budget_filter` → `_budget_block`
  (`router.py:1712-1757`) before invoking the provider callable.
  With `budget_mode="required"` (the default) and no budget
  configured, the block is lifted only when the chain contains a
  `zero_cost` provider (`getattr(p, "zero_cost", False)`).
  `_failing_router` built its stub as
  `SimpleNamespace(name="stub", model_id="m", capabilities={"chat"})`
  — no `zero_cost` attribute — so the stub was treated as spendable
  and the dispatch returned the typed budget error before `boom` was
  ever called (`failure_class == "budget"`, provider never attempted).
* The stub spends nothing: it is a scripted in-memory fake standing
  in for a provider, exactly like `MockProvider`
  (`nomorals/llm/providers/mock.py:52`, `zero_cost = True` — "This
  provider spends nothing — the router's budget gate exempts zero-cost
  providers from the 'no budget configured' block"). The budget gate
  was blocking a call that should reach the provider.

Side observation (not fixed here, same helper): `test_excl_tagging_dead_handler`
also uses `_failing_router` and was passing vacuously — its only
assertion, `last.failure_class != ""`, was satisfied by the budget
error's `failure_class='budget'` without the tagging path ever
running. After this fix it genuinely exercises the tagging path (see
After).

## Fix

One line on the shared fixture, following slices 82/83/84 exactly
(`_StubOCR` in slice 84, `MockProvider` convention):

```python
stub = SimpleNamespace(name="stub", model_id="m", capabilities={"chat"},
                       zero_cost=True)
```

with a comment citing the H-15 gate and the `MockProvider`
convention. **No test assertion was changed, deleted, or softened** —
`test_pin_brain_down_emit` keeps both assertions verbatim. No
production code touched; no cap or limit touched; the budget gate
itself is unchanged.

## After

```
tests/test_llm_router_failures.py: 38 passed, 1 failed
FAILED tests/test_llm_router_failures.py::test_store_concurrent_saves_never_raise_and_never_tear  (out of scope, see Leftovers)
```

* `test_pin_brain_down_emit` — passes.
* `test_excl_tagging_dead_handler` — passes, and now genuinely
  exercises the tagging path instead of passing on the budget error
  (verified explicitly: both tests pass in 1.00s).

Neighbouring routing/capability files (after fix; the change touches
only a test helper in one file, no production code, so neighbours are
unaffected by construction):

```
tests/test_chat_capability_routing.py tests/test_llm_budget_gate.py
tests/test_audit_fix_llm.py tests/test_vision.py
tests/test_vision_native.py tests/test_context_budget.py:
127 passed, 0 failed
```

## Boot

`python -m nomorals doctor` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s85/nm_home`, fresh temp dir), run
with the shared venv `~/.venv-s10`, took ~4.5 min (native-extension
probes at startup) and ran to completion: the full report printed,
ending with the `dynamic-sandbox` section, no traceback, pipeline
exit 0. (Note: the captured `EXIT=0` is the `tee` pipeline's; what
establishes the run is the complete report with no error.)

What it actually printed (headlines):

* `NoMorals Core 0.1.0  profile=workstation`
* `database: .../data/nomorals.db — schema v0 (latest v96, 96 pending,
  read-only — nm doctor --migrate applies), 0 tables, integrity ok`
* `executor: 3 process workers, pools on`
* `disk: 97.4GB free · an update needs ~8.0KB · snapshots 0 using 0B ·
  biggest area: cache 516.2KB · ok`
* Warning: no `llm.provider` configured — Devon runs on the scripted
  mock provider (expected in an isolated home with no `.env`).
* Native accelerators (vecsim/mlptrain/bpe/memextract) missing,
  pure-Python fallback — pre-existing on this VM, not caused by this
  slice.

`doctor` does NOT print "Devon: ready", and no such claim is made
here.

## Ruff

`ruff check tests/test_llm_router_failures.py`:

* Before: 6 errors (pre-existing: E402 module-level import not at top
  of file, I001 unsorted import block, and related import findings).
* After: 6 errors — identical set, no new findings, none introduced
  by this change.

## Leftovers

* `test_store_concurrent_saves_never_raise_and_never_tear`
  (`tests/test_llm_router_failures.py:148`): out of scope for this
  slice — different root cause. 8 threads × 50 saves each land 400
  entries in the store where the test expects 50 (`assert 400 == 50`).
  The store accumulates every thread's saves instead of the test's
  expected single-writer outcome. Still failing after this slice.
