# Wave-21 suite builder B — cluster 2 + timeout chunks

Base `7e965cf3` (main), shared tree, no commit/push by this builder.
Scope: the 59-queue cluster-2 failures assigned to B plus the
wave-20 timeout chunks (shard1-chunk000, shard2-chunk000,
shard0-chunk002). Reproduced first under isolated `env -i`
(HOME/NM_HOME/TMPDIR/XDG in a fresh temp dir, venv python,
`PYTHONHASHSEED=0`): batch 1 reproduced 6/6 assigned failures
(w85c ×3, partner_style, group_p5, d15 census).

## Counts

Assigned queue: 25 failing nodes + 1 error-scan node covering
13 sites + 3 timeout chunks.

| Cluster | Nodes | Outcome |
|---|---|---|
| w85c gating | 3 | fixed (test contract) |
| partner_style cap | 1 | fixed (test + fallback table) |
| group_p5 balance | 1 | fixed (test + doc contract) |
| d15 producer census | 1 | fixed (re-census) |
| reply_keyboard | 3 | fixed (test contract + fake) |
| skill_learn_buttons | 2 | fixed (test contract) |
| pass7 alert tiers | 3 | fixed (fixture identity binding) |
| slice42 lease_needs | 3 | fixed (adjudication row) |
| research_loop | 1 | fixed (code + test) |
| leads dm manual | 1 | fixed (NM_HOME seam) |
| stat_points deferred XP | 1 | fixed (test race) |
| groups_tier3 scavenger | 1 | fixed (proof contract) |
| voice error-scan | 1 (13 sites) | fixed (record/narrow) |
| videogen_html_real | 2 | fixed (candidate roots + wiring) |
| wave5 parallel probe | 1 | fixed (concurrency proof) |
| timeout chunks | 3 chunks | bisection + slow-file ledger |

## Root causes

Most of cluster 2 was stale tests pinning contracts that a
later owner correction deliberately replaced — the code was
right and the pin was wrong. Each such test now pins the
current contract at equal or greater strength (exact
keyboards, exact modes, privacy assertions kept or added),
never a loosened assertion:

- **w85c (3)** — identity+audience rule (2026-12-22): owner
  in a group keeps identity/commands, group audience gets
  group mode and no owner-private context. Gate kill-switch
  turns the persona gate off; the context-scope snapshot
  still keeps owner memory out of a stranger DM. Tests now
  pin both boundaries.
- **partner_style (1)** — WhatsApp hard cap is the protocol
  65536 (`platform_limits`, verified 2026-11-04), not the
  invented 4000. Test updated; the style fallback table
  (used only if platform_limits cannot import) corrected to
  match, so the two sources cannot disagree again.
- **group_p5 (1)** — `/balance` is a privacy floor
  (`private_reply_required("balance")`, command-surface
  matrix): the p5 ephemeral switch cannot make a member's
  balance public. Test renamed/repinned; stale
  "when settings allow" doc in `control.py` corrected.
- **reply_keyboard (3)** — Bot API 9.4 cell styles ride the
  reply keyboard; one keyboard per message and the message's
  own inline buttons win (owner order 2026-12-06), empty
  remove verb wins outright (new pin). Gateway fake now
  mirrors the wave-15 outbox-lane `__init__` state.
- **skill_learn_buttons (2)** — adaptive game fallback is the
  family strip (Arena/Proposals) plus the universal Home row;
  declared actions render in order plus Home. Exact pins.
- **groups_tier3 scavenger (1)** — a claim is not a find:
  `submit` requires proof evidencing the item. Test submits
  naming proof, and pins no-proof rejection.

Real code/fixture bugs:

- **d15 producer census (1)** — 7 findings: 4 organs_bus
  `qa_self_check`/`self_proof` publishes are organ event-bus,
  not Notifier (excluded rows added); weekly-review producer
  moved `run_weekly_review_tick_once` → `_run_tick_locked`
  (row renamed, same briefing/unhinted); finance alerts
  delivery consolidated into `finance/tools`
  `register.finance_alert._notify` (already a row), so the
  stale `finance/alerts` row is removed. Census:
  104 producers + 88 excluded = 192 sites. Count pins updated
  in `test_d15_delivery_records.py` and (consequence)
  `test_d15p1_report_candidates.py`.
- **pass7 alert tiers (3)** — destination validation
  (2026-12-06) refuses push targets whose chat id is not a
  bound owner user id; the fixture set `owner_chats` without
  `owner_sender_ids`, so every PAGE was correctly refused.
  Fixture binds the owner identity.
- **slice42 lease_needs (3)** — `games_stat_points`
  (db.admin) was unadjudicated. Row added with evidence:
  exactly-once/idempotent backfill + read-only ledger,
  SQLite single-writer + award ledger is the fence.
- **research_loop (1)** — `ensure_research_job` reported
  `scheduled=False` for an in-place interval update.
  `scheduled` now means created-or-updated (morning_pulse
  precedent); `already_scheduled` means it existed before.
- **leads (1)** — `LeadDMQueue` default path used
  `Path.home()/data` ignoring NM_HOME and never created the
  parent, so manual DM died under isolated HOME. Default now
  `nm_path("data", "lead_dm_queue.db")`; queue creates its
  parent dir.
- **stat_points deferred XP (1)** — race: the background
  retry applies the pending award the moment the test
  restored the write seam, before the pending assertions.
  Assertions now run while the seam is held down; exactly-
  once apply still proven after restore.
- **voice error-scan (13 sites)** — swallowed/ignored/bare
  excepts across cache, livekit_call, model_bundle,
  rvc_runtime, vits: record to the voice failure ledger or
  log with the exception, narrow bare excepts,
  `except BaseException` cleanup restructured to
  try/finally, and `bertfe.default_cache_dir` no longer
  imports a `voice_model_dir` that never existed (NM_HOME
  seam directly). `error_scan nomorals/voice`: 0 findings.
- **videogen_html_real (2)** — detection went blind under an
  isolated HOME and this box has no engine at all.
  `provision.browsers_roots()` now checks the pin (only root
  when pinned), `XDG_CACHE_HOME/ms-playwright`, HOME root,
  and the account-home root; `chromium_root()` names the
  root holding the build; `playwright_usable()` pins
  `PLAYWRIGHT_BROWSERS_PATH` to the found root so launch
  resolution matches detection. Detection proven against a
  real build shape under isolated HOME/XDG; on-this-box
  engine tests skip honestly when absent.
- **wave5 parallel probe (1)** — wall-clock ratio flaked
  under shard contention (parallel 1.15s vs serial 1.02s).
  Concurrency is now proven at the server: max in-flight
  == 1 serial, >= 4 with 8 lanes.

## Timeout chunks: bisection + slow-file ledger

`scripts/suite_shards.py`:

- A chunk that times out bisects in the same invocation
  (deadline permitting); on `--resume`, a recorded
  timeout/error chunk with >1 file bisects immediately
  instead of retrying whole — the exact failure that burned
  shard1-chunk000/shard2-chunk000/shard0-chunk002 twice.
- Bisection is weight-balanced (LPT halves), recursive,
  deterministic; subchunk slugs `shardN-chunkNNN.b0/.b1/...`
  with their own log/junit/summary; subchunk timeout is the
  proportional share plus headroom (half weight → 75% of
  parent budget, floored 120s, capped at parent).
- Single-file leaves that time out name their file in
  `slow_files`; the parent summary records the bisection
  tree (`subchunks`) and folds finished leaves' counts
  upward. Campaign totals count finished subchunk tests
  even when the parent stays incomplete; completeness/green
  still require every chunk done — no partial green.
- Per-file junit durations feed `slow_files.json` +
  `campaign.json["slow_files"]` (`--slow-file-seconds`,
  default 60), timeout leaves included; chunk logs carry
  `--durations=25` so the slowest tests name themselves.
- `--no-bisect-timeouts` restores whole-chunk retry.
- Old summaries without the new fields still resume.

Pinned by `tests/test_wave21_suite_b.py` (7 tests): bisect
balance/disjoint/covering, sub-timeout math, junit durations,
ledger threshold + timeout leaves, resume-bisects (spy: whole
chunk never re-run, hung file named, other files counted,
ledger on disk), fresh-timeout real-subprocess bisection
(sleeping file named, others pass), `--durations` in cmd.

Resume the wave-20 campaign with the same command as
`docs/SUITE_RUNTIME.md`; the three timeout chunks will now
bisect automatically:

```bash
python3 scripts/suite_shards.py \
  --root <clean-worktree> --python <venv>/bin/python \
  --out ~/workspace/suite-runs-w20/campaign \
  --shards 4 --parallel 4 --chunk-files 25 \
  --chunk-timeout 1800 --resume
```

## Verification (isolated env -i, venv python)

Commands are `/tmp/run_iso.sh <label> -- <nodes> -q` (fresh
HOME/NM_HOME/TMPDIR/XDG per batch). Results recorded below
as run; see the builder report for the final tally.

- Repro batch: 6 failed, 3 passed (the assigned failures).
- `test_wave21_suite_b.py` + `test_wave20_suite_shards.py`:
  16 passed.
- reply_keyboard + skill fallback + leads dm + scavenger +
  wave5 concurrency + partner cap + w85c gating: 16 passed.
- pass7 tiers + slice42 lease + research stale + stat
  deferred: 14 passed.
- Adjacent full files (voice_failures, leads, scavenger,
  videogen_html_real, reply_keyboard, skill_learn_buttons):
  65 passed, 5 skipped (no engine on this box).
- w85c BrainGatingTest + group_p5 full + d15 census +
  d15p1 inventory: 15 passed.
- partner_style full + research JobTests: 25 passed.
- stat_points full + wave5 concurrency + slice42 full:
  22 passed.

## Remaining

- Full sharded campaign still owed (not green, not claimed):
  resume as above; timeout chunks now bisect, slow files
  land in `slow_files.json`.
- Adjacent stale pins outside B ownership noticed, not
  edited: `test_partner_social_f2.py`
  `test_gate_decision_owner_originated_anywhere` still pins
  owner-in-group == MODE_OWNER (superseded by the same
  identity+audience rule as w85c).
- No playwright/Chromium on this box: real HTML render tests
  skip; detection + launch wiring are proven, the render
  itself needs a box with the engine.
