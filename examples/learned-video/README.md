# Learned video techniques — proof renders (slice B)

Every technique below was **researched from a live source, implemented as a real
edit-engine effect/template, and proven by a real render** that passes the same QA
gate the learner uses (`RenderReport.self_review` + `frames_vary`): file exists,
H.264, 640x360 @ 24fps, duration within ±0.5 s of the computed expectation, frames
actually vary. A technique with no passing render is NOT learned — the learner
records it rejected (see `learn-run-report.json`: 43 learned, 26 rejected).

Fixture: `testsrc2` 640x360 @ 24fps, 3.0 s (green fixture: a red box drifting over
solid green, for the keying effects). Reproduce every render with:

```
python3 examples/learned-video/make_proofs.py
```

The script exits non-zero if any proof fails QA. `proofs.json` is the
machine-readable evidence (render seconds, bytes, resolution, QA checks).

## The learn run

`run_learn_pass.py` fed the transcribed research corpus (`research-sources.json`)
through the real `UniversalLearner` pipeline (spine + `verify_video_skill`) into a
standalone registry (`learn-registry.db`). Per-area results:

- CapCut auto captions: researched=3 extracted=15 learned=9 rejected=6
- CapCut speed ramps: researched=2 extracted=12 learned=9 rejected=3
- TikTok green screen: researched=2 extracted=6 learned=6 rejected=0
- TikTok retro filters: researched=3 extracted=12 learned=9 rejected=3
- CapCut beat sync: researched=2 extracted=14 learned=8 rejected=6
- CapCut edit templates: researched=2 extracted=10 learned=2 rejected=8

Rejected entries are honest rejects: headings/advice with no runnable video recipe
(e.g. "Choose a readable style", "Lay down the song and mark the beats") — the
verifier refuses them without a render rather than claiming them learned.

## Proof renders

| # | Technique (census §) | Source | Render | Render time | Result |
|---|----------------------|--------|--------|-------------|--------|
| 01 | CapCut auto-caption pop (census 1) | https://www.vidpal.ai/blog/how-to-make-hormozi-style-captions-2026 | `01_caption_pop.mp4` | 1.02 s | PASS — 640x360 @24.0fps, 3.0s (expected 3.0s); exists:ok, ffprobe:ok, codec:ok, dimensions:ok, fps:ok, duration:ok, frame_count:ok; 3/3 sampled frames distinct |
| 02 | CapCut auto-caption bounce (census 1) | https://www.tykytok.com/posts/how-to-style-your-captions-to-match-the-viral-kinetic-typography-look/ | `02_caption_bounce.mp4` | 1.58 s | PASS — 640x360 @24.0fps, 3.0s (expected 3.0s); exists:ok, ffprobe:ok, codec:ok, dimensions:ok, fps:ok, duration:ok, frame_count:ok; 3/3 sampled frames distinct |
| 03 | Eased speed ramp (slow 0.4x on the beat, fast 2.0x between) (census 2) | https://inkroy.com/learn/how-to-make-a-velocity-edit-in-capcut | `03_speed_ramp_eased.mp4` | 1.49 s | PASS — 640x360 @24.0fps, 3.46s (expected 3.36s); exists:ok, ffprobe:ok, codec:ok, dimensions:ok, fps:ok, duration:ok, frame_count:ok; 3/3 sampled frames distinct |
| 04 | Freeze frame (0.8s hold) (census 2) | https://inkroy.com/learn/how-to-make-a-velocity-edit-in-capcut | `04_freeze_frame.mp4` | 0.8 s | PASS — 640x360 @24.0fps, 3.83s (expected 3.8s); exists:ok, ffprobe:ok, codec:ok, dimensions:ok, fps:ok, duration:ok, frame_count:ok; 3/3 sampled frames distinct |
| 05 | TikTok green screen (census 3) | https://removebg.ltd/blog/tiktok-green-screen-effect/ | `05_green_screen.mp4` | 2.39 s | PASS — 640x360 @24.0fps, 3.0s (expected 3.0s); exists:ok, ffprobe:ok, codec:ok, dimensions:ok, fps:ok, duration:ok, frame_count:ok; 3/3 sampled frames distinct |
| 06 | TikTok green screen + background blur (census 3) | https://removebg.ltd/blog/tiktok-green-screen-effect/ | `06_background_blur.mp4` | 3.51 s | PASS — 640x360 @24.0fps, 3.08s (expected 3.0s); exists:ok, ffprobe:ok, codec:ok, dimensions:ok, fps:ok, duration:ok, frame_count:ok; 3/3 sampled frames distinct |
| 07 | VHS tracking / retro look (census 4) | https://edit.trysometh.ing/techniques/vfx-vhs-tracking | `07_vhs.mp4` | 15.69 s | PASS — 640x360 @24.0fps, 3.0s (expected 3.0s); exists:ok, ffprobe:ok, codec:ok, dimensions:ok, fps:ok, duration:ok, frame_count:ok; 3/3 sampled frames distinct |
| 08 | Pixelate (retro 8-bit) (census 4) | https://www.tutorialpedia.org/blog/ffmpeg-scale-video-without-filtering/ | `08_pixelate.mp4` | 0.78 s | PASS — 640x360 @24.0fps, 3.0s (expected 3.0s); exists:ok, ffprobe:ok, codec:ok, dimensions:ok, fps:ok, duration:ok, frame_count:ok; 3/3 sampled frames distinct |
| 09 | Edge glow (glitch pack) (census 4) | https://edit.trysometh.ing/techniques/vfx-vhs-tracking | `09_edge_glow.mp4` | 3.9 s | PASS — 640x360 @24.0fps, 3.0s (expected 3.0s); exists:ok, ffprobe:ok, codec:ok, dimensions:ok, fps:ok, duration:ok, frame_count:ok; 3/3 sampled frames distinct |
| 10 | Posterize (retro flat colour) (census 4) | https://edit.trysometh.ing/techniques/vfx-vhs-tracking | `10_posterize.mp4` | 6.3 s | PASS — 640x360 @24.0fps, 3.0s (expected 3.0s); exists:ok, ffprobe:ok, codec:ok, dimensions:ok, fps:ok, duration:ok, frame_count:ok; 3/3 sampled frames distinct |
| 11 | Hue cycle (retro rainbow) (census 4) | https://edit.trysometh.ing/techniques/vfx-vhs-tracking | `11_hue_cycle.mp4` | 1.28 s | PASS — 640x360 @24.0fps, 3.0s (expected 3.0s); exists:ok, ffprobe:ok, codec:ok, dimensions:ok, fps:ok, duration:ok, frame_count:ok; 3/3 sampled frames distinct |
| 12 | Beat-sync auto-cut + drop flash (census 5) | https://editlogic.io/how-to-automatically-sync-video-clips-to-a-music-beat-in-capcut/ | `12_beat_sync_cut.mp4` | 2.79 s | PASS — 640x360 @24.0fps, 2.0s (expected 2.0s); exists:ok, ffprobe:ok, codec:ok, dimensions:ok, fps:ok, duration:ok, frame_count:ok; 3/3 sampled frames distinct |
| 13 | Drop flash on the beat (census 5) | https://editlogic.io/how-to-automatically-sync-video-clips-to-a-music-beat-in-capcut/ | `13_drop_flash.mp4` | 1.0 s | PASS — 640x360 @24.0fps, 3.0s (expected 3.0s); exists:ok, ffprobe:ok, codec:ok, dimensions:ok, fps:ok, duration:ok, frame_count:ok; 3/3 sampled frames distinct |
| 14 | Edit template: velocity_edit (census 6) | https://capsapk.com/capcut-velocity-template/ | `14_template_velocity.mp4` | 2.0 s | PASS — 640x360 @24.0fps, 3.21s (expected 3.15s); exists:ok, ffprobe:ok, codec:ok, dimensions:ok, fps:ok, duration:ok, frame_count:ok; 3/3 sampled frames distinct |
| 15 | Edit template: photo_dump (census 6) | https://capsapk.com/capcut-velocity-template/ | `15_template_photo_dump.mp4` | 5.47 s | PASS — 640x360 @24.0fps, 3.0s (expected 3.0s); exists:ok, ffprobe:ok, codec:ok, dimensions:ok, fps:ok, duration:ok, frame_count:ok; 3/3 sampled frames distinct |
| 16 | Edit template: lyric_video (census 6) | https://capsapk.com/capcut-velocity-template/ | `16_template_lyric.mp4` | 1.21 s | PASS — 640x360 @24.0fps, 3.0s (expected 3.0s); exists:ok, ffprobe:ok, codec:ok, dimensions:ok, fps:ok, duration:ok, frame_count:ok; 3/3 sampled frames distinct |
| 17 | Edit template: amv (census 6) | https://capsapk.com/capcut-velocity-template/ | `17_template_amv.mp4` | 1.36 s | PASS — 640x360 @24.0fps, 1.92s (expected 2.0s); exists:ok, ffprobe:ok, codec:ok, dimensions:ok, fps:ok, duration:ok, frame_count:ok; 3/3 sampled frames distinct |

## Exact reproducible spec per render

- `01_caption_pop.mp4` — apply_effect(fixture, 'caption_pop', words=FIXTURE_WORDS (Watch/this/pop/now, 0.5s each), style='hormozi', animate='pop')
- `02_caption_bounce.mp4` — apply_effect(fixture, 'caption_pop', words=FIXTURE_WORDS, style='beast-bounce', animate='bounce')
- `03_speed_ramp_eased.mp4` — apply_effect(fixture, 'velocity_ramp', ramps=[(0, 0.5, 1.0), (0.5, 2.0, 1.0, 0.4, 'smooth'), (2.0, 3.0, 2.0)])
- `04_freeze_frame.mp4` — apply_effect(fixture, 'freeze_frame', time=1.0, duration=0.8)
- `05_green_screen.mp4` — apply_effect(green_fixture, 'green_screen', color='#00ff00', background='#232946')
- `06_background_blur.mp4` — apply_effect(green_fixture, 'background_blur', color='#00ff00', radius=8)
- `07_vhs.mp4` — apply_effect(fixture, 'vhs', tracking=0.6, noise=12)
- `08_pixelate.mp4` — apply_effect(fixture, 'pixelate', size=12)
- `09_edge_glow.mp4` — apply_effect(fixture, 'edge_glow', low=0.1, high=0.4)
- `10_posterize.mp4` — apply_effect(fixture, 'posterize', levels=4)
- `11_hue_cycle.mp4` — apply_effect(fixture, 'hue_cycle', period=3.0)
- `12_beat_sync_cut.mp4` — beat_sync_cut([fixture, fixture], beats=[0.5, 1.0, 1.5, 2.0, 2.5], drop_flash=True)
- `13_drop_flash.mp4` — apply_effect(fixture, 'drop_flash', beats=[0.5, 1.0, 1.5, 2.0, 2.5], level=0.6)
- `14_template_velocity.mp4` — apply_template('velocity_edit', 3 clip(s), beats=[0.5, 1.0, 1.5, 2.0, 2.5])
- `15_template_photo_dump.mp4` — apply_template('photo_dump', 3 clip(s), beats=[0.5, 1.0, 1.5, 2.0, 2.5])
- `16_template_lyric.mp4` — apply_template('lyric_video', 1 clip(s), beats=[0.5, 1.0, 1.5, 2.0, 2.5])
- `17_template_amv.mp4` — apply_template('amv', 2 clip(s), beats=[0.5, 1.0, 1.5, 2.0, 2.5])

## Notes

- `12_beat_sync_cut.flash.mp4` is the intermediate flash pass `beat_sync_cut` writes
  next to its output; the proof is `12_beat_sync_cut.mp4`.
- Render times were measured on this VM (1.5 shared CPUs) with ffmpeg 8.1.2; the
  VHS `geq` chain is the slowest (15.7 s for 3 s of 640x360).
- **No Claude Code comparison is claimed here.** No Claude Code run exists for these
  tasks, so none is faked. What is recorded for each render — render time,
  resolution, QA checks passed, exact spec — is the measured evidence a comparison
  needs (rendered quality, speed, editability/reproducibility).
- Research transport caveat: in this cell the spine's live web search and
  `web_extract` cannot reach the web directly (DNS resolves to CGNAT space the
  SSRF guard refuses; no search API keys are configured). The corpus in
  `research-sources.json` was transcribed from live `browser.search` results
  (headings + steps from the real articles), and every technique below the corpus
  went through the real learner pipeline — research, extract, map, verify-by-render.
  On a box with working spine transport the same areas should be re-run against
  live fetches; the mapping + verify code does not depend on the corpus.
