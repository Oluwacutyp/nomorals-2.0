# CAPS SWEEP — SLICE 38: fix the pre-existing test failures

Base: `3e3485b` (slice 37 — in-handler progress milestones + learn/train
sweep, i.e. slices 1–37). Branch: `feat/games-classes-improve-slice38`.
No merge to main; no push yet (coordinator pushes/merges at the end).

## 1. Baseline — every assigned failure reproduced pre-existing

All 15 assigned failures were reproduced on a pristine clean-checkout
worktree at `4e6f4ab` (slice-36 base,
`~/workspace/cap-sweep-scratch/s38/base-4e6f4ab`), same 15 fail there:

- registry coverage ×5, provisioning chat ×4, osint temp-mail ×1,
  slash-help routing ×2, help-sync ×1, DJ cue suggester ×1, DJ
  madmom-2040 ×1. The slice-36 scratch logs (`base1.log`,
  `base_dj.log`) agree, except `test_help_sync` (not run there) and
  `test_models_provision.py::test_whisperx_inventory_detail_names_token`
  (failed in the s36 base logs, passes standalone on `3e3485b` — see §5).

Worktree note: `~/workspace/nomorals-2.0-gc-s38` arrived mid-checkout
(thousands of files deleted, `index.lock` held by the still-running
`worktree add`). Restored with `git restore .` after the add
finished; verified clean at `3e3485b` before starting. Baselines were
taken in the clean-checkout worktree, never with `git stash`.

## 2. Per-failure verdicts (what was wrong, what changed)

### Registry coverage ×5 (+ help-sync ×1) — registry wrong, test detector wrong

- **Duplicate literal keys (`mylist`/`save` in COMMAND_DETAILS,
  `mylist`/`save`/`show` in LIST_ONELINERS).** The registry was wrong:
  each key appeared twice in one dict literal; Python keeps the LAST,
  so the first entries were shadowed dead text. Removed the shadowed
  first entries, kept the effective (later, richer) ones. For `show`
  the kept entry is the one with `| tick`.
- **`/cognition` placeholder help page (and `agency`/`autonomy`/
  `braineval` the same).** The registry was wrong: the four kinds had
  no `COMMAND_DETAILS` entry and no `LIST_ONELINERS` entry, so the
  fill loop backfilled `"run /<kind>."` placeholders. Wrote real
  pages (what/usage/example/related) from the actual handlers in
  `nomorals/agents/partner/runtime_cognition.py`, plus real
  one-liners. (pytest reports only the first subTest failure, so the
  report named only `/cognition`; all four were placeholders.)
- **`bingo` missing from every `/list` group (and from
  `list_catalog()`).** The registry was wrong: `bingo` is in
  `CONTROL_COMMANDS`, `GAME_COMMANDS` and `PUBLIC_GAME_COMMANDS` but
  in no `LIST_GROUPS` entry. Added it to the games group in both
  `LIST_GROUPS` and `_HELP_GROUPS` (the detailed-help groups had the
  same gap).
- **No `handle_control` dispatch for `agency`/`autonomy`/`braineval`/
  `cognition`.** The dispatch is REAL — it lives in
  `_handle_control_inner` as a pre-parse regex interception
  (`^/(cognition|agency|autonomy|braineval)\b`, so the full tail
  reaches the handler), routed to `RuntimeCognitionMixin`. The
  coverage tests' `_handled_kinds` detector only recognised
  `kind ==` / `kind in {…}` / `kind in (…)` shapes, so it missed the
  interception. The detector was the wrong side: extended it in both
  `tests/test_command_registry_coverage.py` and
  `tests/test_help_sync.py` to recognise the interception regex, and
  fixed the two stale comments that said these kinds are "not in the
  control catalog" (`runtime.py`, `runtime_cognition.py` — they ARE
  catalog kinds now). Added dynamic proof: two tests drive all four
  kinds through `handle_control` with mocked handlers and assert the
  full tail arrives (`/cognition proposals approve 3` reaches
  `_control_cognition` whole).

### Help routing ×2 — test stale vs the menu, harness missing the edit verb

- **Content:** bare `/help` on a buttons+edit surface opens the live
  menu home (2026-11-07 paging law), not the old catalog-overview
  card — the test's `"public catalog"` / `"full catalog"` strings no
  longer exist in the reply. The menu IS the intended surface, and it
  carries the distinction: `🔐 mode: public` + 335 commands on the
  gated bot vs `🔐 mode: owner-gated` + 769 on the personal bot.
  Updated the assertions to the menu contract (mode line, owner-only
  kinds absent, menu title) and added a comparison test decoding the
  menu's circled-digit totals (public < full, counts not pinned).
- **Count (2 sends, not 1):** the first `_process` in a fresh process
  takes ~2.9s (measured), tripping the 2.0s funnel-progress timer, so
  a `⏳ help…` working message posts and the final reply EDITS it in
  place — one visible message on real Telegram. The test's
  `FakeAdapter` had no `edit_message` verb, so the edit fell back to
  a fresh send and the test counted two. Gave the fake the real
  adapter's edit verb (replace in place by message id), so the
  funnel's edit path is now exercised instead of unmodelled.

### Provisioning chat ×4 — markup split the command; --sync is the form

- **`/provision huggingface` not found in the offer (×2).** The offer
  text is plain (`say /provision huggingface …`), but the
  copyable-commands scanner marked only `/provision`: `huggingface`
  is a bare plain word, not arg-like and not in `_SUBCOMMAND_WORDS`.
  Per the owner rule each command must be ONE copyable span, so the
  scanner was wrong: added a per-command argument vocabulary
  (`_COMMAND_ARG_WORDS` in `output_style.py`) fed lazily from the
  provision registry (ids + aliases + bundle names), so
  `/provision huggingface` / `/provision hf` / `/provision groq`
  mark as one span. (First attempt used a `..accounts` relative
  import — one level short from `nomorals.social.chat`; fixed to
  `...accounts`.)
- **Drive results expected inline, got the ack (×2: desk, odds_api).**
  Slice 36 backgrounds `/provision <service>` behind one ack — the
  tests called it synchronously. The `--sync` form already existed
  (`strip_sync_flag`, slice 36); the tests now use it
  (`/provision desk --sync`, `/provision odds_api --sync`,
  `/provision hf --sync`), which runs the same drive code inline.
  Added `test_provision_async_ack_then_delivery`: bare `/provision hf`
  acks at once and the verdict (`provisioned Hugging Face`) lands in
  the chat when the job finishes.
- **Duplicate-guard trip (`/provision is already running here`).**
  The shared job registry is process-global and the desk job was
  still running when the odds test ran (same chat+kind → same guard
  key). Using `--sync` in the drive tests removes the registry from
  those paths entirely, so no cross-test collision.

### OSINT temp-mail ×1 — the test was wrong

`CASCADE_PROVIDERS[0] == "mailtm"` contradicts three sources that
agree: the module docstring ("mail.tm — the cascade primary" among
PUBLIC providers; "owndomain — First in the cascade when configured"),
the `CASCADE_PROVIDERS` comment ("the owner's own domain first when
configured … its probe() is False when unconfigured, so the cascade
skips it silently"), and the `/tempmail` help text ("own domain →
mail.tm → 1secmail → guerrilla"). Corrected the test to pin the
documented order `["owndomain", "mailtm", "1secmail", "guerrillamail"]`
and added a behavioural test: with `owndomain`'s probe failing, the
cascade skips it and takes `mailtm`.

### DJ ×2 — one env fix, one code fix

- **`test_cue_suggester_beats_code_rule` (sklearn missing).**
  Environmental: `scikit-learn` is a declared dependency
  (`pyproject.toml`: `scikit-learn>=1.3,<2`) but was not installed on
  this VM. Installed `scikit-learn==1.5.2` into the user site
  (`~/.local`, `--break-system-packages --user` — no system package
  touched). First attempt installed 1.10.0 + numpy 2.5.5, which broke
  the system pandas (built against numpy 1.26.4: "numpy.dtype size
  changed"); removed the user-site numpy/scipy 2.x and re-installed
  1.5.2 against the system numpy 1.26.4 / scipy 1.11.4. Verified:
  numpy 1.26.4, pandas 2.1.4, sklearn 1.5.2, scipy 1.11.4 import
  clean together. The test now passes for real. (The user's box is
  expected to have sklearn already; this only fixes this VM.)
- **`test_2040_missing_madmom_raises_runtime_error_not_import_error`
  (missing numpy in the madmom venv).** Two findings. (1) The venv at
  `~/.nomorals/dj/madmom-venv` is BARE — only pip, no numpy, no
  madmom, no scipy: provisioning never ran/completed there. That is
  the environment's honest state; `madmom_available()` correctly
  reports unavailable and `test_madmom_rung_real_beats` skips.
  (2) The CODE was wrong: `madmom_beat_track` let the venv rung's
  `RuntimeError("madmom venv run failed … ModuleNotFoundError: No
  module named 'numpy'")` leak past the function's documented named
  wall. Wrapped the venv failure into `madmom beat tracking failed: …
  ` with the cause kept inside, and made `madmom_available()`'s
  reason name the missing piece (`No module named 'numpy'`) instead
  of only the repair step. Added a pinning test for the named wall +
  cause. The venv itself stays unprovisioned on this VM — full
  provisioning (Cython build from source) is `/dj desk provision`'s
  job on the user's box, not this slice's.

## 3. Results (TMPDIR `~/workspace/cap-sweep-scratch/s38/tmp`,
PYTHONPATH `~/.local/lib/python3.12/site-packages`)

| suite | result | baseline (clean `4e6f4ab`) |
|---|---|---|
| affected set (8 files: registry coverage, provisioning chat, osint wiring, slash help routing, help sync, dj desk, dj desk failures, copyable commands) | **159 tests, 0 failures, 1 skipped** (junitxml) | 15 failed |
| `tests/test_chat_jobs.py` + `tests/test_chat_jobs_slice37.py` + `tests/test_helpdesk.py` | 3 failed (see §5) | 5 failed in the same combination |
| neighbour batch (output style/design, helpdesk, provisioning, models/character provision, helpdouble ×5, whatsapp help menus) | 5 failed (see §5) | 8 failed in the same batch |

New tests added (7): registry dynamic dispatch ×2, provisioning async
delivery ×1, osint cascade skip ×1, copyable provision span ×1, DJ
2040 named-wall ×1, slash-help menu comparison ×1. Side effect of
the dedup: 2 helpdesk tests that failed on the baseline
(`test_mylist_save_thanks_grouped_with_real_details`,
`test_help_groups_derived_from_list_groups`) now pass — the shadowed
first `mylist`/`save` pages were the cause.

## 4. Boot check

Probe `~/workspace/cap-sweep-scratch/s38/boot_probe.py` in an isolated
`NM_HOME` (`~/workspace/cap-sweep-scratch/s38/boot-home`) — builds the
real `PartnerRuntime` over a fresh home and asserts the slice-38
surface.

Observed: `BOOT OK: PartnerRuntime built, 769 commands,
cognition-family pages real, bingo listed, --sync strips, cascade
owndomain→mailtm, madmom wall honest`. No "Devon: ready" banner exists
in the codebase to quote — the probe asserts the build itself, not a
banner string. Live Telegram/WhatsApp behaviour was not proven on this
VM — all proof is harnesses/mocks; the live leg needs the user's box.

## 5. Known limits / deliberately left for a later slice

- Neighbour failures, all verified pre-existing on the clean `4e6f4ab`
  baseline (same batch, same failures) and outside this slice's
  assigned 15:
  - `test_output_style_adaptive.py` ×3–4 (adaptive buttons; the set
    varies run to run — order-dependent within that file).
  - `test_output_design.py::HelpMenuTests::test_help_menu_coverage_matches_help_text`
    (WhatsApp help menu drops slowmode/massreport/cleanup/rmdeleted/
    rminactive vs the expected list).
  - `test_models_provision.py::test_whisperx_inventory_detail_names_token`
    (fails in batch on baseline and branch, passes alone on both —
    order-dependent/flaky).
  - `tests/test_helpdesk.py` ×3 in combination with `test_chat_jobs*`
    (`test_search_buttons_match_display_and_home`,
    `test_brain_help_and_tools_list_tools`,
    `test_cli_help_and_commands_search`); alone on this branch the
    file is 30/30 green.
- The madmom venv on this VM is still bare (no numpy/madmom/scipy);
  real beat-tracking proof needs `/dj desk provision` (or
  `provision_madmom()`) on a box where that build can run.
- `scikit-learn==1.5.2` was installed into this VM's user site only;
  it is environment setup, not a repo change — the user's box is
  expected to already have it.
- Live Telegram/WhatsApp behaviour was not proven on this VM — all
  proof is harnesses/mocks; the live leg needs the user's box.
