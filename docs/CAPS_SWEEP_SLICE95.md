# Slice 95: re-pin the explicit-submit test to the H-24 contract — bare True never bypasses, on a non-confirmable capability

## What the test pins

`tests/test_agency_authority.py::test_explicit_submit_with_grant_allowed`
pinned the pre-audit explicit-override semantics:

* `policy.allow("gig.submit")` + grant for `gig.submit` + gig `g1` in
  `explicit_submit_ids`
* `auth.may_submit("g1", explicit=True)` (bare `True`) → `allowed`,
  `explicit_override` is `True`

It is the same H-24 staleness slice 94 fixed for `social.dm` in
`tests/test_policy_grant_h3.py`, in another file — this time on the
non-confirmable capability `gig.submit`.

## Baseline failure (pristine base 4b6637e, slice-94 head)

```
FAILED tests/test_agency_authority.py::test_explicit_submit_with_grant_allowed
    def test_explicit_submit_with_grant_allowed():
        policy = Policy()
        policy.allow("gig.submit")
        auth = AgencyAuthority(gradient=PermissionGradient(policy),
                               grant=CapabilitySet.of("gig.submit"),
                               explicit_submit_ids=frozenset({"g1"}))
        decision = auth.may_submit("g1", explicit=True)
>       assert decision.allowed is True
E       assert False is True
E        +  where False = PolicyDecision(allowed=False, reason="explicit_override=True is refused: override_mode='structured' requires a structu...ct_silent', explicit_override=False, audit_id='aud_bcf510305f00', routine_mode='', routine_exempt=False, dry_run=False).allowed

tests/test_agency_authority.py:102: AssertionError
```

Full output: `~/workspace/cap-sweep-scratch/s95/baseline_target.txt`.
Production refuses the bare-`True` override, so the decision is denied.

## Diagnosis (confirmed by probe, not assumed)

* **`gig.submit` is NOT confirmable.** `Capability.CONFIRMABLE` is
  `{db.admin, exec.install, fs.delete, social.bulk, social.dm,
  sys.shutdown}` — `gig.submit` is not in it. So there is no
  confirmation gate standing for this capability at all.
* **The refusal still applies.** `Policy.check` validates the
  override claim BEFORE it can skip any gate, and a claim that fails
  validation is a denial, not a silent fall-through to the token gate
  (`nomorals/core/policy.py`, `Policy.check`). For a non-confirmable
  capability the H-24 outcome is therefore: denied with the
  structured-refusal reason, `explicit_override=False`,
  `needs_confirmation=False` (no gate to need), and the honest
  gradient level for the capability.
* **The bypass still exists, in structured form.** A structured
  `ExplicitOverride` minted from the operator's words
  (`mint_explicit_override("Yes, do it", capability="gig.submit")`)
  allows the check: `allowed`, reason `"granted (explicit owner
  instruction)"`, `explicit_override=True`, gradient `act_silent`.
  Non-confirmable, so no `args_digest` binding is required
  (`_validate_explicit_override` requires the digest only for
  confirmable/oversight actions). Single-use holds: reusing the same
  override is denied (`"explicit override already used (single-use)"`).
* **The plain path already allows here.** `may_submit("g1")` with no
  explicit flag, under the same allow rule + grant, is allowed
  (`granted`, gradient `act_silent`) — the allow rule puts the
  capability at the `act_silent` level, so the gradient's propose
  level never engages. The trial-pattern explicit go-ahead only
  matters where there is no allow rule; there, too, only a structured
  override can bypass the propose level — bare `True` is refused.
* **The gradient label on the refusal is honest.** `level_for(
  "gig.submit")` with the allow rule is `act_silent`, and slice 94's
  production fix (`PermissionGradient.check`) leaves exactly that
  level on a refused decision — it does not stamp a bypass claim.
  The decision is denied with `explicit_override=False`.

Probe (worktree copy — see the import trap below):
`~/workspace/cap-sweep-scratch/s95/probe_h24_gig_submit.py`,
output `~/workspace/cap-sweep-scratch/s95/probe_output_worktree.txt`.

### Import trap found while probing (worth knowing, not a bug)

The shared venv `~/.venv-s10` carries an editable install of
`nomorals` pointing at `~/workspace/nomorals-2.0/nomorals` — a
*different checkout* from this worktree. A probe script run by path
from outside the worktree resolves `nomorals` through that editable
finder and tests the OTHER checkout (which predates slice 94's
honest-label fix: its refused decision reported
`explicit_override=True`). Running from inside the worktree (cwd on
`sys.path`) or with `PYTHONPATH=<worktree>` uses the worktree copy.
All numbers in this doc are from the worktree copy, confirmed by the
pytest failure repr and by a minimal run from the worktree root.
Pytest runs from the worktree root are unaffected.

## The H-24 contract evidence (the test is the wrong side)

Production is correct; the test is stale. Same evidence as slice 94
(`docs/CAPS_SWEEP_SLICE94.md`):

* H-24 audit fix, commit `73e1daf` (2026-12-10): bare `True` never
  bypasses the confirmation gate; the bypass in its H-24 form is a
  structured override minted from the operator's words
  (`mint_explicit_override(...)`) with matching context.
* `Policy.check` docstring: `"structured"` — pass an
  `ExplicitOverride` minted by `mint_explicit_override` from a real
  operator turn (exact operator message, matched phrase logged,
  single-use, args-digest-bound for confirmable actions). Bare
  `True` is refused.
* `Policy._validate_explicit_override`: `"explicit_override=True is
  refused: override_mode='structured' requires a structured
  ExplicitOverride minted from a real operator turn
  (Policy.mint_explicit_override); bare True never bypasses the
  confirmation gate"`.
* `PermissionGradient` class docstring: "A bare
  `explicit_override=True` is refused by the underlying policy
  (H-24)."
* Corroborating passing tests from the audit-fix commit,
  `tests/test_audit_fix_policy.py::TestExplicitOverride`:
  `test_bare_true_refused_in_structured_mode`,
  `test_structured_override_bypasses_confirm_once`,
  `test_message_mode_accepts_exact_operator_message_non_confirmable`
  (message mode, not the default structured mode).

Fixing production to let bare `True` bypass again would be a real
security regression — it would re-open the hole H-24 closed (an
agent-supplied flag bypassing with no real operator turn behind it).
The test predates the fix and was never updated; production is the
only voice for the current contract, and the audit-fix tests agree
with it.

## Root cause

Stale test, one part: the test was written when bare
`explicit_override=True` bypassed. Audit H-24 removed that: an
override must be a structured `ExplicitOverride` minted from a real
operator turn. `AgencyAuthority.may_submit` still passes the bool
straight through (`adapters.py:169-170`,
`explicit_override=True`), so the H-24 refusal surfaces as a denial
at the agency layer. No production wart was found here — slice 94
already fixed the gradient labelling this decision flows through
(the refused decision honestly reports `explicit_override=False` and
the `level_for` gradient), so no production change was needed.

## The fix

### Test side only — re-pin, not a weakening (`tests/test_agency_authority.py`)

Only `test_explicit_submit_with_grant_allowed` changed, with a
comment citing the evidence above. The test name is kept: the
structured override with grant IS allowed, so the name still
describes the bypass pin.

* bare `explicit=True` via `may_submit`: denied,
  `explicit_override` is `False`, `needs_confirmation` is `False`
  (non-confirmable — no gate stands), reason names `"structured"`,
  gradient is the honest `level_for` (`act_silent`, from the allow
  rule) — the H-24 refusal pin
* structured override minted from the operator's words
  (`mint_explicit_override("Yes, do it", capability="gig.submit")`),
  passed with the matching context (`{"gig_id": "g1"}`, the same
  context `may_submit` passes) through `auth.gradient.check` — the
  layer `may_submit` delegates to, exactly as slice 94 pinned it:
  `allowed`, `explicit_override` is `True`, gradient `act_silent`
  — the bypass pin, preserved

No assertion was deleted to make the test pass: the "bare True
allows" assertions are replaced by the corresponding H-24 assertions
("bare True denied with a structured reason" + "structured override
allows"). No production file changed; no cap/limit was touched.

## Before / after test numbers

| Suite | Before (base 4b6637e) | After |
|---|---|---|
| `test_explicit_submit_with_grant_allowed` | FAIL (`assert False is True`, line 102) | PASS |
| `tests/test_agency_authority.py` (14 tests) | 13 passed, 1 failed | 14 passed |
| Neighbours `test_agency_adapters_proactive.py` + `test_fix17_weaknesses.py` (76 tests) | 65 passed, 11 failed | 65 passed, 11 failed — failure set identical by name (verified with `diff`), zero regressions |

The 11 neighbour failures are pre-existing on this base, identical
in set to slice 94's count for these files (slice 94 recorded 12
failures across the three gradient-consumer files: these 11 + this
slice's target test). Failure set (baseline, verified by name, not
just count):

* `test_agency_adapters_proactive.py`:
  `test_gigs_submit_requires_explicit_plus_authority`,
  `test_gigs_submission_evidence_honesty_regression`,
  `test_shift_job_idempotent_and_stale_replaced`
* `test_fix17_weaknesses.py`:
  `test_3_settings_carry_location_defaults`,
  `test_6_leads_send_dm_executor`,
  `test_6_leads_contact_trigger_sends_when_authorized`,
  `test_9_boomplay_search_live`,
  `test_13_tool_loop_kills_isolated_tool`,
  `test_14_replay_restores_actual_types`,
  `test_14_replay_restores_types_across_restart`,
  `test_16_layering_green`

Logs: `~/workspace/cap-sweep-scratch/s95/baseline_target.txt`
(baseline target failure),
`~/workspace/cap-sweep-scratch/s95/baseline_gradient_consumers.txt`
(baseline neighbours),
`~/workspace/cap-sweep-scratch/s95/after_target.txt` (after: 14
passed), `~/workspace/cap-sweep-scratch/s95/after_gradient_consumers.txt`
(after neighbours).

## Boot result

`python -m nomorals doctor` in an isolated `NM_HOME` (fresh temp dir
`~/workspace/cap-sweep-scratch/s95/nm_home`): **exit code 0**.
Full output: `~/workspace/cap-sweep-scratch/s95/doctor.txt`.
What it actually printed (no "Devon: ready" — `doctor` does not print that):

* `NoMorals Core 0.1.0  profile=workstation`
* database: fresh `nm_home/data/nomorals.db`, schema v0 (latest v96, 96 pending, read-only), 0 tables, integrity ok
* executor: 3 process workers, pools on; disk 95.0 GB free, ok
* python 3.12.3, Linux
* Warnings (pre-existing environment notes, not caused by this slice):
  no LLM provider configured — running on the scripted mock provider;
  native accelerators (vecsim/mlptrain/bpe/memextract) not built —
  pure-Python fallback; optional packages missing (yt_dlp, torch,
  transformers, huggingface_hub, peft).

## Ruff

`ruff check tests/test_agency_authority.py`: 1 error before and after,
unchanged — the pre-existing I001 in the import block (unsorted
imports, lines 12–25), untouched by this slice (no imports added or
changed). No new findings from the touched lines.

## Leftovers

* `nomorals/agency/adapters.py` docstrings (`may_dm`/`may_submit`)
  still describe bare `explicit=True` as bypassing the confirmation
  gate; under H-24 those calls are refused by the policy. Whether the
  trial pattern should mint structured overrides instead is a
  follow-up design decision, not a test fix — and `may_submit`
  itself takes only the bool, so a structured override cannot
  currently be expressed through it (the re-pinned test pins the
  bypass through `auth.gradient.check`, the layer it delegates to;
  the `auth.check` pass-through was probed and also allows).
* The 11 pre-existing failures in
  `tests/test_agency_adapters_proactive.py` /
  `tests/test_fix17_weaknesses.py` (listed above) — other slices'
  work, untouched here.
* Live-box proof (Telegram/WhatsApp taps, user's Windows box) is not
  claimed — this VM only.
