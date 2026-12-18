# Slice 97: structured overrides through the executor entry points — `LeadsAdapter.send_dm` / `GigsAdapter.submit`

## What the entry points accepted

Slice 96 added an optional structured `override=` parameter to
`AgencyAuthority.may_dm` / `may_submit` in
`nomorals/agency/adapters.py` (see `docs/CAPS_SWEEP_SLICE96.md`),
but the executor entry points one layer up still took only the bool:

* `LeadsAdapter.send_dm(lead, *, draft="", authority=None, explicit=False)`
* `GigsAdapter.submit(gig_id, *, explicit=False, authority=None)`

Both passed the bool straight through to `may_dm` / `may_submit`,
and their docstrings still described `explicit=True` as bypassing
the confirmation gate — the same stale claim slice 96 fixed on
`may_dm` / `may_submit` itself:

* `send_dm`: "`explicit=True` means the owner approved THIS draft
  (trial pattern: the confirmation gate is bypassed, deny/grant/
  biometric still apply)".
* `submit` had no such sentence in its own docstring, but its
  behaviour was the same shape: the only way to express an explicit
  go-ahead was the bool, which the policy refuses under H-24.

Callers (grep of the repo):

* `send_dm`: `nomorals/agency/systems.py:1119` (the leads contact
  step — passes `authority=self.authority, explicit=bool(approved)`,
  no override yet), `tests/test_batchd_autonomy_repairs.py:176`
  (`authority=None`, no bool), `tests/test_fix17_weaknesses.py:398,
  418, 458` (bool-only callers, including the two pre-existing
  failures listed below).
* `submit`: no runtime caller of `GigsAdapter.submit` exists yet in
  `nomorals/` (the gigs step in `systems.py` drafts follow-ups only);
  callers are the tests in `test_agency_adapters_proactive.py`
  (bool-only) and the `FakeGigs` test double, which mirrors the old
  bool-only logic and is a fake, not the real adapter.

## The fix

### Design — the same `override=` convention as slice 96

* `send_dm(lead, *, draft="", authority=None, explicit=False, override=None)`
* `submit(gig_id, *, explicit=False, authority=None, override=None)`
* `override` is typed `Any` — the agency layer never imports `core`,
  exactly as slice 96 did for `may_dm` / `may_submit`. It is passed
  straight through to `may_dm(draft=..., explicit=..., override=...)`
  / `may_submit(gig_id, explicit=..., override=...)`; when it is
  given it takes precedence over the bool inside `may_dm` /
  `may_submit`, and the bool branches are untouched, so existing
  callers behave exactly as before.

Two fail-closed edges, both new paths only (no existing caller can
hit them — no caller passed `override=` before):

* **Override with no authority.** `may_dm` / `may_submit` is the
  only place an override can be validated (capability match,
  single-use, expiry, args-digest binding). With `authority=None`
  there is nothing to validate it against, so both entry points
  refuse with `"structured override needs an authority to validate
  it — no authority given"` instead of treating the override as a
  send/submit instruction. (For `send_dm` this is a deliberate
  tightening of the no-authority path *only when an override is
  supplied*: the existing no-authority, no-override send still
  proceeds — the caller takes responsibility — and is pinned by
  test.)
* **Old-style duck-typed authority.** `send_dm` already had a
  `TypeError` fallback for authorities whose `may_dm` takes fewer
  arguments; it is extended to the new call, and `submit` gains
  the same fallback (it had none — passing `override=` to an
  authority without that parameter would otherwise have raised).
  When `override` is `None` the fallback behaves exactly as
  before. When `override` is given and the authority cannot take
  it, the entry point refuses (`"authority does not accept
  structured overrides"`) rather than silently downgrading to the
  bool — a silent downgrade would spend the operator's instruction
  on a weaker claim.

No gate was weakened: letting bare `True` bypass again would be the
real security regression H-24 closed. The bool path is byte-for-byte
the old behaviour; the only new allow path is a policy-validated
structured override. No cap/limit was touched.

### Docstrings rewritten (`nomorals/agency/adapters.py`)

* `send_dm`: states H-24 (bare `explicit=True` NEVER bypasses; the
  policy refuses it), names the structured bypass path with a worked
  example (`send_dm(lead, draft=draft, authority=auth,
  override=policy.mint_explicit_override("Yes, do it",
  capability="social.dm", args_digest="dm-abc"))`), notes the
  args-digest binding requirement for the confirmable capability and
  that `override` takes precedence over the bool, and that an
  override with no authority is refused.
* `submit`: same H-24 statement and worked example
  (`submit("g1", authority=auth, override=policy.
  mint_explicit_override("Yes, do it", capability="gig.submit"))`),
  states the override is not gated by `explicit_submit_ids` (that
  list scopes only the bool), and keeps the bool behaviour
  documented with its true outcome.

### Tests (`tests/test_agency_adapters_proactive.py`, 13 new)

Seven through `send_dm`, six through `submit`:

* `test_send_dm_structured_override_allowed_through_entry_point` —
  minted, args-digest-bound override through `send_dm` sends
  (`sent`, store `dmed`, evidence carries platform/contact/draft);
  reusing the same override is denied (`"already used"`,
  single-use through the entry point, sender called once).
* `test_send_dm_bare_true_still_refused_through_entry_point` —
  `explicit=True` denied, reason names `"structured"`, sender never
  called, store stays `new` (the slice-94 pin, now at the executor
  entry point).
* `test_send_dm_override_wins_over_bare_bool` — override +
  `explicit=True` sends; the structured override wins.
* `test_send_dm_unbound_override_refused_through_entry_point` — an
  override minted without `args_digest` for confirmable
  `social.dm` is refused (reason names `args_digest`).
* `test_send_dm_override_without_authority_refused` — override with
  `authority=None` is refused (reason names `authority`), nothing
  sent.
* `test_send_dm_bool_callers_unchanged` — plain call and
  `override=None` agree (confirmable gate denies, draft held);
  no-authority, no-override send still proceeds (existing
  behaviour, pinned).
* `test_send_dm_old_style_authority_still_works` — a duck-typed
  authority whose `may_dm` takes only the bool still sends (the
  `TypeError` fallback).
* `test_submit_structured_override_allowed_through_entry_point` —
  minted override through `submit` submits with real evidence;
  the gig is deliberately NOT in `explicit_submit_ids`; reusing
  the override is denied (`"already used"`, applier called once).
* `test_submit_bare_true_still_refused_through_entry_point` —
  `explicit=True` with grant + gig in the trial list is still
  refused (reason names `"structured"`), applier never called
  (the slice-95 pin, now at the executor entry point).
* `test_submit_override_wins_over_bare_bool` — override +
  `explicit=True` submits.
* `test_submit_override_without_authority_refused` — override with
  no authority is refused, applier never called.
* `test_submit_bool_callers_unchanged` — plain call and
  `override=None` agree (allowed here: allow rule + grant, per
  slice 96); no-authority, no-explicit still refuses (trial
  pattern); no-authority + `explicit=True` still submits (existing
  no-gate path, pinned).
* `test_submit_old_style_authority_still_works` — a duck-typed
  authority whose `may_submit` takes only the bool still submits
  (the new `TypeError` fallback).

New tests verified to fail on the pristine base (before the fix):
9 failed with `TypeError: ... got an unexpected keyword argument
'override'` (the structured path did not exist yet at these entry
points — the two `override_wins` tests, the two structured-override
tests, the two without-authority override tests, the unbound-DM
test, and the two `override=None` pins in the bool-callers tests); the 4 remaining new tests already passed on base, as they
should — they pin existing behaviour (bare-True refusal × 2,
old-style-authority fallback × 2). Logs:
`~/workspace/cap-sweep-scratch/s97/new_tests_on_base.txt`,
`~/workspace/cap-sweep-scratch/s97/new_tests_on_base_wins.txt`.
(The fail-on-base check was done by restoring the base
`adapters.py` from git with the new tests in place and restoring
the fixed copy afterwards from a backup — no `git stash` used.)

## Before / after test numbers

Worktree copy verified before trusting results (the shared venv
`~/.venv-s10` carries an editable install pointing at
`~/workspace/nomorals-2.0/nomorals`, a different checkout — all runs
from inside this worktree, `nomorals.__file__` confirmed as the
worktree copy). `TMPDIR=~/workspace/cap-sweep-scratch/s97/tmp`.

Note: this environment's `pytest -q` does not print the
`N passed, M failed` summary line, so counts below are derived
from collected-test counts plus the FAILED-name lists.

| Suite | Before (base 9c83410) | After |
|---|---|---|
| New slice-97 tests (13) | 9 fail (`TypeError: override`), 4 pass (existing-behaviour pins) | 13 passed |
| `tests/test_agency_adapters_proactive.py` (49 tests) | 36 tests: 33 passed, 3 failed | 46 passed, 3 failed (pre-existing) |
| `tests/test_agency_authority.py` (19 tests) | 19 passed | 19 passed |
| Authority set: `test_agency_authority.py` + `test_policy_grant_h3.py` + `test_audit_fix_policy.py` + `test_argument_bound_policy.py` | 97 passed (slice 96 baseline; re-verified after: 102) | 102 passed, 0 failed |
| Neighbours: `test_agency_adapters_proactive.py` + `test_fix17_weaknesses.py` (89 tests) | 76 tests: 65 passed, 11 failed | 78 passed, 11 failed — failure set identical by name (verified with `diff`) |

The 11 neighbour failures are the pre-existing ones slice 96 listed,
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

Logs: `~/workspace/cap-sweep-scratch/s97/baseline_authority.txt`
(19 passed), `~/workspace/cap-sweep-scratch/s97/baseline_neighbours.txt`
(11 failed),
`~/workspace/cap-sweep-scratch/s97/baseline_neighbours_failed.txt`
(failure names),
`~/workspace/cap-sweep-scratch/s97/after_new_tests.txt` (13 passed),
`~/workspace/cap-sweep-scratch/s97/after_target.txt` (46 passed, 3
failed), `~/workspace/cap-sweep-scratch/s97/after_authority_full.txt`
(102 passed, 0 failed),
`~/workspace/cap-sweep-scratch/s97/after_neighbours.txt` (78 passed,
11 failed),
`~/workspace/cap-sweep-scratch/s97/after_neighbours_failed.txt`
(failure names — `diff` against baseline: identical).

## Boot result

`python -m nomorals doctor` in an isolated `NM_HOME` (fresh temp dir
`~/workspace/cap-sweep-scratch/s97/nm_home`): **exit code 0**.
Full output: `~/workspace/cap-sweep-scratch/s97/doctor.txt`.
What it actually printed (no "Devon: ready" — `doctor` does not print that):

* `NoMorals Core 0.1.0  profile=workstation`
* database: fresh `nm_home/data/nomorals.db`, schema v0 (latest v96, 96 pending, read-only), 0 tables, integrity ok
* executor: 3 process workers, pools on; disk 94.7 GB free, ok
* python 3.12.3, Linux
* Warnings (pre-existing environment notes, not caused by this slice):
  no LLM provider configured — running on the scripted mock provider;
  native accelerators (vecsim/mlptrain/bpe/memextract) not built —
  pure-Python fallback; optional packages missing (yt_dlp, torch,
  transformers, huggingface_hub, peft).

Note: the doctor run took ~4 minutes wall time on this VM (slow box,
parallel slice work); it completed cleanly with exit 0.

## Ruff

`ruff check nomorals/agency/adapters.py tests/test_agency_adapters_proactive.py`:
10 errors before and after, identical set (verified with `diff` on
the sorted findings) — 6× E741 (`l` as a variable name), 1× F401
(`pytest` imported but unused in the test file), 3× I001 (import
block sorting). No new findings from the touched lines.

## Leftovers

* The 11 pre-existing failures in
  `tests/test_agency_adapters_proactive.py` /
  `tests/test_fix17_weaknesses.py` (listed above) — other slices'
  work, untouched here. Note in particular
  `test_6_leads_send_dm_executor` and
  `test_6_leads_contact_trigger_sends_when_authorized` assert the
  old (false) claim that `explicit=True` sends a DM through the
  entry point; under H-24 they fail, and fixing them belongs to
  whichever slice owns those tests — this slice only pinned the
  true behaviour through the entry points.
* `nomorals/agency/systems.py:1119` (the leads contact step) still
  passes only `explicit=bool(approved)` into `send_dm` — its
  comment still says the send "goes through the explicit-override
  path", which is the same stale claim this slice fixed in the
  entry-point docstrings. Threading a minted override through the
  systems layer (where the operator's approval turn lives) is a
  follow-up; it was out of this slice's stated scope
  (`send_dm` / `submit` and their docstrings only).
* The `FakeGigs` test double in
  `tests/test_agency_adapters_proactive.py` still mirrors the old
  bool-only `submit` logic; it is a fake, not the real adapter,
  and the pre-existing `test_gigs_submit_requires_explicit_plus_
  authority` failure (which uses it) is untouched here.
* Live-box proof (Telegram/WhatsApp taps, user's Windows box) is not
  claimed — this VM only.
