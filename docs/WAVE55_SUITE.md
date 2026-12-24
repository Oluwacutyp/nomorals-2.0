# Wave 55 — suite campaign resume + queue 50 root-fixed (2026-12-24)

Status: **NOT GREEN — campaign INCOMPLETE.** Full-suite green remains
owed and is not claimed.

## Campaign slice

Base `93b62378` (wave 54), clean tree. Snapshot isolated from
concurrent builders (`git archive HEAD` to
`~/workspace/suite-runs-w55/snapshot`), frozen-plan campaign resumed
in place (`~/workspace/suite-runs-w38/campaign`):

```
env -i HOME=/tmp/w55-suite NM_HOME=/tmp/w55-suite/nm \
  venv/bin/python scripts/suite_shards.py \
  --root ~/workspace/suite-runs-w55/snapshot \
  --python ~/workspace/nomorals-sandbox/venv/bin/python \
  --out ~/workspace/suite-runs-w38/campaign \
  --shards 6 --parallel 2 --chunk-files 15 --chunk-timeout 600 \
  --deadline-seconds 540 --resume
```

Result: exit 2 INCOMPLETE, **81/156 chunks, 1,180/2,279 files,
executed 24,936, passed 24,290, failed 436, errors 28, skipped 182,
wall 1,093 s** (was 76/156, 1,106 files, 23,297 executed, 386 failed,
28 errors). New chunks: shard2-chunk024 (2 failed), shard2-chunk025
(passed), shard3-chunk001 (6), shard3-chunk002 (12), shard4-chunk000
(30, 596 s — the double-send sweep file dominates it);
shard0-chunk021's bisected leaves re-ran 295/295 clean (chunk still
records its prior timeout). Recorded totals still carry pre-fix
failures inside frozen chunk summaries until those chunks re-run;
the isolated whole-file runs below are this wave's proof.

## Queue 50/50 root-fixed

- **double_send_sweep 30** (personal commands status/mood/model/
  platforms/apps × group surfaces × shared/divergent): not a product
  double — the sweep counted the private-lane pointer as a second
  answer, the exact false double wave 28 killed in
  `test_double_send_apps._apps_replies` but never carried into the
  sweep. `_sends` now excludes the pointer and a new
  `_assert_pointer_law` proves the stronger law on every surface:
  personal-in-group = exactly one pointer posted to the group chat
  and the answer itself never lands in the group (private lane);
  every other shape = zero pointers. The room post delivered to the
  userbot stream is now the pointer for personal commands (what
  actually lands in the room), and the userbot stands down on it.
- **edit_loop 11 + trendclip_status 1**: bare fixture contexts are
  deny-closed by design (wave-51 law) and apply_patch/trendclip
  tools declare fs.write — fixtures now mirror the owner context
  grant (`CapabilitySet.all()`). Behind that, trendclip's unknown-job
  pin was stale against the CR-10 dict_ok protocol: an in-band
  `{"ok": False}` refusal surfaces as `Err` naming the job, never a
  successful call; pin updated to the protocol.
- **gapfix_trendclip pin 1**: faster-whisper bound gained `<2`; pin
  now asserts the `>=1.1` floor prefix in both provisioner argv and
  pyproject media extra instead of the exact old string.
- **redteam 2**: S8 allowlist gains `api/mcp_server.py` after
  verifying both `issue_confirmation` sites mint only after the human
  client accepts (elicitation accept, or MRTR signed requestState +
  accept, args-bound digest) — an operator-facing path, not a
  programmatic bypass. `test_register_sanitizes_description` now
  declares `capability="none", read_only=True` per the strict
  registry law it predated.
- **skills arena 4**: cast lines render in decorative mathematical/
  script glyphs; content pins NFKC-fold before matching (wave-49
  class) instead of pinning the font.
- **reply_keyboard 1**: `__new__` gateway fixture now carries the
  observer state `send()` consults (`_inbound/_outbound_observers`,
  `_observers_lock`) at its `__init__` defaults, same pattern as the
  outbox-lane state already mirrored there.

## Proof

Isolated venv (`~/workspace/nomorals-sandbox/venv`), `env -i`,
separate HOME/NM_HOME/TMPDIR, `PYTHONDONTWRITEBYTECODE=1`:
whole files `test_double_send_sweep` (99) + `test_edit_loop` (64) +
`test_redteam` (67) + `test_skills` (27) + `test_reply_keyboard` (5)
+ the 2 trendclip queue tests = **264 collected, exit 0** (335 s).

## Owed (named, not claimed)

75 chunks remain in the frozen record; recorded 436-failure +
28-error totals include pre-fix classes until chunks re-run; the
next campaign must include post-plan test files (2,916 on disk vs
2,279 planned); shard4-chunk000's 596 s (sweep file) is the named
slow root for chunk sizing; full-suite green.
