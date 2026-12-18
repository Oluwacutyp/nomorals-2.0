# Slice 70: fix `test_ten_packages_expose` email/calendar backend tests — the tests were stale after M-20

## What the tests pin

`tests/test_ten_packages_expose.py::TestIntegrationsExpose`:

- `test_email_backends_honest` — the email backends the expose layer
  advertises, honestly marked available/unavailable (never faked).
- `test_calendar_backends_honest` — the same for calendar backends.

Both tests called `describe_email_backends()` /
`describe_calendar_backends()` with no arguments and indexed the
`browser` (email) and `caldav` (calendar) rows by name.

## Baseline (pristine base 4fb7b3c, before any edit)

`tests/test_ten_packages_expose.py`: **2 failed, 19 passed, 1 skipped**
(the skip is `test_table_count_matches_live_db_when_present` — no live
`data/nomorals.db` in the checkout).

- `test_email_backends_honest` — `KeyError: 'browser'` at
  `tests/test_ten_packages_expose.py:52`
  (`assert by_name["browser"]["available"] is False`).
- `test_calendar_backends_honest` — `KeyError: 'caldav'` at
  `tests/test_ten_packages_expose.py:60`
  (`assert by_name["caldav"]["available"] is False`).

## Root cause — per backend

The two backends split the same way: **both were dead / never
implemented, and the tests were the wrong side.** Production was right.

### `browser` (email)

- `EmailIntegration._detect_backend`
  (`nomorals/integrations/email_integration.py:353`) returns only
  `"gmail_api"` or `"imap"`; its docstring says so explicitly ("the
  only two backends any code path returns … no code path ever returned
  it").
- Repo-wide grep finds no browser/webmail code path: no `_browser` /
  `browser_` symbol in `email_integration.py`, no webmail
  implementation anywhere. The browser-takeover / DomDriver machinery
  exists elsewhere, but nothing wires it into `EmailIntegration` as a
  backend. Nothing replaced the browser backend — it never existed.

### `caldav` (calendar) and `browser` (calendar)

- `CalendarIntegration._detect_backend`
  (`nomorals/integrations/calendar_integration.py:514`) returns only
  `"google_api"` or `"none"`; every public method raises unless the
  backend is `"google_api"`.
- Repo-wide grep finds no `caldav` import or implementation anywhere
  in the repo. CalDAV and the browser fallback were advertised in the
  module docstring only and never implemented. Nothing replaced them.

### Why the tests broke: M-20

Before M-20, `describe_*_backends()` listed `browser` / `caldav` /
`browser` by default with `available: False` — exactly what the old
tests pinned. The audit fix of 2026-12-09 (commit `73e1daf`, "Fix
audit 2026-12-09") deliberately changed the default: unimplemented
backends are **not advertised by default**; they are visible only via
the explicit opt-in `include_unimplemented=True` (or env
`NM_EXPOSE_ADVERTISE_UNIMPLEMENTED=1`), marked `available: False`.
That same commit added `tests/test_audit_fix_docs.py::TestExposeBackends`,
which pins the new contract — and it passes on the base. The old
`test_ten_packages_expose.py` was never updated in that commit (last
touched by `e6a9545`), so the two test files contradicted each other
and the newer, deliberate contract won.

All production callers (`nomorals/agents/partner/runtime_system.py`,
`nomorals/cmdline/commands/meta.py`, `nomorals/tools/integrations.py`)
call the describe functions with default args and already get the
M-20 default; none depends on the removed rows.

## Fix (tests were wrong, not production)

`tests/test_ten_packages_expose.py` — the two tests now assert the
M-20 contract, with comments citing the evidence (M-20 commit
`73e1daf`, the `_detect_backend` return sets, and the fact that
nothing replaced the backends):

- Default call: exact advertised set — `["gmail_api", "imap"]` for
  email (both `available: True`), `["google_api"]` for calendar.
- Opt-in call (`include_unimplemented=True`): `browser` (email) and
  `caldav` + `browser` (calendar) are still present with
  `available: False` and the honest note — the original "never fake a
  result" intent is preserved, against the correct call. No assertion
  was deleted; the honesty checks moved to the opt-in where the rows
  live.

This is not a weakening: the tests now assert *both* the default
exclusion *and* the opt-in honesty, which the old tests never did.

Supporting clean-up, so the stale advertisement cannot mislead the
next reader/test into re-pinning the dead backends (the calendar
module docstring had already been fixed this way by M-20; the email
one had been missed):

- `nomorals/integrations/email_integration.py` — module docstring now
  says two supported methods and lists browser automation under "Not
  supported … advertised only, never implemented (M-20)".
- `nomorals/integrations/__init__.py` — package docstring no longer
  lists webmail / CalDAV as provided; both are noted as advertised
  only, never implemented (M-20).
- `nomorals/integrations/expose.py` — the stale `evidence` line
  numbers corrected to the current `_detect_backend` definitions:
  `email_integration.py:326` → `:353`, `calendar_integration.py:451`
  → `:514` (module docstring + descriptor rows). No behaviour change.

No cap/limit was touched, so the unlimited-default convention needed
no application.

## After results

`tests/test_ten_packages_expose.py`: **21 passed, 1 skipped** (same
skip as baseline), run 3× — identical each time, no flakiness.

Neighbours (after fix vs pristine-base baseline):

| file | after | base |
| --- | --- | --- |
| `tests/test_audit_fix_docs.py` + `tests/test_integrations_sweep.py` | 93 passed | 93 passed (part of the 109-passed base run below) |
| `tests/test_audit_robust_latent_crashes.py` | 16 passed | 16 passed |
| `tests/test_mongo_p5.py` | 1 failed, 9 passed, 468 skipped | 1 failed (same test), 9 passed, 468 skipped |

The single `test_mongo_p5.py` failure is pre-existing and unrelated:
`TestSidecarRegistry::test_no_unclassified_sidecar_modules` — modules
`commerce/standalone.py` and `core/failure_registry.py` open durable
state without a sidecar classification. Verified failing identically
on the pristine base (4fb7b3c) via a temporary worktree. Not touched;
it belongs to a different queue.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s70/nmhome`): **exit code 0**.
`doctor` does not print "Devon: ready" and none is claimed. What it
actually prints: `NoMorals Core 0.1.0 profile=workstation`, database at
schema v0 (latest v96, 96 pending, read-only — expected for a fresh
home), a warning that no LLM provider is configured (scripted mock
provider in this cell), and the optional-packages / engines report
(14 ✓ / 8 ✗ across the log — the ✗ are optional engines not
provisioned on this machine, e.g. Ghidra, JDK, unblob, tshark).
Full log: `~/workspace/cap-sweep-scratch/s70/doctor.log`. The run took
~247 s.

## Ruff

`ruff check` on the four touched files: **100 errors, identical count
on the pristine base (100)** — zero new findings. The findings are
pre-existing (W293 blank-line whitespace throughout
`email_integration.py`, unsorted imports in `__init__.py`, `UP035` in
`expose.py`, `I001` in the documents section of the test file). Not
fixed here; that is a separate clean-up.

## Leftovers

- `test_mongo_p5.py::TestSidecarRegistry::test_no_unclassified_sidecar_modules`
  fails on the base (see above) — out of scope for this slice.
- `nomorals/meta/expose_dormant.py` still describes the integrations
  as "three backends: Gmail API (OAuth), IMAP, browser automation"
  and "CalDAV, browser automation fallback". That is a dormant-expose
  listing, a different surface from `describe_*_backends()`, and it is
  referenced by `test_final_audit_pass.py` /
  `test_meta_standalone_round.py`; left untouched pending a decision
  on whether that listing should track M-20 too.
- Implementing a real browser-webmail email backend or a real CalDAV
  calendar backend is not done — both were never implemented, and
  building either is a new feature, not a fix for this slice. If one
  is ever built, the M-20 opt-in rows are the place to flip them to
  `available: True`, and these tests will need the default set updated
  at the same time.
- No live-box proof (Telegram/WhatsApp taps, user's Windows box) —
  this VM only.
