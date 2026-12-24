# Wave 31 cobalt — direct-media chain fallthrough ordering

Base: main `e0c026c6` (wave 30). No push. Owned:
`nomorals/media/downloader.py`, `tests/test_wave31_cobalt.py`,
this doc. Sibling wave-31 builders are in the same tree
(arena / capability_ladder / probes); none of their files were
touched.

## The gap at base

`tests/test_gapfix_cobalt.py::ChainTests` failed 4/6 (direct mp4,
mp3, jpg, gif-from-video; the two refusal tests passed). Every
failure showed `stages=['direct']` and "the site refused or the
media is gone/protected" for a file being served fine on loopback.

Root cause, in order:

1. The URL is a direct-media link (extractor descriptor
   `direct-media`, extraction rule `direct`). yt-dlp is not
   installed on this box, so the direct stage falls back to the
   SSRF-guarded direct-HTTP fetch (`nomorals/tools/media.py` →
   `nomorals/core/http.py`), which refuses the loopback address:
   `SSRF block: private address 127.0.0.1 in '…'`.
2. The chain's dead-link break (`_stage_proved_dead_link`) scans
   the previous stage's error for `_DEAD_LINK_MARKERS`, which
   includes the bare word `private` — meant for private *content*
   (SoundCloud/YouTube). "Private **address**" matched, so the
   break fired at the top of the kit iteration.
3. The kit rung — `download_kit.ResumeDownloader`, the designated
   stronger fetcher of the same direct file — therefore **never
   engaged after direct failed**, for any loopback/LAN
   direct-media link whenever yt-dlp is absent. The same link
   lands through yt-dlp when it is installed: capability depended
   on an optional dependency's presence.
4. The exhausted chain then recorded the URL in the dead-link
   failure memory as `site_error`, so the next caller (the gif
   test, same URL) was refused fast — "this link failed recently
   (site_error) — not re-fetched" — without any fetch. Box egress
   policy had been misread as link death, twice.

## The fix (downloader.py only)

Fallthrough ordering, not quarantine and not a marker deletion:

- **`_is_ssrf_refusal()`** — an SSRF-guard refusal (`SSRF block:`
  / `private address`) is evidence about the route the stage used,
  never about the link. `_stage_proved_dead_link` skips such logs;
  private *content* ("Private video…") still proves a link dead.
- **Kit gets its turn** — in the canonical chain loop, a dead-link
  verdict no longer breaks before the kit rung when the kit will
  actually engage (descriptor extraction rule `direct`, `kit` in
  the site's chain, kit not already spent as the learned-first
  stage). The direct stage's verdict is about *its* route (yt-dlp
  absent → SSRF-guarded fallback; a 404 to its headers); the kit's
  resumable fetch is the fallthrough that exists for that failure.
  The verdict is remembered, not dropped: if the kit also fails,
  the chain stops before connector / proxy / rendered / browser —
  the anti-hammering rule (owner report 2026-11-17) is unchanged
  for the expensive rungs, and unchanged entirely for non-direct
  URLs (a SoundCloud 404 still stops the chain at `direct`, kit
  included — pinned by `test_gapfix_music_chain` and re-pinned in
  `test_wave31_cobalt`).
- **Failure memory** — SSRF-refusal stage logs are excluded from
  the recordable kinds, like local-write and dependency-missing
  failures: a run whose only remote-shaped evidence is the box
  refusing an address class condemns nothing.

Canonical stage order is untouched (`direct → kit → connector →
proxy → rendered → browser`, still pinned by `test_downloader`);
no site descriptor, kit, or tools code changed.

## Proof (isolated: fresh `NM_HOME` per run, sandbox venv)

- `tests/test_gapfix_cobalt.py` — **17 passed** (was 13 + 4
  ChainTests failures).
- `tests/test_wave31_cobalt.py` — **8 passed**: SSRF refusal is
  not dead-link proof; private content still is; kit engages
  after direct SSRF refusal and after direct 404; dead verdict
  stops the chain after kit also fails (later rungs never called);
  non-direct 404 still stops before kit; SSRF-only failure does
  not condemn the URL; real unstubbed loopback direct-media fetch
  lands.
- Adjacent, same isolated run: `test_gapfix_cobalt` +
  `test_wave31_cobalt` + `test_downloader` +
  `test_pass76_downloads_converge` + `test_gapfix_music_chain` +
  `test_downloader_failures` + `test_gapfix_scfix_downloader` +
  `test_download_orchestration` — **153 passed**, 3 deselected:
  `test_downloader.py::ToolWiringTests` x3, pre-existing on base
  `e0c026c6` (`nomorals/tools/media.py` registers with
  `action_capabilities=`; the test's fake registry does not accept
  it — neither file is in this builder's ownership or diff).

Note for suite runners: the dead-link failure memory persists
under `NM_HOME` (`~/.nomorals/failures/` by default). Running
these tests without an isolated `NM_HOME` poisons later runs of
the same URLs for the memory's TTL — that is how the gif failure
and a transient pass-76 failure presented during this wave. The
poisoned store from this builder's first non-isolated runs (7
entries, all test URLs) was removed.
