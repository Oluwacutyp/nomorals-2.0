# Lyric-video samples

Everything here is generated or written for the test — no
copyrighted audio, no one else's lyrics.

- `morning-light.wav` — a 6s generated melody (12 half-second
  notes, C major, sine with a per-note swell so the beat detector
  sees onsets). Made by
  `nomorals.music.lyric_video.benchmark.sample_song`.
- `morning-light.txt` — the original lyrics for the test
  ("Morning Light"), written for this sample.
- `<renderer>.mp4` (`hyperframes`, `remotion`, `fast`, `python`) —
  renders of the same song by each renderer (draft tier, 540x960 @
  15fps), produced by the benchmark
  (`python -m nomorals.music.lyric_video.benchmark`). Each passes
  the same QA department (resolution, sync, typography, lighting,
  size). The pipeline default stays `auto` (fast path for simple
  videos, python otherwise — see `docs/LYRIC_VIDEO_BENCHMARK.md`
  for the measured comparison); the HyperFrames and Remotion
  samples are the selectable alternatives. The HyperFrames sample
  was re-rendered 2026-12-13 from the fixed 70% safe-zone layout
  (200,642 bytes; `hyperframes check` on it: 0 errors, 12 warnings
  — see the benchmark doc for the breakdown) and its frames were
  inspected by eye: title and lyric lines render and change on
  time.

Try it:

```bash
nm music lyric-video nomorals/music/lyric_video/samples/morning-light.wav "Morning Light" \
  --quality draft --backend hyperframes
# or: remotion | fast | python | node
```
