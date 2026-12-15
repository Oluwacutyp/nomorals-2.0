# Learned music techniques — proof renders (slice C)

Every technique below was **researched from a live source, implemented as a real
music-organ row, and proven by a real run** through the learner's own verifier
(`verify_music_skill`): a variant renders on a fixture clip and passes the
spectrum check (file exists, ffprobe duration, no clipping, the DSP measurably
changed the audio); a source runs the real health loop; a lyric form renders
and passes its structural grade. A technique with no passing verification is
NOT learned — the learner records it rejected (see `learn-run-report.json`:
16 learned, 6 rejected).

Fixture: two-tone WAV (110 Hz + 880 Hz sines, 4.0 s) — the low tone is what a
bass-forward chain must lift, the high tone is what a varispeed chain must
move. Reproduce every proof with:

```
python3 examples/learned-music/make_proofs.py
```

The script exits non-zero if any proof fails its check — except the Audius
health check, which is recorded honestly (up or down with the reason) because
this cell cannot reach the web at all. `proofs.json` is the machine-readable
evidence (render seconds, bytes, ffprobe duration, spectrum checks, lyric
grade, health result). The full learn pass over the research corpus is:

```
python3 examples/learned-music/run_learn_pass.py
```

## The learn run

`run_learn_pass.py` fed the transcribed research corpus (`research-sources.json`)
through the real `UniversalLearner` pipeline (mechanical extraction, the music
implement hook, `verify_music_skill`) into a standalone registry
(`learn-registry.db`, gitignored like slice B's — the JSON report is the
committed evidence). Per-area results:

- TikTok phonk slowed reverb: researched=3 extracted=9 learned=9 rejected=0
- Audius music source: researched=2 extracted=5 learned=0 rejected=5
- Afrobeats lyric form: researched=2 extracted=8 learned=7 rejected=1

## Proof artifacts

| # | Technique | Source | Proof | Measured check result |
|---|-----------|--------|-------|----------------------|
| 01 | Phonk slowed (TikTok/CapCut DSP variant) | https://slowedreverbmaker.net/blog/slowed-reverb-complete-guide | `01_phonk_slowed.wav` (fixture `01_fixture.wav`) | PASS — rendered in 1.38 s, 205,160 bytes; ffprobe 4.65 s = expected 4.00/0.86 s; low-band share 0.493 → 0.699 (need >×1.10); peak 0.890 (no clipping); audio changed (duration, low-band, RMS all moved) |
| 02 | Afrobeats lyric form (call-and-response hook, verse/pre-chorus/chorus/post-chorus/bridge/outro) | https://www.lyricdraft.com/writing-afrobeats-lyrics-guide-the-afrobeat-lyric-lab-for-catchy-cultural-hits/ and https://lyricvibeai.com/how-to-write-an-afrobeats-song/ | `02_afrobeats_lyrics.txt` ("Midnight Lagos", 63 lines) | PASS — all 13 structural checks: sections in order with the right line counts, verse lines 5–8 syllables, chorus call verbatim within and across the repeat, responses 2–4 words, repeat ad-libbed differently, post-chorus chant, intro/outro ad-libs filled. Outcomes journaled to the living-learning spine via `record_action` (7 journaled, all success) |
| 03 | Audius registry source (keyless discovery API) | https://bytetools.bytevancer.com/public-apis/music/audius-api and https://free-web-services.com/web-services/media/audio/audius-api.html | `proofs.json` → `audius_health` (no audio artifact — a source has none) | **REJECTED, honestly** — health probe `down`: the sandbox SSRF guard refuses the discovery host (resolves to CGNAT 198.18.245.175). The registry row exists (fetcher already wired, verified live 2026-12-10) but the source is NOT claimed learned from this cell; the health loop on the user's box is the confirmation (probe: `GET /v1/tracks/trending?app_name=nomorals`) |

## What "learned" means here, honestly

The learn run's 16 learned entries are not 16 new capabilities. The extractor
is mechanical — it takes headings as technique names — so several learned
entries are section headings whose bodies describe the same underlying
variant or form:

- Phonk area (9 learned): the distinct new capability is **one variant,
  `phonk-slowed`** (`varispeed factor=0.86, reverb wet=0.25 decay=2.0,
  eq low=5, normalize` — the slowedreverbmaker.net phonk setting:
  0.86x, 25% wet, 2.0 s decay, +5 dB bass). The other 8 entries map to
  the already-seeded `slowed + reverb` / `reverb` / `slowed` variants
  and verified through the same render path — they prove the mapping
  works, they are not new rows.
- Afrobeats area (7 learned): the distinct new capability is **one form,
  `afrobeats`** in `lyrics_write.py`. The other 6 entries are sections
  of the same two guides mapping to the same form; the 1 rejected entry
  ("Write short lines") has no runnable recipe and was refused rather
  than claimed.
- Audius area (0 learned, 5 rejected): every extracted technique maps
  to the Audius source row and every health probe failed the same way
  (SSRF guard, not the source). The row is in the registry; the
  *learning claim* is rejected until a box with real DNS confirms it.

## Exact reproducible spec per proof

- `01_phonk_slowed.wav` — `render_variant(fixture, "phonk-slowed")`,
  chain `varispeed factor=0.86, reverb wet=0.25 decay=2.0, eq low=5,
  normalize`; `spectrum_check` with `expect_duration_ratio=1/0.86`,
  `expect_low_up=True`.
- `02_afrobeats_lyrics.txt` — `render_lyric_form("Midnight Lagos",
  "Tester", form="afrobeats")`, graded by
  `check_lyric_form(text, form="afrobeats")`.
- Audius — `verify_music_skill({"kind": "music_source",
  "source_id": "audius"})`, i.e. `HealthProber` over the real
  `HttpClient` ping to
  `https://discoveryprovider.audius.co/v1/tracks/trending?app_name=nomorals&limit=1`.

## Surfaces

The learned variant is reachable through the existing play/variant path —
no new surface was needed: `music_variants` (list + render) lists and
renders `phonk-slowed`, and the typed path parses it —
`/play <song> phonk slowed` and `/play phonk <song>` both resolve to
`phonk-slowed` (a `VERSION_PHRASES` row was added; the two-word phrase
sits before the one-word `slowed` row so it is never misread as plain
slowed). The Audius row is visible to the source health loop and to
`by_id("audius")`; the search path already used the Audius fetcher.
The Afrobeats form is reachable through `lyrics_for(..., form="afrobeats")`
(form-shaped LLM prompt, deterministic form composition when the model
cannot write) and `render_lyric_form` / `check_lyric_form` directly.

## Notes

- Render times were measured on this VM (1.5 shared CPUs); the phonk
  render takes ~1–2.5 s for a 4 s fixture (pure-Python DSP).
- **No Claude Code comparison is claimed here.** No Claude Code run
  exists for these tasks, so none is faked.
- Research transport caveat: in this cell the spine's live web search and
  `web_extract` cannot reach the web directly (DNS resolves to CGNAT space
  the SSRF guard refuses; no search API keys are configured). The corpus in
  `research-sources.json` was transcribed from live `browser.search` results
  (headings + steps from the real articles), and every technique below the
  corpus went through the real learner pipeline — research, extract, map,
  verify-by-render/ping/grade. On a box with working spine transport the
  same areas should be re-run against live fetches; the mapping + verify
  code does not depend on the corpus.
- The Audius rejection is a property of this cell, not of Audius: the
  service was last checked working 2026-12-08 (free-web-services.com)
  and the repo's own fetcher was verified live 2026-12-10. Re-run
  `verify_music_skill` for the Audius source on the user's box; a probe
  reporting `up` flips the skill to learned with no code change.
