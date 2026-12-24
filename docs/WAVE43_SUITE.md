# Wave 43 — Suite campaign: resume + queue root fixes

Base `8eb91c2f` (wave 42). Campaign resumed on a snapshot
refreshed to the wave-42 tree, `--resume`, deadline 600s,
parallel 2, chunk timeout 600s.
**VERDICT INCOMPLETE: 38/156 chunks, 552/2,279 files,
11,564 executed, 11,295 passed, 187 failed, 15 errors,
67 skipped, 729s wall** (was 33/156, 477 files, 9,882
executed, 171 failed). Full-suite green remains owed and
is not claimed. `shard1-chunk015` died mid-chunk under
memory pressure (3 OOM kills in the run); its bisect
halves recorded 149 passed and the chunk stays not-run
for the next resume — named, not hidden. 582 test files
added since campaign start are not in the frozen plan;
they belong to the next campaign.

## Queue classes root-fixed (not quarantined)

Re-ran the queue files on the wave-43 tree; stale recorded
failures (craftanything, workflow-era classes, triggers,
meta_standalone, materialcraft, font_preview,
business_social, skillbook) are green and stay recorded
only in the frozen campaign until their chunks re-run.
Classes fixed this wave, each re-run green:

- **Injected-seam provisioning gate** (video_download 10):
  `classify_url`/`download_video` gated on yt-dlp
  provisioning even when a fake `probe_fn`/`download_fn`
  was injected — the seam IS the extractor. Gates now
  apply only without a seam; no-seam/no-extractor stays
  honest `unknown`/install hint.
- **Room-reply delivery** (cross_relay 10, parity16
  pollres 4): `ROOM_REPLY_COMMANDS` (makepoll/pollres,
  wave 39) was honoured by `private_reply_required` but
  not by the parity dispatcher's private-lane remedy —
  sibling hunt found the second gate. Dispatcher now
  consults it; `relay` joined the set (its report is the
  room's receipt; grant stays personal).
- **SDK/clone absence** (k4a 7, texturecraft/anicraft
  attribution): parity runner skips `NoSdkError` cases by
  name like the display gate; probe asserts honest
  absence; attribution pins skip by name with checked
  counts asserted (9 texture, ≥10 anicraft, k4a 79).
- **Capability context** (texturecraft tool): registry
  context now carries `CapabilitySet.all()` explicitly.
- **Design-plain assertions** (skill_upgrades 4): battle
  narration is styled system text by design law; tests
  assert on `design.plain()` twin instead of weakening
  styling.
- **Stale pins/premises**: wave-33/36/37/38 registry tests
  now assert catalog/wiring drift law instead of frozen
  partial lists (promotions w41–w43); search
  `build_adapters(None)` is legal by design (unknown
  backend still raises); pass71 pre-flag rows are the
  `routine=-1` sentinel shape the migration now carries.

## Tests

`tests/test_wave43_suite.py` — injected-seam bypass pins,
room-reply delivery, k4a absence-skip shape. Queue batch
re-run green: video_download, k4a, cross_relay,
parity16_pollres, triggers, meta_standalone,
skill_upgrades, materialcraft, font_preview,
texturecraft, anicraft, search_sources, wave33/36/37/38
platform, pass71, business_social, skillbook,
craftanything.

## Owed (named, not claimed)

118 chunks remain; the recorded 187-failure + 15-error
queue beyond the classes above (incl. the not-run
chunk015 memory death — bisect leaf still to isolate);
next campaign must include the 582 post-plan test files;
full-suite green. Nothing here is green at suite scale
and nothing is claimed green.
