# CAPS SWEEP — Slice 99: re-pin the last adapter-level H-24 test, survey the neighbours

## What changed

Tests only. No production code changed: the H-24 contract (commit
`73e1daf`, slices 94–98) was already implemented in production at base
`c383eb1f`; what remained was three tests still asserting the old false
claim that a bare `explicit=True` sends/submits. This slice re-writes
those three to the H-24 contract and surveys the seven other
pre-existing neighbour failures, which have different causes and are
left as diagnosed leftovers.

### `tests/test_fix17_weaknesses.py` — the primary leftover

* `test_6_leads_send_dm_executor` re-written (was the slice-98
  leftover at line 383). The old version called `LeadsAdapter.send_dm`
  directly with bare `explicit=True` and asserted the DM sends, with
  the stale comment "explicit=True: the owner approved THIS draft
  (trial pattern) — the confirmable gate is bypassed". Under H-24
  the policy refuses a bare bool, so the send never happened. The
  re-write mints a structured override the same way slice 97 proved
  the entry point and slice 98 proved the systems layer:
  `policy.mint_explicit_override("Yes, do it",
  capability="social.dm",
  args_digest=_expected_dm_digest98(lead, draft))` — args-digest-bound
  to exactly this lead + draft, minted from the same `Policy`
  instance behind the authority's gradient — and passes it as
  `override=`. Same assertions as before (sent, sender saw `+2341`,
  store status `dmed`): the intent (proving the DM executor path
  works when authorised) is unchanged, only the authorisation
  mechanism is.
* New `test_6_leads_send_dm_bare_explicit_refused` — the other half
  of the re-write, as a separate case: bare `explicit=True` with an
  allow rule AND a grant is refused (`"structured"` in the reason),
  the sender is never called, the lead stays `"new"`. This is the
  stale claim itself, pinned as a refusal.

### `tests/test_agency_adapters_proactive.py` — the two gigs tests

* `test_gigs_submit_requires_explicit_plus_authority`: the leg
  "explicit for THIS gig + policy grant → submitted" asserted the
  superseded claim (failed at line 544). It now pins the refusal
  first (bare `explicit=True` for this gig with a grant →
  `submit_attempted`, nothing submitted) and then submits on a
  structured override minted from the operator's words
  (`policy2.mint_explicit_override("Yes, do it",
  capability="gig.submit")`, passed as `override=`), asserting
  `submitted` + evidence and `gigs.submitted == ["g1"]`. The other
  legs are untouched (autonomous → proposal, explicit-not-for-this-gig
  → denied, explicit-for-this-gig-but-no-grant → denied).
* `test_gigs_submission_evidence_honesty_regression`: both legs now
  mint a structured override (one fresh override per leg) instead of
  passing bare `explicit=True`. This matters beyond the first leg:
  under H-24 the old second leg passed for the WRONG reason (the
  bare bool was refused before the applier was ever reached), so it
  never tested the honesty check at all. Now the gate lets the call
  reach the applier and the evidence decides — real
  `submission_evidence` submits, empty evidence stays
  `submit_attempted`.
* `FakeGigs.submit` (line 205) — touched, because the failing test
  in this slice's scope requires it (see below). It now accepts
  `override=None` and forwards it to `may_submit` (mirroring the
  real `GigsAdapter.submit` signature), and refuses an override
  with no authority instead of treating it as a submit instruction
  (same fail-closed edge as the real adapter). With `override=None`
  every existing caller behaves exactly as before; the only other
  `FakeGigs.submit` callers are the legs of the test above.

Why the `FakeGigs` touch was required: `FakeGigs.submit` mirrored
the old bool-only surface — it called `authority.may_submit(gig_id,
explicit=explicit)` with no way to carry a structured override, so
there was no test-side route to express the H-24 authorisation
through the fake at all. The alternative (re-writing the test to use
the real `GigsAdapter`) would have deleted the test's subject — the
fake's own trial-pattern surface — instead of fixing it. The change
is confined to the test double; no production file was touched.

## H-24 reasoning

* H-24: bare `explicit_override=True` / `explicit=True` NEVER
  bypasses the confirmation gate — the policy refuses the claim
  outright (a failed claim is a denial, even with an allow rule and
  a grant; see `Policy.check` / `_validate_explicit_override` in
  `nomorals/core/policy.py`). The only bypass is a structured
  `ExplicitOverride` minted from the operator's words via
  `Policy.mint_explicit_override(...)` with matching context,
  single-use, expiry-validated, args-digest-bound for confirmable
  `social.dm`.
* No gate was weakened: this slice adds no minting API, no new
  override type, no production change at all. The re-written tests
  exercise exactly the paths slices 96–98 built (mint → `override=`
  → policy-validated send/submit), and the new refusal test pins
  the gate holding where the old test claimed it opened.
* The honesty-regression fix is a genuine test-strengthening, not a
  re-wording: the old second leg could not distinguish "refused by
  the gate" from "held back by empty evidence"; the new leg can.

## Tests

All runs from inside the worktree with
`PYTHONPATH=<worktree>` and `TMPDIR=~/workspace/cap-sweep-scratch/s99/tmp`
(the shared venv `~/.venv-s10` carries an editable install of
`nomorals` pointing at a DIFFERENT checkout; `nomorals.__file__` was
verified to be the worktree copy before trusting any result).

### Fail-on-base (pristine base `c383eb1f`, via `git archive` extraction)

Base checkout at
`~/workspace/cap-sweep-scratch/s99/base-checkout` (log:
`base_old_tests.txt`):

* The OLD versions of the three tests FAIL on base, as they must —
  that is the stale claim reproduced on the pristine base:
  `test_6_leads_send_dm_executor`,
  `test_gigs_submit_requires_explicit_plus_authority`,
  `test_gigs_submission_evidence_honesty_regression`.
* The NEW versions of all four tests (the three re-writes plus the
  new bare-refusal test) PASS on base (log:
  `base_new_tests.txt`, new test files copied into the base
  checkout). That is expected and stated honestly: this slice is
  tests-only — production already implements the H-24 contract, so
  the re-written tests pin already-correct behaviour rather than
  proving new production behaviour. The before/after movement below
  is the old pins failing → the new pins passing.

### Before / after (same command)

`pytest tests/test_agency_adapters_proactive.py
tests/test_agency_authority.py tests/test_fix17_weaknesses.py -q`:

| | total | passed | failed |
|---|---|---|---|
| Before (base `c383eb1f`) | 114 | 104 | 10 |
| After | 115 | 108 | 7 |

(+1 total is the new `test_6_leads_send_dm_bare_explicit_refused`.)

Failure names, before vs after — `diff` of the sorted failure lists
shows exactly THREE changes, all removals, zero NEW failures
(logs: `~/workspace/cap-sweep-scratch/s99/before_main.txt`,
`after_main.txt`, `before_main_failed.txt`,
`after_main_failed.txt`):

* GONE (fixed by this slice):
  `test_gigs_submit_requires_explicit_plus_authority`,
  `test_gigs_submission_evidence_honesty_regression`,
  `test_6_leads_send_dm_executor`.

Authority set (`test_agency_authority.py`,
`test_argument_bound_policy.py`, `test_audit_fix_policy.py`,
`test_policy_grant_h3.py`): **102 passed / 0 failed** before and
after (logs: `before_authority.txt`, `after_authority.txt`).

### The 10-failure survey (before) — fixed vs leftover

| Failure | Cause (one line) | This slice |
|---|---|---|
| `test_agency_adapters_proactive.py::test_gigs_submit_requires_explicit_plus_authority` | Same superseded H-24 claim: bare `explicit=True` + grant + `explicit_submit_ids={"g1"}` asserted `submitted`; policy refuses the bare bool (`tests/test_agency_adapters_proactive.py:544`). | **Fixed** — refusal pinned + minted-override submit; `FakeGigs.submit` gains `override=` forwarding (see above). |
| `test_agency_adapters_proactive.py::test_gigs_submission_evidence_honesty_regression` | Same superseded claim through the real `GigsAdapter`: bare `explicit=True` asserted `submitted` (`:581`); second leg also passed for the wrong reason (refusal, not empty evidence). | **Fixed** — both legs mint a structured override; evidence now decides. |
| `test_fix17_weaknesses.py::test_6_leads_send_dm_executor` | Same superseded claim through `LeadsAdapter.send_dm`: bare `explicit=True` asserted `sent` (`:404`). | **Fixed** — minted args-digest-bound override; new separate bare-refusal test added. |
| `test_agency_adapters_proactive.py::test_shift_job_idempotent_and_stale_replaced` | DIFFERENT cause: `ensure_agency_shift_job` → `ensure_job` returns a fresh `{'already_scheduled': True, ...}` dict on the second call instead of the stored job object, so `job1 is job2` fails (`:988`). Idempotency-by-identity contract vs by-name. | Leftover — not H-24, not fixed here. |
| `test_fix17_weaknesses.py::test_3_settings_carry_location_defaults` | DIFFERENT cause: `Settings().location.home_place` is `""` (`nomorals/core/config.py:1572` default), test expects `"Lagos, Nigeria"` (`:294`). The default the test pins is no longer carried by the config. | Leftover — not H-24, not fixed here. |
| `test_fix17_weaknesses.py::test_9_boomplay_search_live` | DIFFERENT cause: live browser-backed Boomplay search for "Burna Boy" returns `[]` with no exception (so no skip) — `assert []` at `:908`. Live-site / cell-environment cause. | Leftover — not H-24, not fixed here. |
| `test_fix17_weaknesses.py::test_13_tool_loop_kills_isolated_tool` | DIFFERENT cause: CR-7 registry validation — `reg.register("slow_tool", ...)` with no capability raises `ValidationError: tool 'slow_tool': empty capability` (`nomorals/tools/registry.py:3191`). The test predates strict `capability_mode`. | Leftover — not H-24, not fixed here. |
| `test_fix17_weaknesses.py::test_14_replay_restores_actual_types` | DIFFERENT cause: same CR-7 empty-capability `ValidationError` for tool `"effect"` at registration (`:1097`). | Leftover — not H-24, not fixed here. |
| `test_fix17_weaknesses.py::test_14_replay_restores_types_across_restart` | DIFFERENT cause: same CR-7 empty-capability `ValidationError` for tool `"effect"` (`:1120`/`registry.py:3191`). | Leftover — not H-24, not fixed here. |
| `test_fix17_weaknesses.py::test_16_layering_green` | DIFFERENT cause: `tests/test_layering.py` fails (subprocess, `:1205`) — layering violations including `nomorals.games.games.ambitious -> nomorals.limits`, an import of a nonexistent module, plus `test_dynamic_imports_are_frozen` / `test_missing_imports_are_frozen` / `test_no_upward_imports`. | Leftover — not H-24, not fixed here. |

No production defect was found: no failure proved a genuine
production bug, so no production file was changed — this slice is
tests-only by evidence, not by assumption.

### Ruff

`ruff check tests/test_fix17_weaknesses.py
tests/test_agency_adapters_proactive.py`
(`~/.venv-s10/bin/ruff`): **20 errors before and 20 after,
identical set by code+message** (diff of the sorted finding
codes — 9× I001 import sorting, 9× E741 `l` names, 2× F401 unused
imports; the raw diff is only line-number shifts from the added
lines). Logs: `~/workspace/cap-sweep-scratch/s99/ruff_before.txt`,
`ruff_after.txt`, `ruff_before_codes.txt`, `ruff_after_codes.txt`.

## Boot result

`python -m nomorals doctor` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s99/nm_home`, fresh temp home):
**exit code 0**. Full output:
`~/workspace/cap-sweep-scratch/s99/doctor.txt`. What it actually printed
(no "Devon: ready" — `doctor` is a health report, not a boot, and does
not print that):

* `NoMorals Core 0.1.0  profile=workstation`
* database: fresh `nm_home/data/nomorals.db`, schema v0 (latest v96, 96
  pending, read-only), 0 tables, integrity ok
* executor: 3 process workers, pools on; disk 94.1 GB free, ok
* python 3.12.3, Linux
* Warnings (pre-existing environment notes, not caused by this slice):
  no LLM provider configured — running on the scripted mock provider;
  native accelerators (vecsim/mlptrain/bpe/memextract) not built —
  pure-Python fallback; optional packages missing (yt_dlp, torch,
  transformers, huggingface_hub, peft); several provision-on-demand
  rungs not provisioned on this machine (Temurin JDK, Ghidra,
  unblob, frida, gdb; binwalk/tshark probe-only with no publisher
  pin).

The doctor run took ~4 minutes wall time on this VM (slow box); it
completed cleanly with exit 0.

## Leftovers

* The 7 remaining neighbour failures listed in the survey table
  above (shift-job identity, settings location default, live
  Boomplay search, 3× CR-7 empty-capability registrations,
  layering-green) — each diagnosed with file/line and observed
  error; none is H-24, none was touched here. The three CR-7 ones
  share one root (tests registering tools without a capability
  under strict `capability_mode`) and likely belong to one
  follow-up; the layering one is its own track.
* The verbatim approval turn is still not threaded through the
  approval flow (slice-98 leftover, unchanged): the systems layer
  mints from the approval *record* (`"approved: <draft>"`) unless
  `payload["approval_message"]` carries the owner's exact words.
* Live-box proof (Telegram/WhatsApp taps, user's Windows box) is not
  claimed — this VM only.
