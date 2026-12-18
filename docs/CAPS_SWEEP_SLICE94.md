# Slice 94: re-pin the explicit-override test to the H-24 contract — bare True never bypasses the confirmation gate

## What the test pins

`tests/test_policy_grant_h3.py::TestPermissionGradient::test_explicit_override_bypasses_confirmation_gate`
(Wave H3, `PermissionGradient`) pinned the pre-audit explicit-override
semantics:

* `social.dm` is confirmable: a plain `policy.check` is denied with
  `needs_confirmation`
* `gradient.check(..., explicit_override=True)` (bare `True`) bypasses
  the confirmation gate: `allowed`, `explicit_override`, gradient
  `act_silent`

## Baseline failure (pristine base 4d52086, slice-93 head)

```
FAILED tests/test_policy_grant_h3.py::TestPermissionGradient::test_explicit_override_bypasses_confirmation_gate
    def test_explicit_override_bypasses_confirmation_gate(self) -> None:
        # social.dm is confirmable: normally needs a token.
        plain = self.gradient.policy.check(
            Capability.SOCIAL_DM, actor="agent-1", grant=self.owner
        )
        self.assertFalse(plain.allowed)
        self.assertTrue(plain.needs_confirmation)
        d = self.gradient.check(
            Capability.SOCIAL_DM, actor="agent-1", grant=self.owner, explicit_override=True
        )
>       self.assertTrue(d.allowed)
E       AssertionError: False is not true

tests/test_policy_grant_h3.py:234: AssertionError
```

Full output: `~/workspace/cap-sweep-scratch/s94/baseline_target.txt`.
Production refuses the bare-`True` override, so the decision is denied
with the confirmation gate still standing.

## The confirmation-gate contract evidence (the test is the wrong side)

Production is correct; the test is stale. The H-24 audit fix
(commit `73e1daf`, "Fix audit 2026-12-09", 2026-12-10) deliberately
made a bare `True` never bypass the confirmation gate:

* `nomorals/core/policy.py`, `Policy.check` docstring:
  > ``"structured"`` — pass an :class:`ExplicitOverride` minted by
  > :meth:`mint_explicit_override` from a real operator turn (exact
  > operator message, matched phrase logged, single-use,
  > args-digest-bound for confirmable actions). Bare ``True`` is
  > refused. ... This mode still cannot bypass confirmable/oversight/
  > biometric actions — those need a structured, args-bound override.
* `Policy._validate_explicit_override` (same commit):
  > "explicit_override=True is refused: override_mode='structured'
  > requires a structured ExplicitOverride minted from a real operator
  > turn (Policy.mint_explicit_override); bare True never bypasses
  > the confirmation gate"
  and, for confirmable actions, an exact operator message alone cannot
  bypass either — only a structured, args-digest-bound override can.
* `Policy.check` validates the override claim BEFORE it can skip any
  gate; a claim that fails validation is a denial, not a silent
  fall-through to the token gate.
* `PermissionGradient` class docstring: "A bare
  `explicit_override=True` is refused by the underlying policy (H-24)."
* `is_explicit_instruction` docstring: "A `True` here must never, on
  its own, bypass a confirmation gate."
* The new contract is independently pinned by passing tests from the
  same audit-fix commit,
  `tests/test_audit_fix_policy.py::TestExplicitOverride`:
  `test_bare_true_refused_in_structured_mode` (bare `True` denied,
  reason names the structured requirement),
  `test_confirmable_action_needs_digest_bound_override`,
  `test_message_mode_cannot_bypass_confirmable`, and
  `test_structured_override_bypasses_confirm_once` (the bypass that
  still exists, in structured form).

The H3 test predates that fix: its last change is `e6a9545`
(2026-12-08), which is an ancestor of `73e1daf`, and `73e1daf` does
not touch `tests/test_policy_grant_h3.py` at all. Slice 43 already
fixed the sibling stale test of the same class
(`test_explicit_override_still_bypasses_ordinary_actions` in
`tests/test_argument_bound_policy.py`) the same way, noting "Policy
code unchanged; the behaviour is already pinned in
`test_audit_fix_policy.py`".

Fixing production to let bare `True` bypass again would be a real
security regression — it would re-open the hole H-24 closed (an
agent-supplied flag bypassing confirmation with no real operator
turn behind it). The diagnosis is unambiguous, not ambiguous: the
deliberate, documented audit decision and its corroborating tests
agree, and the H3 test is the only voice for the old semantics.

## Root cause

Two parts, one stale test and one honest-record wart in the code the
test exercises:

1. **Stale test (the failure).** The H3 test was written when bare
   `explicit_override=True` bypassed the confirmation gate. Audit
   H-24 removed that: an override must be a structured
   `ExplicitOverride` minted from a real operator turn, and for a
   confirmable capability (`social.dm` is in
   `Capability.CONFIRMABLE`) it must be bound to the exact arguments
   (`args_digest`). The test kept pinning the removed semantics.
2. **Mislabelled denied decisions (found while re-pinning).**
   `PermissionGradient.check` stamped `decision.gradient =
   GRADIENT_ACT_SILENT` and `decision.explicit_override = True`
   unconditionally in its explicit-override branch — even when
   `Policy.check` had *refused* the override and denied the action.
   The returned decision then claimed an explicit override had
   bypassed confirmation when H-24 had refused it. (The audit log
   itself was correct — `Policy.check` records `explicit_override=
   False` — only the returned in-memory decision object lied.) This
   wart did not cause the failure, but the re-pinned test asserts the
   refused decision does not claim an override, so it had to be fixed
   at the cause rather than worked around in the test.

## The fix

### Test side — re-pin, not a weakening (`tests/test_policy_grant_h3.py`)

Only `test_explicit_override_bypasses_confirmation_gate` changed,
with a comment citing the evidence above. The old expectation was
never a live guarantee after the audit fix, so the replacement
assertions are the contract's own assertions, and the bypass itself
is still pinned — in the form H-24 requires:

* plain check on `social.dm`: denied, `needs_confirmation` (unchanged)
* bare `explicit_override=True`: denied, `needs_confirmation`,
  `explicit_override` is `False`, reason names `"structured"`,
  gradient is `act_with_approval` (the H-24 refusal pin)
* structured override minted from the operator's own words
  (`mint_explicit_override("Yes, do it", capability="social.dm",
  args_digest="dm-abc")`), passed with the matching
  `context={"args_digest": "dm-abc"}`: `allowed`,
  `explicit_override` is `True`, gradient `act_silent` (the bypass
  pin, preserved)

No assertion was deleted to make the test pass: the "bare True
allows" assertions are replaced by the corresponding H-24 assertions
("bare True denied with a structured reason" + "structured override
allows").

### Production side — honest refused-override decisions (`nomorals/core/policy.py`, `PermissionGradient.check`)

The explicit-override branch now stamps `act_silent` only when the
policy decision actually records an accepted override
(`decision.explicit_override` is `True` after `Policy.check`). When
the override was refused or another gate stopped the action
(biometric/deny), it leaves `decision.explicit_override` exactly as
`Policy.check` recorded it (`False`) and reports the honest gradient
level from `level_for` (`act_with_approval` for a confirmable
capability; `""` when a deny rule refuses outright). The
`PermissionGradient.check` docstring records the same. Verdicts are
unchanged — allow/deny outcomes are identical; only the labels on
denied decisions stop claiming a bypass. No production consumer
branches on `decision.gradient` after a gradient check (only
`allowed`/`reason`/`proposal_id` are consumed), and no cap/limit was
touched.

## Before / after test numbers

Neighbour set (slice 93's 9 routine/policy/clock files, 193 tests
collected): `test_tool_registry_routine.py`, `test_routines.py`,
`test_audit_fix_policy.py`, `test_core_policy_failures.py`,
`test_policy_grant_h3.py`, `test_pass84_routine_flag.py`,
`test_argument_bound_policy.py`, `test_no_direct_clock.py`,
`test_audit_fix_docs.py`.

| Suite | Before (base 4d52086) | After |
|---|---|---|
| `test_explicit_override_bypasses_confirmation_gate` | FAIL (`False is not true`, line 234) | PASS |
| `tests/test_policy_grant_h3.py` (27 tests) | 26 passed, 1 failed | 27 passed |
| Neighbours (9 files, 193 tests) | 191 passed, 2 failed | 192 passed, 1 failed |

The 1 remaining neighbour failure is the other slice's work,
unchanged by this slice (it failed identically at baseline):

* `test_no_direct_clock.py::test_no_direct_clock_reads_grow` — the
  tests-only clock ratchet; do NOT touch here.

Logs: `~/workspace/cap-sweep-scratch/s94/baseline_target.txt`
(baseline target failure),
`~/workspace/cap-sweep-scratch/s94/baseline_neighbours.txt`
(baseline: 191 dots + 2 F),
`~/workspace/cap-sweep-scratch/s94/after_target.txt` (after: 27
passed), `~/workspace/cap-sweep-scratch/s94/after_neighbours.txt`
(after: 192 dots + 1 F, only the clock ratchet).

Regression check on the other `PermissionGradient` consumers
(`test_agency_authority.py`, `test_agency_adapters_proactive.py`,
`test_fix17_weaknesses.py`): the exact same 12 failures before and
after, measured against a pristine-base worktree at 4d52086
(`~/workspace/cap-sweep-scratch/s94/baseline_gradient_consumers.txt`
vs `after_gradient_consumers.txt`) — zero regressions from the
gradient-label change. Those 12 are pre-existing on this base,
including the sibling H-24 stale test
`test_agency_authority.py::test_explicit_submit_with_grant_allowed`
(bare `True` on non-confirmable `gig.submit`) — see Leftovers.

## Boot result

`python -m nomorals doctor` in an isolated `NM_HOME` (fresh temp dir
`~/workspace/cap-sweep-scratch/s94/nm_home`): **exit code 0**.
Full output: `~/workspace/cap-sweep-scratch/s94/doctor.txt`.
What it actually printed (no "Devon: ready" — `doctor` does not print that):

* `NoMorals Core 0.1.0  profile=workstation`
* database: fresh `nm_home/data/nomorals.db`, schema v0 (latest v96, 96 pending, read-only), 0 tables, integrity ok
* executor: 3 process workers, pools on; disk 95.2 GB free, ok
* python 3.12.3, Linux
* Warnings (pre-existing environment notes, not caused by this slice):
  no LLM provider configured — running on the scripted mock provider;
  native accelerators (vecsim/mlptrain/bpe/memextract) not built —
  pure-Python fallback; optional packages missing (yt_dlp, torch,
  transformers, huggingface_hub, peft).

Note: the first doctor run was interrupted by a VM/runtime restart
mid-run (output cut off after "Error Intelligence System
initialized", no exit code captured); it was re-run cleanly from a
fresh `NM_HOME` and that is the run reported above.

## Ruff

`ruff check tests/test_policy_grant_h3.py nomorals/core/policy.py`:
1 error before and after, unchanged — the pre-existing SIM103 in
`nomorals/core/policy.py:1255` (`_peek_confirmation`: "Return the
negated condition directly"), an unsafe fix, untouched by this slice.
No new findings from the touched lines.

## Leftovers

* `test_no_direct_clock.py::test_no_direct_clock_reads_grow` — the
  tests-only clock ratchet; a different slice's work, untouched here.
* Same H-24 staleness elsewhere, found while scoping this slice
  (not fixed here — single focus was the one neighbour test):
  * `tests/test_agency_authority.py::test_explicit_submit_with_grant_allowed`
    — bare `True` on non-confirmable `gig.submit`, fails identically
    on the pristine base. Same re-pin treatment as slice 43 / this
    slice would apply.
  * `nomorals/agency/adapters.py` docstrings (`may_dm`,
    `may_submit`) still describe bare `explicit=True` as bypassing
    the confirmation gate; under H-24 those calls are refused by the
    policy. Whether the trial pattern should mint structured
    overrides instead is a follow-up design decision, not a test fix.
  * `tests/test_agency_adapters_proactive.py` and
    `tests/test_fix17_weaknesses.py` carry 11 further pre-existing
    failures on this base, identical before/after (see the
    gradient-consumer logs above) — out of scope here.
* Live-box proof (Telegram/WhatsApp taps, user's Windows box) is not
  claimed — this VM only.
