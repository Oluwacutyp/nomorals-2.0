# Remotion renderer (lyric video)

Remotion renders React compositions to MP4 with headless Chromium +
FFmpeg. This directory is the lyric-video project: the pinned engine
(Remotion 4.0.549 + React 19), the composition
(`src/LyricVideo.tsx`), and the sample props.

## First run on a box

```bash
cd nomorals/music/renderers/remotion
npm install            # pins remotion@4.0.549 (lockfile committed)
npm run browser        # `npx remotion browser ensure` — downloads
                       # headless Chrome into node_modules/.remotion
```

## Try it

```bash
npx remotion render src/index.ts LyricVideo sample.mp4
```

That renders the sample composition (Morning Light, 6s, 540x960 @
15fps, video-only). The pipeline
(`nomorals/music/lyric_video/remotion.py`) passes the song's words
as `--props` and overrides `--width` / `--height` / `--fps` /
`--frames` per render, then muxes the audio with ffmpeg — the
component stays video-only, so a render never depends on Remotion's
static-file rules for where an audio file may live.

## The composition

`LyricVideo` draws one frame at a time from `useCurrentFrame` —
no timers, no `requestAnimationFrame`, no state outside the frame.
Props: `title`, `artist`, `lines` (`{start, end, text}`), `bg`,
`accent`, `active`. Each line fades in over 5 frames at its start.
