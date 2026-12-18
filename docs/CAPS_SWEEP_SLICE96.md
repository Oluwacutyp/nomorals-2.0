# Slice 96: structured overrides through the agency adapters — fix the `may_dm` / `may_submit` docstrings and close the design gap slice 95 flagged

## What the docstrings claimed

`nomorals/agency/adapters.py`, `AgencyAuthority.may_dm` (slice-95 head):

> "DM decision. `social.dm` is confirmable: autonomous sends need a
> confirmation token (gradient denies without one), while
> `explicit=True` is the trial pattern — the owner explicitly approved
> THIS draft, so the confirmation gate is bypassed (deny rules, grants,
> and biometric still apply)."

`AgencyAuthority.may_submit`:

> "`explicit=True` + gig in `explicit_submit_ids` → the owner's
> explicit instruction for THAT gig: gradient bypassed, but deny rules,
> grants, and biometric still apply."

Both are false under H-24 (audit fix `73e1daf`, 2026-12-10; see
`docs/CAPS_SWEEP_SLICE94.md` / `docs/CAPS_SWEEP_SLICE95.md`): a bare
`True` never bypasses the confirmation gate — `Policy.check`
validates the override claim BEFORE any gate and a failed claim is a
denial, not a fall-through. Slices 94–95 proved it at the gradient
layer (`social.dm`) and the adapter layer (`gig.submit`):
`may_submit("g1", explicit=True)` is denied with the structured
refusal reason. The docstrings kept promising the removed bypass.

## The design gap slice 95 flagged

`may_submit` took only the bool, so a structured override could not
be expressed through it at all: the re-pinned slice-95 test had to pin
the bypass through `auth.gradient.check`, the layer `may_submit`
delegates to. Same for `may_dm`. The H-24 bypass existed only below
the adapter layer.

## The fix

### Design decision — an optional `override=` parameter

`may_dm` and `may_submit` now accept an optional structured override
in addition to the existing bool, which keeps its current H-24 meaning
exactly (bare `True` is refused by the policy, never a bypass):

* `may_dm(*, draft="", explicit=False, override=None)`
* `may_submit(gig_id, *, explicit=False, draft="", override=None)`
* `AgencyAuthority.check`'s `explicit_override` annotation widened
  from `bool` to `Any` (it already passed the value straight through
  to `gradient.check`, which accepts `Any`); its docstring now states
  the H-24 contract. No new type is introduced at the agency layer —
  the agency layer never imports `core` (layering: agency is L0), so
  the override is typed `Any` and validated entirely by the injected
  policy, exactly like the gradient it delegates to.

How the structured override is expressed through the adapters:

* **`may_submit`**: when `override` is not None it is passed straight
  through to `check(CAP_SUBMIT, explicit_override=override,
  context={"gig_id": gig_id})` — the same context the bool path passes.
  The override is itself the operator's instruction (the policy
  validates capability match, single-use, and expiry), so it is NOT
  gated by the trial-pattern `explicit_submit_ids` list — that list
  scopes only the weak bool go-ahead. When `override` is given it
  takes precedence over the bool; the bool branches below are
  untouched, so existing callers behave exactly as before.
* **`may_dm`**: when `override` is not None it is passed through as
  `explicit_override=override` with
  `context={"args_digest": override.args_digest}`. `social.dm` is
  confirmable, so the policy requires an args-digest-bound override
  and refuses an unbound one — the adapter passes the override's own
  digest as the call context so the policy can match the exact
  arguments approved (the same context slice 94 passed at the gradient
  layer). The digest is not invented by the adapter: it is the digest
  the operator's mint carried. A wrong-type value degrades to a policy
  refusal (`getattr(override, "args_digest", None)` → `None` → the
  policy refuses an unbound override for a confirmable capability)
  rather than raising — `check()` never raises (fail closed).

No gate was weakened: letting bare `True` bypass again would be the
real security regression H-24 closed (an agent-supplied flag bypassing
confirmation with no real operator turn behind it). The bool path is
byte-for-byte the old behaviour; the only new allow path is a
policy-validated structured override. No cap/limit was touched.

### Docstrings rewritten (`nomorals/agency/adapters.py`)

* `may_dm`: states H-24 (bare `explicit=True` NEVER bypasses; the
  policy refuses it), names the structured bypass path with a worked
  example (`may_dm(override=policy.mint_explicit_override("Yes, do
  it", capability="social.dm", args_digest="dm-abc"))`), notes the
  args-digest binding requirement for the confirmable capability and
  that `override` takes precedence over the bool.
* `may_submit`: same H-24 statement and worked example
  (`may_submit("g1", override=policy.mint_explicit_override("Yes, do
  it", capability="gig.submit"))`), states the override is not gated
  by `explicit_submit_ids` (that list scopes only the bool), and keeps
  the bool branches documented with their true (refused) outcome.
* `check`: docstring records that `explicit_override` accepts a bare
  bool or a structured override, and the H-24 contract.

### Tests (`tests/test_agency_authority.py`, 5 new)

* `test_may_submit_structured_override_allowed_through_adapter` —
  minted override through `may_submit` allows (`allowed`,
  `explicit_override` is `True`, gradient `act_silent`); the gig is
  deliberately NOT in `explicit_submit_ids`; reusing the same
  override is denied (`"already used"`, single-use through the
  adapter).
* `test_may_submit_bool_callers_unchanged` — plain call and
  `override=None` agree; bare `True` still refused with the
  structured reason; the trial-pattern gate on the bool is unchanged
  (explicit for a gig not in the list is denied at the adapter with
  `"no explicit go-ahead"`).
* `test_may_dm_bare_true_still_refused` — `may_dm(explicit=True)`
  denied, `needs_confirmation`, `explicit_override` is `False`,
  reason names `"structured"`, gradient `act_with_approval` (the
  slice-94 pin, now at the adapter layer).
* `test_may_dm_structured_override_allowed_through_adapter` — minted,
  args-digest-bound override through `may_dm` allows
  (`act_silent`); a second override with `explicit=True` also given
  allows — the structured override wins over the bare bool.
* `test_may_dm_unbound_override_refused` — an override minted without
  `args_digest` for confirmable `social.dm` is refused by the policy
  through the adapter (reason names `args_digest`).

New tests verified to fail on the pristine base (before the fix):
4 failed with `TypeError: ... got an unexpected keyword argument
'override'` (the structured path did not exist yet); the bare-True
refusal pin already passed on base, as it should — it pins existing
behaviour. Log: `~/workspace/cap-sweep-scratch/s96/new_tests_on_base.txt`.

## Before / after test numbers

Worktree copy verified before trusting results (the shared venv
`~/.venv-s10` carries an editable install pointing at
`~/workspace/nomorals-2.0/nomorals`, a different checkout — all runs
from inside this worktree, `nomorals.__file__` confirmed as the
worktree copy). `TMPDIR=~/workspace/cap-sweep-scratch/s96/tmp`.

| Suite | Before (base 98fb1ee) | After |
|---|---|---|
| `tests/test_agency_authority.py` (14 tests) | 14 passed | 19 passed (14 + 5 new) |
| Authority set: `test_agency_authority.py` + `test_policy_grant_h3.py` + `test_audit_fix_policy.py` + `test_argument_bound_policy.py` | 97 passed | 102 passed, 0 failed |
| Neighbours: `test_agency_adapters_proactive.py` + `test_fix17_weaknesses.py` (76 tests) | 65 passed, 11 failed | 65 passed, 11 failed — failure set identical by name (verified with `diff`) |

The 11 neighbour failures are the pre-existing ones slice 95 listed,
unchanged (other slices' work, untouched here):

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

Logs: `~/workspace/cap-sweep-scratch/s96/baseline_authority_v.txt`
(97 passed), `~/workspace/cap-sweep-scratch/s96/baseline_neighbours_v.txt`
(65 passed, 11 failed),
`~/workspace/cap-sweep-scratch/s96/baseline_neighbours_failed.txt`
(failure names),
`~/workspace/cap-sweep-scratch/s96/new_tests_on_base.txt` (4 new tests
fail on base), `~/workspace/cap-sweep-scratch/s96/after_target.txt`
(19 passed), `~/workspace/cap-sweep-scratch/s96/after_authority.txt`
(102 passed), `~/workspace/cap-sweep-scratch/s96/after_neighbours.txt`
(65 passed, 11 failed, set identical).

## Boot result

`python -m nomorals doctor` in an isolated `NM_HOME` (fresh temp dir
`~/workspace/cap-sweep-scratch/s96/nm_home`): **exit code 0**.
Full output: `~/workspace/cap-sweep-scratch/s96/doctor.txt`.
What it actually printed (no "Devon: ready" — `doctor` does not print that):

* `NoMorals Core 0.1.0  profile=workstation`
* database: fresh `nm_home/data/nomorals.db`, schema v0 (latest v96, 96 pending, read-only), 0 tables, integrity ok
* executor: 3 process workers, pools on; disk 94.8 GB free, ok
* python 3.12.3, Linux
* Warnings (pre-existing environment notes, not caused by this slice):
  no LLM provider configured — running on the scripted mock provider;
  native accelerators (vecsim/mlptrain/bpe/memextract) not built —
  pure-Python fallback; optional packages missing (yt_dlp, torch,
  transformers, huggingface_hub, peft).

Note: the doctor run took ~4 minutes wall time on this VM (slow box,
parallel slice work); it completed cleanly with exit 0.

## Ruff

`ruff check nomorals/agency/adapters.py tests/test_agency_authority.py`:
3 errors before and after, unchanged — the pre-existing I001 in
`adapters.py` imports, E741 (`l` in `adapters.py:805`), and I001 in
the test file's import block. No new findings from the touched lines.

## Leftovers

* The 11 pre-existing failures in
  `tests/test_agency_adapters_proactive.py` /
  `tests/test_fix17_weaknesses.py` (listed above) — other slices'
  work, untouched here.
* `LeadsAdapter.send_dm` and `GigsAdapter.submit` in the same file
  still take only the bool `explicit` and pass it through to
  `may_dm` / `may_submit` — the structured override cannot yet be
  expressed through those executor entry points, and their docstrings
  still describe `explicit=True` as bypassing the confirmation gate
  (same stale claim this slice fixed on `may_dm` / `may_submit`).
  Threading `override=` through them is a follow-up; it was out of
  this slice's stated scope (`may_dm` / `may_submit` and their
  docstrings only).
* Live-box proof (Telegram/WhatsApp taps, user's Windows box) is not
  claimed — this VM only.
