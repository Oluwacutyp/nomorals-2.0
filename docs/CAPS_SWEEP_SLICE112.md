# Caps sweep — slice 112: resolve the L3 → L4 group (4 violations)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–111
adjudicated the 3 class-(c) items and the L2 → L3 group (7), leaving
**68**, all class (b). This slice takes the next-smallest debt group —
**L3 → L4, 4 violations** — and resolves **all 4**. The violation count
drops 68 → **64**. One fix is a production-code dependency inversion
(item 1); the other three are pin adjudications in
`tests/test_layering.py` on the slice-110/111 evidence standard, plus
a one-line docstring correction in the module whose stale layering
claim the pins rely on. No other debt group was touched;
`test_dynamic_imports_are_frozen` (6 dynamic imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s112`, base `6c0c3ff9`,
venv `~/.venv-s10` (verified `nomorals.__file__` is the worktree copy
on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s112/tmp`.

## Method

1. Re-ran `tests/test_layering.py` at base and regenerated the
   violations list from the failure output
   (`~/workspace/cap-sweep-scratch/s112/upward_violations_before.txt`):
   **68 unique lines** (the raw grep gave 74 — the 6 dynamic-import
   lines from the `test_dynamic_imports_are_frozen` failure are in
   the same output and were filtered out; the slice-111 dedup trap
   was handled with `sort -u`). The L3 → L4 group is exactly the 4
   slice 109 listed — confirmed, not trusted blindly.
2. For each of the 4, read the importing module, the import line, what
   the imported name is used for, and the target module's layer and
   full import list; then ran tree-wide static-importer scans for
   every candidate pin (scripts using the test's own
   `imported_nomorals` / `module_layer` / `layer_of_dotted`, saved as
   `~/workspace/cap-sweep-scratch/s112/pin_check.py`,
   `pin_check2.py`, `pin_check3.py`). A pin was accepted only if it
   satisfies the test's own rule —
   `max_imported <= L <= min_importer_layer` — for ALL of the
   module's imports and importers, and the full scan with the pins
   applied was run before editing to prove zero new violations
   (`simulate.py`: 68 → 65, exactly the 3 pin-resolved lines
   removed, 0 added).
3. Alternatives (move helper down / inject / re-point / pin the
   importer) were tested per item and rejected with evidence (see
   the per-item tables).

## The L3 → L4 group — per-item diagnosis and fix

### Item 1 — `cognition/surfaces.py:523` → `social.chat.output_style` (`frame_panel`)

| Fact | Evidence |
|---|---|
| Import line | `render_cognition_reply()`: `from ..social.chat.output_style import frame_panel` (`:523`, lazy) |
| Use | Designed system-message rendering: the assembled cognition reply (title + body + per-command copyable lines + Home) is framed by `frame_panel(title, text, kind="system", platform=platform)`; on any exception the plain ASCII panel is returned ("art never breaks the reply"). |
| Target's layer | `social.chat.output_style` L4 (package). Cannot be pinned down: `max_imported` 4 — it imports `.design` (L4, top-level), `.control` (L4, lazy `:352`) and `accounts.provisioning` (L2, lazy `:379`); `design` itself imports `.text_styles` (L4), so the chain bottoms out at L4. |
| Importer's layer | `cognition.surfaces` L3. Cannot be pinned to L4: `max_imported` 5 (`agents.upgrade_queue`, `autonomy.weakness`, `missions.golden`, `agents.improvement` — the other L3 → L5 debt). Cannot be pinned to L5 either: `cognition.failure_loop` (L3) statically imports it, so L5 would create a NEW L3 → L5 violation. |
| Move down? | Rejected: `frame_panel` (output_style.py:987) is built on the whole style stack (`design` / `text_styles` / `control` command marking) — moving it down drags the chat design system into L3, a package move out of scope. |
| Re-point? | `frame_panel` is defined only in `output_style.py` — no lower-layer home exists. |
| Ruling | **Invert via injection (option (ii)).** `render_cognition_reply` takes the framer as an optional keyword parameter `frame: Callable[..., str] \| None = None`; with one it calls `frame(title, text, kind="system", platform=platform)` inside the existing try/except (a raising framer still falls back to the plain panel); without one it returns the plain ASCII panel directly. The only production caller, `agents/partner/runtime_cognition.py:72` (L5), already imports `frame_panel` (line 33, inside its own `_render`) and now passes it: `render_cognition_reply(result, frame=frame_panel)`. The L3 module no longer imports the L4 module; the L5 module that owns the style layer supplies the callable. No other caller exists (tree-wide grep: only `runtime_cognition.py` and the `cognition/__init__.py` re-export; no test calls it directly). Adding an optional kwarg is backward-compatible for the re-exported public API. |

### Item 2 — `planning/service.py:242` → `commerce.logistics` (`Address`, `eta`, `rate_quote`)

| Fact | Evidence |
|---|---|
| Import line | `PlanningService.logistics()`: `from ..commerce.logistics import Address, eta, rate_quote` (`:242`, lazy, inside a try/except whose fallback is the labelled "planning fallback") |
| Use | The live-quote adapter: `quote_fn`/`eta_fn` closures over `rate_quote`/`eta` with `Address` values, passed to `plan_logistics_step`; `quote_source` reports `"commerce rate_quote/eta"` when the import succeeds. The module docstring states the design ("planning never imports commerce at module level" — the lazy import is the seam). |
| Target's layer | `commerce.logistics` L4 (package) — but the module is a **stdlib-only leaf**: imports `math`, `re`, `dataclasses`, `typing` only; zero `nomorals` imports (verified by grep and by the test's own `imported_nomorals`). Its docstring states the content: offline tariff-table quotes/ETAs ("planning numbers, NOT a live courier quote"). `Address` (`:98`), `rate_quote` (`:166`), `eta` (`:205`) are defined there and nowhere else. |
| Importers | Exactly two static importers: `planning.service` (L3) and `commerce.commands` (L4). `min_importer` 3. |
| Ruling | **Pin the target: `nomorals.commerce.logistics` → L3** (option (v), the slice-110 `autonomy.knobs` / slice-111 `planning.counterfactual` precedent: a stdlib-only leaf living in a higher package). Pin rule: `max_imported` (0) <= 3 <= `min_importer` (3, `planning.service`) — L3 is the pin-rule layer on the slice-110/111 convention (pin at `min_importer`, as with `scheduler.recurrence` L2 and `planning.counterfactual` L2). Resolves the violation (L3 → L3, same layer). Lowering a target can never create an upward violation for its importers; the simulation confirms zero new violations. |

### Items 3–4 — `security/replay.py:191` + `security/session_forge.py:129` → `browser.provision`

| Fact | Evidence |
|---|---|
| Import lines | `replay.py:191`, inside `_Signer.__enter__`: `from ..browser.provision import browser_launch_guard` (supervised launch: refuse a loop thread, fail closed inside the dead-engine cooldown). `session_forge.py:129`, inside `_browser_escalation`: `from ..browser.provision import ensure_playwright, run_browser_work` (browser flow on the supervised launch worker). |
| Use | Both load-bearing and safety-relevant: the launch guard is the dead-engine fail-closed mechanism; the escalation path reports honestly when Playwright is missing. |
| Target's layer | `browser.provision` L4 (package). Its own imports are core only — `core.logging_setup` (L1, top-level) and `core.profiles` (L1, lazy `:136`) — **plus one lazy L4 leg**: `from .failures import record_failure` (`:152`, inside `_record`, guarded). So it cannot be pinned below L4 directly; the leg must be adjudicated first. |
| Importers (pin the importer?) | Rejected for both: `replay`'s only static importer is `security.report_amp` (L3); `session_forge`'s only static importer is `security.bans` (L3). Pinning either module to L4 would create a NEW L3 → L4 violation. Both modules' other imports are core L1 + security siblings L3 (`max_imported` 4 via provision only). |
| Move down? | Rejected: `browser_launch_guard` / `ensure_playwright` / `run_browser_work` are Playwright provisioning intertwined with provision's install machinery (`_run`, `_profile_allows_install`, playwright detection); moving them to `core` would drag browser provisioning into L1, and moving them to `security/` would mis-house them. |
| Inject? | Considered and rejected as the fix: `_Signer` is constructed in `tools/security.py:203` (L4, already imports the guard) and `_browser_escalation` is called internally at `session_forge.py:194` — threading a launch-guard/work-runner through those seams would weaken the safety default for direct `_Signer` users (the guard is the fail-closed mechanism) and churn internal APIs. The pin chain below states true facts with zero behaviour risk; injection would buy the same invariant at higher churn. |
| The chain (all three pins needed) | `browser.limits` — **stdlib-only** (`os` + `typing`), a knob registry (every cap configurable, unlimited by default); all static importers are L4 browser modules + `tools/browser`. Pin **L1**: the `autonomy.knobs` shape (stdlib-only leaf in a higher package); 0 <= 1 <= 4 holds. `browser.failures` — imports `core.failure_store` + `core.limits` (L1) and the L1 limits leaf above (lazy `:104`); its own docstring states the design ("safe to import from any browser layer — no organ is imported here") and that claim predates the `browser.limits` import — the limits pin is what makes it true again. Pin **L1**: the `agency.failures` shape (core-only failure ledger pinned L1, importers at L3/L4); 1 <= 1 <= 4 holds (all its importers are L4 browser modules). `browser.provision` — imports core L1 + the L1 failure ledger above; its lowest importers are the L3 security modules that use it as infrastructure, and its docstring describes it as the browser engine's self-provisioning primitive (the yt-dlp pattern: install, launch guard, supervised worker), not a service composing higher layers. Pin **L3**: `max_imported` (1) <= 3 <= `min_importer` (3, `security.replay` / `security.session_forge`) — the slice-111 min-importer convention. Resolves both lines. |
| Gaming check | Slice 111 rejected cascade-pinning `planning.failures`/`config` because that target (`commitment_sync`) was genuinely L3 by role (a projection *into* `WorldGraph`). Here each link is genuinely a leaf/primitive by content — limits imports nothing from `nomorals`, failures imports only core + the L1 leaf, provision imports only core + the L1 ledger — and the pins state those verifiable facts, not an excuse for a higher-layer role. The full-scan simulation with all four pins applied removes exactly the 3 pin-resolved lines and adds zero new violations. |

### What was NOT done (tested, rejected)

- **Pin `social.chat.output_style` below L4.** Fails on its own imports (`.design` / `.control` L4; `design` → `.text_styles` L4) — `max_imported` 4.
- **Pin `cognition.surfaces` to L4 or L5.** L4 fails on its own imports (`max_imported` 5); L5 would create a new violation (`cognition.failure_loop` L3 imports it).
- **Move `frame_panel` down to L3/`core`.** Drags the chat design system (`design`/`text_styles`/`control`) with it — a package move, out of scope.
- **Pin `security.replay` / `security.session_forge` to L4.** Each has exactly one static importer, at L3 (`report_amp` / `bans`) — a new L3 → L4 violation each.
- **Pin `browser.provision` below L4 without the chain.** Fails on its own import (`browser.failures` L4, lazy `:152`).
- **Inject the guard/work-runner into `_Signer` / `_browser_escalation`.** Weakens the fail-closed default for direct users and churns internal APIs; the pin chain is the honest, zero-behaviour-risk fix.
- **Re-pin any other module.** No other pin was changed; the remaining 64 violations and the 6 frozen dynamic imports are untouched.

## What changed

| File | Change |
|---|---|
| `nomorals/cognition/surfaces.py` | `render_cognition_reply` takes an injected `frame` callable (optional kwarg, `collections.abc.Callable`); the `..social.chat.output_style` import is gone. Docstring records the inversion. |
| `nomorals/agents/partner/runtime_cognition.py` | `_control_cognition` lazily imports `frame_panel` and passes it: `render_cognition_reply(result, frame=frame_panel)`. |
| `nomorals/browser/failures.py` | Docstring only: the stale "imports only `nomorals.core.failure_store`" / "Stdlib only" claims corrected to the true import set (core + the L1 `browser.limits` leaf, slice 112). No code changed. |
| `tests/test_layering.py` | 4 new pins + comments: `commerce.logistics` → 3, `browser.limits` → 1, `browser.failures` → 1, `browser.provision` → 3. |
| `tests/test_cognition_surfaces_round.py` | New test `test_cognition_reply_framer_is_injected`: no-frame plain panel, stub framer used verbatim with the right args, raising framer falls back to plain, and the L5 runtime routes through the real `frame_panel` (spy). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 113 → 117 (both mentions). |

No shim, no duplication, no helper copied. `MODULE_PINS` goes 113 →
117 entries; `KNOWN_VIOLATIONS` stays 21 pairs;
`KNOWN_DYNAMIC_IMPORTS` untouched.

## Before / after

### `tests/test_layering.py` (8 tests)

| test | before (base `6c0c3ff9`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 68 violations | FAIL — **64 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| other 6 tests | PASS | PASS |

Before: 6 passed / 2 failed. After: 6 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 4
deleted L3 → L4 lines plus 5 `cognition/surfaces.py` L3 → L5 lines
at +1 line numbers (the `collections.abc` import line added above
them shifts them; same violations, not new ones). **Zero L3 → L4
lines remain.** `test_no_upward_imports` still fails — the remaining
64 are class-(b) debt, reported explicitly, not claimed passing.

### Neighbours + own tests

Neighbour set (9 files: `test_layering.py`,
`test_agency_adapters_proactive.py`, `test_agency_authority.py`,
`test_fix17_weaknesses.py`, `test_batchb_registry_identity.py`,
`test_world_prosperity.py`, `test_slots_quickstart.py`,
`test_wager_integrity.py`, `test_finance_standalone.py` — 221 tests):

| | before | after |
|---|---|---|
| passed / failed / skipped | 217 / 3 / 1 | 217 / 3 / 1 — **identical failure names** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | same three, unchanged |

Two further files were run as an extra check because they assert
doc numbers this slice moves (`test_audit_fix_docs.py`,
`test_stale_numbers.py` — 22 more tests, 243 total: 238 passed /
4 failed / 1 skipped). `test_audit_fix_docs.py` passes (it asserts
the `MODULE_PINS` count in ARCHITECTURE.md, updated to 117).
`test_stale_numbers.py::test_test_and_line_counts_in_docs` fails —
**proven pre-existing on the pristine base**: a temp worktree at
`6c0c3ff9` (`~/workspace/cap-sweep-scratch/s112/base-wt`) fails it
too (53,182 test functions counted vs README's 53,013 — the README
census was already stale by 169 at base; this slice's one new test
makes the gap 170). Out of scope for this slice; see Leftovers.

Own test files of the touched modules
(`test_cognition_surfaces_round.py`,
`test_planning_focus_standalone.py`, `test_planning_sweep.py`,
`test_six_commerce.py`, `test_commerce_standalone.py`,
`test_browser_launch_guard.py`, `test_security_standalone.py`,
`test_security_sweep.py`, `test_remaining_tier3.py`,
`test_browser_navigator_core.py` — 300 tests before, 301 after):

| | before | after |
|---|---|---|
| passed / failed | 299 / 1 | **300 / 1 — identical failure name** |
| failure | `test_planning_focus_standalone.py::test_commitments_household_honest_when_unmerged` | same test, unchanged |

That failure is pre-existing and unrelated to this slice (asserts
`household_available()` is `False` on main, but the household
service import resolves in this worktree) — same as slice 111. The
new test `test_cognition_reply_framer_is_injected` passes, as does
`test_chat_verbs_render_copyable` (the end-to-end framed-reply
test), both run explicitly with `-v`.

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.commerce.logistics` 3, `nomorals.browser.limits` 1,
`nomorals.browser.failures` 1, `nomorals.browser.provision` 3,
`nomorals.cognition.surfaces` 3, `nomorals.planning.service` 3,
`nomorals.security.replay` 3, `nomorals.security.session_forge` 3.
`MODULE_PINS`: 117.

Behaviour probes (all pass):
- `render_cognition_reply(result)` with no framer → plain ASCII
  panel (`╭─ 🧠 cognition overview…`); with `frame=frame_panel` →
  framed output (differs, side borders present); with a raising
  framer → the plain panel again.
- `PlanningService.logistics("ship books", Lagos → Abuja, 2 kg,
  750 km, gig)` → `quote_source == "commerce rate_quote/eta"`,
  `estimated` set — the commerce import path still runs.
- `ensure_playwright()` → `True` (Playwright is installed in this
  cell); `browser_launch_guard` / `run_browser_work` callable;
  `limit("failures_kept")` → `0.0` (unlimited default).
- `session_forge._browser_escalation(...)` runs the real browser
  flow through the lazily imported `run_browser_work` and returns
  the honest ERROR result (Playwright navigated; the sandbox egress
  proxy refused the tunnel — `ERR_TUNNEL_CONNECTION_FAILED` —
  an environment limit, not a code failure).

### Ruff on touched files

- Before: 16 errors across the four ruffed files —
  `runtime_cognition.py` I001 ×4, `surfaces.py` F401 ×1 + I001 ×2,
  `test_layering.py` SIM108 ×2 + SIM102 ×1,
  `test_cognition_surfaces_round.py` F401 ×1 + I001 ×5 (all
  pre-existing; `browser/failures.py` I001 ×1, also pre-existing,
  verified against the base blob).
- After: **16 errors, identical set** (same codes, shifted line
  numbers only). Two intermediate additions were fixed rather than
  kept: `typing.Callable` (new UP035 — moved to
  `collections.abc.Callable`) and a parenthesised single-name import
  in the new test (new I001 — collapsed to one line, the form ruff
  wants). `ruff format --check` fails on all touched files before
  and after (pre-existing style drift); not reformatted.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s112/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s112/tmp`.

- Exit code: **0**, single attempt, ~238 s (~4 min), captured
  directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 91.2GB free`, python 3.12.3.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–111.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s112/doctor.log`.

## Leftovers

### Remaining violations: 64 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The L3 → L4 group is closed — zero lines remain.
The 64 class-(b) redesigns are spelled out in the slice-109 doc
(`docs/CAPS_SWEEP_SLICE109.md`, "Leftovers") and are for later
slices — none was touched here. Next smallest group: L3 → L5 (8).

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 64 class-(b)
  violations are repaired.
- `test_commitments_household_honest_when_unmerged` fails in this
  worktree (household layer present here, test expects it unmerged)
  — pre-existing, environmental, unrelated to layering; needs the
  owner's call on whether the household merge landed.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale: 53,182 test
  functions at base vs 53,013 quoted, gap 169; this slice's one new
  test makes it 170). Re-deriving the census (test/line/file counts
  in README.md and docs/SUITE_RUNTIME.md) is a docs-census job of
  its own, not part of the L3 → L4 group — left for a census slice.

## Files changed

- `nomorals/cognition/surfaces.py` — injected `frame` parameter on
  `render_cognition_reply`; L4 import removed.
- `nomorals/agents/partner/runtime_cognition.py` — `_control_cognition`
  passes `frame_panel` into `render_cognition_reply`.
- `nomorals/browser/failures.py` — docstring correction only (stale
  layering claim).
- `tests/test_layering.py` — 4 new pins + comments.
- `tests/test_cognition_surfaces_round.py` — 1 new test.
- `ARCHITECTURE.md` — `MODULE_PINS` count 113 → 117 (both mentions).
- `docs/CAPS_SWEEP_SLICE112.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s112/` —
  `upward_violations_before.txt` (68, base),
  `upward_violations_after.txt` (64), `layering_before.txt`,
  `layering_after.txt`, `neighbours_before.txt`,
  `neighbours_after.txt` (11 files, incl. the two doc-count files),
  `owntests_before.txt`, `owntests_after.txt`, `pin_check.py`,
  `pin_check2.py`, `pin_check3.py` (static-importer scans),
  `simulate.py` (pre-edit full-scan simulation of the 4 pins),
  `probes.py`, `ruff_before.txt`, `ruff_after.txt`,
  `cog_round_base.py` / `failures_base.py` (base blobs for the ruff
  before-counts), `stale_numbers_base.txt` (base-worktree proof the
  stale-numbers test fails at base), `doctor.log`, `nm_home/`
  (fresh doctor home), `base-wt/` (pristine-base worktree at
  `6c0c3ff9` used to prove the stale-numbers failure pre-exists).
