# Wave 38 — suite campaign, timeout bisect, failure queue

## Timeout chunk bisected to root

Wave-37's 600s timeout chunk (`shard0-chunk002`, 15 files, 0
executed recorded) was bisected file-by-file, isolated fresh-home,
240s cap: 14 passed; `tests/test_music_composer.py` was the slow
file (46 dots at 240s), not a hang. Root cause:
`MusicCreator.compose()` defaults to full audio+score+vocal
renders, and ~40 tests asserting only MIDI/lyrics/arrangement
paid that render — including all 24 styles. Tests now compose
light by default (`_compose()` helper); the full pipeline stays
covered end-to-end. Result: 66 passed in 13.03s.

Architecture fix, not just the test: shard planning weighted
chunks by test-def count, which hid a render-heavy 66-def file in
a 301-weight chunk. `scripts/suite_shards.py` now accepts
`--durations-from <slow_files.json>`; a file's weight is
max(def-count, measured seconds ceiling). Pinned by
`tests/test_wave38_suite.py`.

## Campaign (resumed scope, duration-weighted)

Todo: wave-37's 2,392 minus 117 files in its 8 executed chunks,
plus 4 new wave-38 test files = 2,279 files. Shards 6, parallel
3, chunk-files 15, chunk-timeout 600, deadline 660.

Result: **INCOMPLETE — suite NOT GREEN, not claimed green.**
11/156 chunks, 153/2,279 files, executed 3,280, passed 3,225,
failed 47, errors 0, skipped 8, wall 836s. The chunk containing
the composer (7 files, duration-weighted) passed 122/122.

## Failure queue root-fixed (47 failures, 15 files)

Every failing file reproduced isolated, then fixed at root —
product fixes where the product was wrong, test fixes where the
test pinned a retired surface:

- workflow: tmp-home mkdir; idempotent schedule returns
  `unchanged`/`already_scheduled` on re-add.
- triggers: canonical scheduler `list_jobs()` (retired
  cron_jobs/scheduled_tasks tables); firing tool on context
  registry.
- discord adapters: `_note_sent_id` initializes `_sent_ids`
  robustly.
- batchd: exploration share bounds under competition; idle
  capacity fills with exploration by design.
- userbot/WhatsApp buttons: owner-pump meta arms progress;
  progress id rides message meta; live-edit queue flushed.
- llm ssl: `verify_tls=False` removal raises — pinned.
- connectors CLI: no-DB vault degrades with locked note.
- venice: declared capabilities match implemented
  embed/vision; mock fallback opt-in explicit.
- pairing: platform replies asserted through `plain()`.
- font preview: harness capability grant; dict_ok refusals
  surface as Err with the refusal named.
- chat modes: living-world `/arena` is public multi-tenant.
- re_dynamic: sandbox security gate runs before engine state
  in gdb/frida/dispatch; gdb-copy test skips when rung unready.
- os_missions/docs: `_measure_modules`/`_measure_lines`
  restored (census definition); verifier parses exact census
  claims and legacy `~` claims.
- repo_map: `build_repo_map` is bounded by construction —
  walks names for the total, parses only shown files (was
  AST-parsing all ~3,968 package files for a 400-file map;
  41.8s → file passes in ~8s).
- duplicate class names: newer duplicates renamed with
  compatibility aliases (WhatsAppChannelSubscription,
  AudioStickerSession, SceneTrigger, Birthday/Sticker/Theme
  Intent); allowlist re-derived, 3 distinct entries added,
  4 resolved entries dropped.

All 15 queue files re-ran green isolated after fixes.

## Resume

Refresh the snapshot from the pushed tree first (resuming the
old snapshot would prove old code), then:

```
scripts/suite_shards.py --root <snapshot> \
  --out ~/workspace/suite-runs-w38/campaign \
  --files-from ~/workspace/suite-runs-w38/files-todo.txt \
  --durations-from ~/workspace/suite-runs-w38/slow_files.json \
  --shards 6 --parallel 3 --chunk-files 15 \
  --chunk-timeout 600 --resume
```

Full-suite green remains owed.
