# HyperFrames renderer (lyric video)

HyperFrames (HeyGen, Apache-2.0) renders an HTML composition to MP4
with headless Chromium + FFmpeg. This directory is the lyric-video
project: the pinned CLI, the sample composition, and the framework's
house rules (`AGENTS.md` — read it before editing a composition).

## First run on a box

```bash
cd nomorals/music/renderers/hyperframes
npm install            # pins hyperframes@0.10.41 (lockfile committed)
npx hyperframes browser ensure   # downloads headless Chrome once
```

Notes from the first install on this VM:

- The CLI refuses a group-writable cache dir: if `browser ensure`
  complains about `~/.cache` or `$HOME`, run `chmod go-w ~/.cache`
  (and `chmod go-w ~` if it names the home dir) — owner access is
  unaffected.
- `/tmp` on small tmpfs boxes is refused for lack of disk. The
  pipeline stages every render in a temp dir next to the output
  file instead, so renders work there too.

## Try it

```bash
npm run check     # lint + runtime + layout + motion (before rendering)
npm run render    # renders the sample composition (Morning Light)
```

The sample composition reads its audio from
`../../lyric_video/samples/morning-light.wav`. The pipeline
(`nomorals/music/lyric_video/hyperframes.py`) generates a fresh
composition per song — same shape, the song's own words — stages it
in a temp project with a copy of the audio, runs `check`, then
`render`.

## The composition contract (from the scaffold's AGENTS.md)

- Root: `data-composition-id`, `data-start="0"`,
  `data-duration`, `data-width`, `data-height`.
- Every timed element: `data-start` + `data-duration`, `class="clip"`.
- One paused root timeline on `window.__timelines[id]`. Ours is a
  small hand-written seek function, not GSAP from a CDN — the page
  is self-contained and renders identically offline.
- Music rides on a separate `<audio>` element; the render muxes it.
- Deterministic only: no `Date.now()`, no `Math.random()`, no
  network fetches.
