# Lyric-video renderer benchmark — HyperFrames vs Remotion

Measured, not assumed. Same song, same settings, same QA department
for every renderer. The harness is
`nomorals/music/lyric_video/benchmark.py`:

```bash
python -m nomorals.music.lyric_video.benchmark \
  --audio nomorals/music/lyric_video/samples/morning-light.wav \
  --out-dir /tmp/lv-bench \
  --renderers hyperframes,remotion,fast,python --quality draft
```

## Conditions

- Song: "Morning Light" — a generated 6s melody (12 half-second
  notes, C major) + original lyrics written for the test (6 lines,
  31 words). No copyrighted audio, no one else's lyrics. The files
  live in `nomorals/music/lyric_video/samples/`.
- Same duration (6.0s), same resolution (540x960), same frame rate
  (15fps), quality tier `draft`, for every renderer.
- Machine: this Linux VM (1.5 shared CPUs, 6 GB RAM), Node v24.22.1,
  FFmpeg 8.1.2, headless Chromium (HyperFrames' own shell
  158.0.8127.107; Remotion's shell 158.0.8127.2).
- `wall_s` is the whole `build_lyric_video` call (render + QA);
  `render_s` is the render inside it. Install/startup time is
  one-off and is NOT folded into these numbers — see below.

## One-off install / startup (measured, separate)

| Step | Measured |
| --- | ---: |
| HyperFrames `npm install` (repo project) | 15s warm cache (31s cold) |
| HyperFrames `browser ensure` (Chrome headless shell download) | ~60s |
| Remotion `npm install` (repo project) | 34s warm cache (~84s cold) |
| Remotion `browser ensure` (Chrome headless shell download) | ~61s |

First run on a fresh box also needs `chmod go-w ~/.cache` (and
`chmod go-w ~` if named) — the HyperFrames CLI refuses a
group-writable cache dir — and a disk with room: the CLI refuses
small disks outright, and `/tmp` on tmpfs boxes (512 MB here) is
refused. The pipeline stages renders on a disk with room and moves
the finished file to the output path (see
`nomorals/music/lyric_video/hyperframes.py:staging_dir`).

## Results — run 1 (clean, nothing else running)

| Renderer | Wall (s) | Render (s) | s per video-s | QA | Size (bytes) |
| --- | ---: | ---: | ---: | --- | ---: |
| hyperframes | 36.48 | 35.45 | 6.08 | pass | 204,348 |
| remotion | 23.40 | 22.21 | 3.90 | pass | 103,108 |
| fast | 1.71 | 0.85 | 0.28 | pass | 76,298 |
| python | 5.20 | 3.99 | 0.87 | pass | 201,639 |

Quality detail (same QA department for every renderer): resolution
(540, 960), duration 6.0s, has_video=True, has_audio=True,
frames_vary=True, rework_attempts=0 — all four pass every check.

## Repeat runs — the browser renderers are load-sensitive

| Run | hyperframes wall | remotion wall | fast wall | python wall |
| --- | ---: | ---: | ---: | ---: |
| 1 (clean) | 36.48 | 23.40 | 1.71 | 5.20 |
| 2 (pytest running in parallel) | 81.83 | 38.85 | 1.64 | 4.73 |
| 3 (check debugging in parallel; HF+Rem only) | 189.99 | 80.66 | — | — |

All runs pass QA, and the outputs are byte-identical across runs
(hyperframes 204,348; remotion 103,108; fast 76,298; python
201,639) — the renders are deterministic. What moves with load is
the wall time of the Chromium renderers (2–5x under contention on
1.5 shared CPUs); fast/python barely move. Treat the run-1 numbers
as the clean comparison and the later runs as the contention range.

## HyperFrames check gate (what it said about the sample)

`hyperframes check` runs before every HyperFrames render. Errors
fail the render; warnings are counted, named, and carried on the
job notes. On the sample composition at benchmark time: 0 errors,
18 warnings — 8× `line_unread`, 9× `outside_safe_zone`, 1×
`timeline_track_too_dense`. After the benchmark runs the layout
was fixed in two steps (measured, not assumed): narrowing the
title box to 70% removed 1 of the 9 safe-zone warnings, which
showed the other 8 were the lyric lines themselves, not the
title; narrowing the lyric boxes to 70% as well and fitting the
font at 0.70em/glyph removed 5 more. The committed sample render
(re-rendered 2026-12-13 from the fixed layout, 200,642 bytes,
QA pass, frames inspected: title and lyric lines render and
change on time) now reports 0 errors, 12 warnings —

- 8× `line_unread` (craft): each lyric line shows ~0.7s, under the
  check's 0.5s + 0.3s/word floor. The 6s sample packs 31 words
  into 6 seconds — denser than the check's reading-speed model
  assumes. A normal song (2–3 words/sec) clears this; the sample
  keeps its density deliberately so the benchmark measures a hard
  case, not an easy one.
- 3× `outside_safe_zone` (layout): the 3 widest lyric lines
  ("Hello world sing along", "something new Sing it", "back and
  follow through") against TikTok's right safe edge. The lines sit
  centred well inside the frame at draft (the lyric font is
  height-capped at 23px); the check's TikTok zone is conservative
  and these stay warnings, not errors. Further narrowing would
  shrink the type for every song to satisfy one platform's rail.
- 1× `timeline_track_too_dense` (lint): 9 timed elements (7 lyric
  lines + title + audio). Inherent to a lyric video — the
  framework's own fix is sub-compositions, overkill for a line list.

## Default renderer choice

**`auto` stays the default** (fast path for simple videos, python
otherwise): at identical QA passes it is 5–20x quicker than the
browser renderers, and its wall time barely moves under load. The
browser renderers do not win on speed or on quality for this scene
— they win on authoring:

- **HyperFrames** — the video is an HTML page (edit it in any
  editor, preview it in any browser), with a real check gate
  (lint + layout + motion + contrast) before every render.
- **Remotion** — the video is a React composition (props-driven,
  Studio preview, the video-as-code idiom).

Both stay selectable: `backend=hyperframes|remotion` on the
`music_lyric_video` tool, `nm music lyric-video … --backend …`, or
`NM_LYRIC_VIDEO_RENDERER=hyperframes|remotion` for the `auto`
default. The alternative is always one flag away — the default is
a speed choice, not a lock-in.

## Reproduce

```bash
# the benchmark (needs both Node projects installed + browsers ensured)
cd nomorals/music/renderers/hyperframes && npm install && npx hyperframes browser ensure
cd ../remotion && npm install && npm run browser
cd ../../.. && python -m nomorals.music.lyric_video.benchmark \
  --audio nomorals/music/lyric_video/samples/morning-light.wav \
  --out-dir /tmp/lv-bench --renderers hyperframes,remotion,fast,python
```
