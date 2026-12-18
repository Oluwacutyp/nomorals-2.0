# CAPS SWEEP — Slice 98: structured override through the systems layer

## What changed

Slice 96 threaded structured `override=` through `may_dm`/`may_submit`
(`nomorals/agency/adapters.py`); slice 97 threaded it through the executor
entry points `LeadsAdapter.send_dm` / `GigsAdapter.submit`. The systems layer
was NOT threaded: `nomorals/agency/systems.py:1119` still called
`adapter.send_dm(lead, draft=draft, authority=self.authority,
explicit=bool(approved))` and its comment still claimed "the send goes
through the explicit-override path" — stale under the H-24 contract, under
which a bare `explicit=True` is refused by the policy and the send could only
have gone through on an allow rule (or not at all).

This slice threads the minted structured override through the leads contact
step (`ActiveSystems._work_leads_trigger`), the only `send_dm` / `submit`
call site in `systems.py` (surveyed the whole file: one `send_dm` site, no
`submit` site — `_work_gigs_trigger` only scores + drafts, it never submits).

### `nomorals/agency/systems.py`

* New module helper `_dm_args_digest(lead, draft)` — sha256 over the
  canonical JSON of `capability` + the exact lead (`lead_id`, `platform`,
  `contact`) + `draft` the owner approved, so a minted override is bound to
  the exact send arguments. The agency layer must not import
  `core.oversight` (layering: agency is L0), so the digest is computed here
  with `hashlib`/`json`; the policy only ever compares digests for equality,
  so the construction is local — what matters is that it is a pure function
  of the approved arguments.
* New method `ActiveSystems._mint_dm_override(lead, draft, *,
  approval_message=None)` — mints via the Policy that lives behind
  `self.authority.gradient.policy` (wiring injects
  `AgencyAuthority(gradient=PermissionGradient(policy))`); the agency layer
  never imports `core`, everything is duck-typed, and any missing link (no
  authority, no gradient, no policy, no mint) means NO override — the send
  falls back to the confirmable gate, never to a bare-bool bypass. Mint
  failures return `None` (fail closed, never raise out of the contact step).
  The override is `capability="social.dm"`, args-digest-bound, single-use
  and expiry-validated by the policy itself.
* The contact step now mints an override when `payload["approved_draft"]`
  is present and passes it as `override=` into `adapter.send_dm`, keeping
  `explicit=bool(approved)` as-is for backwards compatibility. When there
  is no approved draft, behaviour is exactly as before (autonomous default
  draft → confirmable gate, no override minted).
* The stale comment (~1116–1118) is rewritten to state the H-24 contract:
  bare `explicit=True` NEVER bypasses the confirmation gate; the send goes
  through because a structured override minted from the owner's approval is
  passed, with deny/grant/biometric still applying.
* Old-style duck-typed adapters without `override=` support keep working:
  the call is retried without `override=` on `TypeError` (same pattern as
  slice 97). Without the structured override the bare bool is refused by
  the policy, so the draft stays held — fail closed, never silently sent.

### `tests/test_fix17_weaknesses.py`

* The `LeadsWithSend` fake in `test_6_leads_contact_trigger_sends_when_
  authorized` now accepts/forwards `override=` (it mirrored the old
  bool-only signature and would have raised `TypeError` on the new call).
  That pre-existing failing test now PASSES — it was asserting the
  owner-approved draft sends, which is exactly what the minted override
  delivers.
* Six new slice-98 tests (section 6b, after the test-6 block), all in the
  existing file, no new test file:
  * (a) `test_98_approved_draft_sends_through_minted_override` — owner-
    approved draft sends with a grant alone (NO allow rule), the override
    recorded on the call is `capability="social.dm"` and its `args_digest`
    equals an independently computed digest of the exact lead + draft.
  * (b) `test_98_default_draft_still_needs_confirmation` — default draft:
    no override minted, `explicit=False`, confirmable gate denies, nothing
    sent, initiative blocked with "DM send blocked".
  * (c) `test_98_bare_explicit_refused_when_no_override_can_be_minted` —
    approved draft + an authority whose gradient exposes no `.policy` (so
    nothing can be minted): `explicit=True`, `override=None`, refused with
    "structured" in the blocker, nothing sent.
  * (d) `test_98_minted_override_is_single_use_and_draft_bound` — two
    approved sends mint FRESH overrides (distinct `override_id`s, distinct
    `args_digest`s, each matching its own lead + draft); replaying the
    first override through the entry point is refused ("already used").
  * `test_98_verbatim_approval_words_mint_the_override` — when the payload
    carries `payload["approval_message"]`, the mint uses those verbatim
    words (`operator_message == "Yes, do it"`, `matched_phrase == "do it"`).
  * `test_98_old_style_adapter_without_override_fails_closed` — a
    pre-slice-97 adapter surface (no `override=` anywhere): the systems
    layer retries without it, the bare bool is refused, the draft stays
    held, no exception escapes the contact step.

## H-24 reasoning

* H-24 (commit `73e1daf`, slices 94–96): bare `explicit_override=True` /
  `explicit=True` NEVER bypasses the confirmation gate — the policy refuses
  the claim outright (a failed claim is a denial, even with an allow rule;
  see `Policy.check` in `nomorals/core/policy.py`). The only bypass is a
  structured `ExplicitOverride` minted from the operator's words via
  `Policy.mint_explicit_override(...)` with matching context, single-use,
  expiry-validated, args-digest-bound for confirmable `social.dm`.
* No gate was weakened: the mint path reuses `mint_explicit_override` (no
  new minting API, no new override type); single-use and expiry are enforced
  by the policy's own `_used_overrides` set; the args-digest binding is
  computed from the exact send arguments at mint time; deny/grant/biometric
  still apply (the override bypasses only the confirmation-token gate).
* One honest limitation, recorded in the code and here: the systems layer
  does NOT have the operator's verbatim approval turn — the approval flow
  records only the approved draft (`payload["approved_draft"]`), not the
  words that approved it. When no verbatim words are available the mint
  records the approval itself as the operator message
  (`"approved: <draft>"` — `approved` is an explicit phrase). When the
  approval flow does record verbatim words
  (`payload["approval_message"]`), those are used instead. Threading the
  verbatim approval turn through the approval flow so the mint always uses
  exact words is a leftover (below).

## Tests

All runs from inside the worktree with
`PYTHONPATH=<worktree>` and `TMPDIR=~/workspace/cap-sweep-scratch/s98/tmp`
(the shared venv `~/.venv-s10` carries an editable install of `nomorals`
pointing at a DIFFERENT checkout; `nomorals.__file__` was verified to be
the worktree copy before trusting any result).

### Fail-on-base (pristine base `f8cd02c6`, via `git archive` extraction)

The new test file was copied into a base checkout at
`~/workspace/cap-sweep-scratch/s98/base-checkout` and the new tests run
there (log: `~/workspace/cap-sweep-scratch/s98/base_new_tests.txt`):

* FAIL on base (new behaviour, as required):
  `test_98_approved_draft_sends_through_minted_override`,
  `test_98_minted_override_is_single_use_and_draft_bound`,
  `test_98_verbatim_approval_words_mint_the_override`, and the
  pre-existing `test_6_leads_contact_trigger_sends_when_authorized`.
* PASS on base (guard pins — the gate already held there, so they pin
  rather than prove new behaviour):
  `test_98_default_draft_still_needs_confirmation`,
  `test_98_bare_explicit_refused_when_no_override_can_be_minted`,
  `test_98_old_style_adapter_without_override_fails_closed` (on base the
  systems layer never passes `override=`, so the old-style adapter takes
  the same refused-bool path).

### Before / after (same command)

`pytest tests/test_agency_adapters_proactive.py
tests/test_agency_authority.py tests/test_fix17_weaknesses.py -q`:

| | passed | failed |
|---|---|---|
| Before (base `f8cd02c6`) | 97 | 11 |
| After | 104 | 10 |

Failure names, before vs after — `diff` of the sorted failure lists shows
exactly ONE change: `test_6_leads_contact_trigger_sends_when_authorized`
is GONE (fixed by this slice: the owner-approved draft now sends through
the minted override). Zero NEW failures. The 10 remaining failures are the
same pre-existing set by name
(logs: `~/workspace/cap-sweep-scratch/s98/before_main.txt`,
`after_main.txt`, `before_main_failed.txt`, `after_main_failed.txt`):

* `test_agency_adapters_proactive.py`:
  `test_gigs_submit_requires_explicit_plus_authority`,
  `test_gigs_submission_evidence_honesty_regression`,
  `test_shift_job_idempotent_and_stale_replaced`
* `test_fix17_weaknesses.py`:
  `test_3_settings_carry_location_defaults`,
  `test_6_leads_send_dm_executor` (adapter-level bare-`True` claim — see
  leftovers),
  `test_9_boomplay_search_live`,
  `test_13_tool_loop_kills_isolated_tool`,
  `test_14_replay_restores_actual_types`,
  `test_14_replay_restores_types_across_restart`,
  `test_16_layering_green`

Authority set (`test_agency_authority.py`,
`test_argument_bound_policy.py`, `test_audit_fix_policy.py`,
`test_policy_grant_h3.py`): **102 passed / 0 failed** before and after
(logs: `before_authority.txt`, `after_authority.txt`).

### Ruff

`ruff check nomorals/agency/systems.py tests/test_fix17_weaknesses.py`
(`~/.venv-s10/bin/ruff`, 0.17.7): **17 errors before and 17 after,
identical set** (diff of code+file findings — the findings are
pre-existing: I001 import sorting, E741 `l` names, F401 unused imports,
UP035, SIM102, F841; none from the touched lines). Logs:
`~/workspace/cap-sweep-scratch/s98/ruff_before.txt`,
`ruff_after.txt`.

## Boot result

`python -m nomorals doctor` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s98/nm_home`, fresh temp home):
**exit code 0**. Full output:
`~/workspace/cap-sweep-scratch/s98/doctor.txt`. What it actually printed
(no "Devon: ready" — `doctor` is a health report, not a boot, and does
not print that):

* `NoMorals Core 0.1.0  profile=workstation`
* database: fresh `nm_home/data/nomorals.db`, schema v0 (latest v96, 96
  pending, read-only), 0 tables, integrity ok
* executor: 3 process workers, pools on; disk 94.4 GB free, ok
* python 3.12.3, Linux
* Warnings (pre-existing environment notes, not caused by this slice):
  no LLM provider configured — running on the scripted mock provider;
  native accelerators (vecsim/mlptrain/bpe/memextract) not built —
  pure-Python fallback; optional packages missing (yt_dlp, torch,
  transformers, huggingface_hub, peft).

The doctor run took ~4 minutes wall time on this VM (slow box); it
completed cleanly with exit 0.

## Leftovers

* `test_6_leads_send_dm_executor` (`tests/test_fix17_weaknesses.py:381`)
  still fails: it calls the `LeadsAdapter.send_dm` entry point DIRECTLY
  with bare `explicit=True` and asserts the DM sends. Under H-24 that is
  refused at the entry point (slice 97 pinned this). Fixing it means
  re-writing that test to mint an override (or to assert refusal) — it is
  an adapter-level test, not a systems-layer test, so it belongs to
  whichever slice owns those entry-point tests.
* The `FakeGigs` test double in
  `tests/test_agency_adapters_proactive.py:205` still mirrors the old
  bool-only `submit` logic (`submit(self, gig_id, explicit=False,
  authority=None)`, calls `may_submit` without `override=`). It did NOT
  block this slice's tests (no `submit` call site exists in `systems.py`
  and no systems-layer test uses it), so it was left untouched, per the
  task. It blocks the pre-existing
  `test_gigs_submit_requires_explicit_plus_authority` failure.
* The verbatim approval turn is not threaded through the approval flow:
  the systems layer mints from the approval *record* (`"approved:
  <draft>"`) unless `payload["approval_message"]` carries the owner's
  exact words. The approval flow that sets `payload["approved_draft"]`
  should record the approving turn's words alongside the draft so the
  mint always uses exact operator words.
* Live-box proof (Telegram/WhatsApp taps, user's Windows box) is not
  claimed — this VM only.
