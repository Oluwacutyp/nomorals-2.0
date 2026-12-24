# Wave 39 — suite campaign resume and queue root fixes

## Campaign state (honest)

The full suite is **not green** and the campaign is **incomplete**.

Resumed campaign result:

- Chunks: **20/156**
- Files in completed chunks: **288/2,279**
- Executed: **5,960**
- Passed: **5,836**
- Failed: **97**
- Errors: **0**
- Skipped: **27**
- Wall time: **1,021s**
- One timeout chunk: `shard2-chunk006` (600s, zero executed recorded).
  It must be bisected/root-caused on resume; it did not pass.

The new queue from chunks 004–006 was **50 failures across 17 files**.
Every one of those 17 files was reproduced isolated on the main
working tree in a scrubbed, campaign-like environment
(`HOME`/`NM_HOME` redirected, venv Python, `PYTHONHASHSEED=0`,
`TZ=UTC`) and root-fixed or shown to be a snapshot/environment
artifact:

- `test_gapfix_ci_contract.py` — passed isolated (27). The campaign
  snapshot lacks `.git`, so HEAD SHA resolution failed there.
- `test_wave13_entry_speed.py` — passed isolated (11).

## Runner root fix

The first resume attempt used system Python without `--python`:
145 chunks were marked failed with zero executed in ~4 seconds
(`/usr/bin/python3: No module named pytest`). That exposed a real
runner defect — infrastructure failure was recorded as chunk
failure and resume treated it as finished.

Root fix in `scripts/suite_shards.py`:

- Pytest preflight: the chosen `--python` must import pytest before
  any chunk launches. Failure is runner misuse (exit 3), with an
  error naming the venv Python. Plan-only/recompute modes exempt.
- `load_resumed` retries recorded chunks with `executed == 0`:
  zero executed is infrastructure, not a test verdict.
- Pinned by `tests/test_wave39_suite.py` (2 tests).

## Queue root fixes

- **Studio + CadCraft** (`test_studio.py`, `test_gapfix_cadcraft.py`):
  bare `ToolRegistry` is deny-closed, so harness grants
  (`CapabilitySet.all()`) were added; the studio CLI fixture now
  strips `NM_*` so its HOME layout is authoritative; CadCraft
  attribution honestly reports `skipped` when the upstream clone is
  absent. Verified: 74 passed.
- **Meta organs census** (`test_meta_standalone_round.py`): mesh
  node/tasks and hub server entries were intentionally removed
  after becoming wired; census pin 44/48 → 41/45. Verified: 15.
- **Wedge** (`test_gapfix_wedge.py`): duck-typed `ensure_job` now
  reconciles an overlap-policy-only update in place via
  `set_overlap_policy`; arena researcher loop reconciles the skip;
  backup arity `(0,3)`; play-resolver fakes accept new kwargs.
  Verified: 24.
- **Pollres private lane** (`test_parity16_pollres.py`):
  `/makepoll` and `/pollres` replies are room content, so
  `ROOM_REPLY_COMMANDS` keeps delivery in-room while the grant
  stays owner-only. Verified: 10.
- **Business social / Threads DM** (`test_business_social.py`):
  Threads DMs ride the browser rung (no public API). New
  `dm_engagement_gate` seam: where Playwright is unavailable the
  DM pass records the platform gated, not a per-poll `dm_failed`;
  comment reads are unaffected. Verified: 37.
- **Skillbook** (`test_skillbook.py`): `LAYER_GROUPS` had drifted
  from the canonical `tests/test_layering.py` map — resynced and
  layer files regenerated; context-seam tests opt into
  `include_skills=True` (the documented opt-in). Verified: 15.
- **Download expansion** (`test_download_expansion.py`): durable
  failure memory keyed by URL leaked across cases sharing URLs —
  each test now gets its own `NM_HOME`; gateway fake accepts
  `buttons`; substitution assertions match the designed card.
  Verified in the combined queue run.
- **Slash help** (`test_slash_help_routing.py`): audience law
  (2026-12-22) — the owner's DM on the public bot is a private
  audience and gets the full catalog; a stranger on that bot gets
  the public catalog, smaller than the full menu. Tests now pin
  both sides.
- **Partner error scan** (`test_partner_failures.py`): 16 findings
  in `nomorals/agents/partner` cleared — deliberate fallbacks
  annotated `noqa: S110`, actor supervision `noqa: BLE001`, and
  the group-actor outbox retry narrowed from `BaseException` to
  `Exception` so KeyboardInterrupt/SystemExit are never retried.
- **WhatsApp digest / JustWatch ensure**: canonical ensure status
  semantics pinned (`created` → `unchanged`, `already_scheduled`,
  same job fields, no duplicates; identity not promised).
- **Brain Qwen3** (`test_brain_upgrade.py`): store dimension is
  pinned at 512 (H-14); the server's native 8-dim vector is padded,
  provider dimension recorded in health flags.
- **InDesign attribution** (`test_gapfix_inddutils.py`): upstream
  clone absence is honest `skipped` by name, never a silent pass.
- **D15 routing** (`test_d15p3_release_recheck.py`): wave-17
  exactly-once — all-owner-channels records no restriction, but
  one surface delivers and the rest are already-delivered.

## Still owed

- Full-suite green: campaign at 20/156 chunks. Resume with a
  refreshed snapshot of the pushed wave-39 tree:

  ```bash
  python3 scripts/suite_shards.py \
    --root ~/workspace/suite-runs-w38/snapshot \
    --python ~/workspace/nomorals-sandbox/venv/bin/python \
    --out ~/workspace/suite-runs-w38/campaign \
    --files-from ~/workspace/suite-runs-w38/files-todo.txt \
    --durations-from ~/workspace/suite-runs-w38/slow_files.json \
    --shards 6 --parallel 3 --chunk-files 15 \
    --chunk-timeout 600 --deadline-seconds 660 --resume
  ```

  (Refresh the snapshot and file list first; the timeout chunk
  `shard2-chunk006` needs bisecting, not quarantining.)
- Live proof with Stephanie (see `docs/WAVE39_LIVE_PROOF.md`):
  probes are prepared and dry-run only; nothing has run live.
