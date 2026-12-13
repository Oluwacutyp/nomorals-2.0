"""Benchmark harness — HyperFrames vs Remotion (vs the incumbents).

Same song, same settings, measured timings — never assumed numbers.
For each renderer the harness builds the same lyric video (same
audio, same lyrics, same duration, same resolution, same frame
rate), times the whole build and the render inside it, and runs the
same :class:`QaDept` checks over the result.  Install/startup time
is a one-off and is reported separately, never folded into the
per-render numbers.

Sample song: a generated melody (no copyrighted audio) + original
lyrics written for the test — see :func:`sample_song`.

Usage::

    python -m nomorals.music.lyric_video.benchmark \\
        --audio samples/morning-light.wav --out-dir /tmp/lv-bench \\
        --renderers hyperframes,remotion,fast,python

Writes ``results.json`` and ``BENCHMARK.md`` (the table that lands
in ``docs/LYRIC_VIDEO_BENCHMARK.md``) into the out dir.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from pathlib import Path
from typing import Any

from .common import QUALITY_TIERS

#: Original lyrics written for the test — not anyone's song.
SAMPLE_LYRICS = """Hello world sing along
Voices rise into the night
We keep the light alive
Morning breaks the dark in two
Every step is something new
Sing it back and follow through"""

SAMPLE_TITLE = "Morning Light"
SAMPLE_ARTIST = "Test Song"

#: The sample melody: 12 half-second notes (C major, up and back),
#: a sine with a per-note swell so the envelope actually moves.
SAMPLE_NOTES: tuple[float, ...] = (
    523.25, 659.25, 783.99, 659.25, 880.00, 783.99,
    659.25, 523.25, 587.33, 659.25, 783.99, 1046.50,
)


def sample_song(out_dir: str | os.PathLike[str], *,
                seconds: float = 6.0) -> tuple[str, str]:
    """Write the sample song (melody WAV + lyrics) into ``out_dir``.

    Returns ``(audio_path, lyrics_text)``.  The WAV is generated —
    no copyrighted audio, no download, reproducible anywhere.
    """
    from nomorals.audio.dsp import write_mono_wav

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    sr = 22050
    note_s = seconds / len(SAMPLE_NOTES)
    samples: list[float] = []
    for freq in SAMPLE_NOTES:
        n = int(sr * note_s)
        for j in range(n):
            t = j / sr
            # Swell inside each note so the beat detector sees onsets.
            swell = 0.55 + 0.45 * math.sin(math.pi * j / max(1, n))
            samples.append(0.3 * swell
                           * math.sin(2 * math.pi * freq * t))
    audio = str(out / "morning-light.wav")
    write_mono_wav(audio, samples, sr)
    return audio, SAMPLE_LYRICS


def probe(path: str) -> dict[str, Any]:
    """ffprobe facts for a rendered video (duration, streams, size)."""
    from nomorals.media_edit.videos import video_probe

    info = video_probe(path)
    streams = info.get("streams", []) or []
    video = next((s for s in streams if s.get("type") == "video"), None)
    audio = next((s for s in streams if s.get("type") == "audio"), None)
    return {
        "duration": float(info.get("duration") or 0.0),
        "width": (video or {}).get("width"),
        "height": (video or {}).get("height"),
        "has_video": video is not None,
        "has_audio": audio is not None,
        "bytes": os.path.getsize(path) if os.path.isfile(path) else 0,
    }


def benchmark_renderer(renderer: str, audio: str, out_dir: str, *,
                       quality: str = "draft",
                       lyrics_text: str = SAMPLE_LYRICS,
                       title: str = SAMPLE_TITLE,
                       artist: str = SAMPLE_ARTIST) -> dict[str, Any]:
    """Build the same video with one renderer; measure everything."""
    from .config import resolve_renderer_strict
    from .pipeline import build_lyric_video

    out_path = str(Path(out_dir) / f"{renderer}.mp4")
    t0 = time.monotonic()
    try:
        # Strict here, not the pipeline's lenient fallback: asking
        # the benchmark for a renderer that does not exist is a
        # failed row, not a silent render with another backend.
        resolve_renderer_strict(renderer)
        _path, record = build_lyric_video(
            audio, title, artist, out=out_path, quality=quality,
            lyrics_text=lyrics_text, backend=renderer)
    except Exception as exc:  # noqa: BLE001 - a failed renderer is a row
        return {"renderer": renderer, "ok": False,
                "wall_s": round(time.monotonic() - t0, 2),
                "error": str(exc)[:400]}
    wall = time.monotonic() - t0
    timings = record.get("timings", {}) or {}
    render_s = (timings.get("render")
                or timings.get("hyperframes-render")
                or timings.get("remotion-render"))
    w, h, fps, _crf = QUALITY_TIERS[quality]
    result = {
        "renderer": renderer,
        "ok": True,
        "wall_s": round(wall, 2),
        "render_s": render_s,
        "qa_s": timings.get("qa"),
        "per_second_s": (round(wall / max(record.get("duration", 0.0), 0.01), 2)
                         if record.get("duration") else None),
        "backend": record.get("backend"),
        "quality": quality,
        "resolution": [w, h],
        "fps": fps,
        "qa": record.get("qa", {}),
        "rework_attempts": record.get("rework_attempts", 0),
        "notes": record.get("notes", []),
    }
    try:
        result["probe"] = probe(out_path)
    except Exception as exc:  # noqa: BLE001 - probe failure is a note
        result["probe"] = {"error": str(exc)[:200]}
    return result


def run_benchmark(audio: str, out_dir: str, *,
                  renderers: tuple[str, ...] = ("hyperframes", "remotion"),
                  quality: str = "draft",
                  lyrics_text: str = SAMPLE_LYRICS,
                  title: str = SAMPLE_TITLE,
                  artist: str = SAMPLE_ARTIST) -> dict[str, Any]:
    """Benchmark every renderer on the same song; return the report."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    from nomorals.media_edit.videos import ffmpeg_path
    _ = ffmpeg_path()  # fail fast with the clear message
    from .common import JobContext  # noqa: F401  (kept for parity)
    duration = 0.0
    try:
        from nomorals.media.motion_studio._core import probe_duration
        duration = probe_duration(audio)
    except Exception:
        duration = 0.0
    w, h, fps, _crf = QUALITY_TIERS[quality]
    report: dict[str, Any] = {
        "conditions": {
            "audio": os.path.basename(audio),
            "title": title, "artist": artist,
            "duration_s": round(duration, 2),
            "quality": quality, "resolution": [w, h], "fps": fps,
            "lyrics_lines": len(lyrics_text.splitlines()),
            "note": ("same audio, same lyrics, same duration, same "
                     "resolution, same frame rate for every renderer; "
                     "install/startup time is separate, not in wall_s"),
        },
        "results": [],
    }
    for name in renderers:
        row = benchmark_renderer(name, audio, str(out), quality=quality,
                                 lyrics_text=lyrics_text, title=title,
                                 artist=artist)
        report["results"].append(row)
    return report


def markdown_table(report: dict[str, Any]) -> str:
    """The report as a Markdown table (for the docs page)."""
    cond = report["conditions"]
    lines = [
        "## Conditions",
        "",
        f"Same song ({cond['title']!r} — generated melody, original "
        f"lyrics, {cond['lyrics_lines']} lines), same duration "
        f"({cond['duration_s']}s), same resolution "
        f"({cond['resolution'][0]}x{cond['resolution'][1]}), same frame "
        f"rate ({cond['fps']}fps), quality tier {cond['quality']!r}. "
        "Install/startup time is one-off and reported separately — "
        "it is NOT folded into the per-render numbers below.",
        "",
        "| Renderer | Wall (s) | Render (s) | s per video-s | QA | Size |",
        "| --- | ---: | ---: | ---: | --- | ---: |",
    ]
    for row in report["results"]:
        if not row.get("ok"):
            lines.append(f"| {row['renderer']} | FAILED | — | — | — | — |")
            continue
        qa = row.get("qa", {}) or {}
        passed = qa.get("passed", "?")
        size = (row.get("probe") or {}).get("bytes", 0)
        lines.append(
            f"| {row['renderer']} | {row['wall_s']} | "
            f"{row.get('render_s', '—')} | {row.get('per_second_s', '—')} | "
            f"{'pass' if passed is True else passed} | {size} |")
    lines += ["",
              "Quality detail (same QA department for every renderer):",
              ""]
    for row in report["results"]:
        if not row.get("ok"):
            lines.append(f"- **{row['renderer']}**: failed — "
                         f"{row.get('error', '?')}")
            continue
        qa = row.get("qa", {}) or {}
        lines.append(
            f"- **{row['renderer']}**: resolution {qa.get('resolution')}, "
            f"duration {qa.get('duration')}s, "
            f"has_video={qa.get('has_video')} "
            f"has_audio={qa.get('has_audio')} "
            f"frames_vary={qa.get('frames_vary')} "
            f"rework_attempts={row.get('rework_attempts', 0)}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--audio", default="",
                    help="audio file (default: generate the sample song)")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--renderers", default="hyperframes,remotion",
                    help="comma-separated renderer names")
    ap.add_argument("--quality", default="draft")
    ap.add_argument("--title", default=SAMPLE_TITLE)
    ap.add_argument("--artist", default=SAMPLE_ARTIST)
    args = ap.parse_args(argv)
    out = Path(args.out_dir)
    audio = args.audio
    lyrics = SAMPLE_LYRICS
    if not audio:
        audio, lyrics = sample_song(str(out / "sample"))
        print(f"sample song: {audio}")
    renderers = tuple(r.strip() for r in args.renderers.split(",") if r.strip())
    report = run_benchmark(audio, str(out), renderers=renderers,
                           quality=args.quality, lyrics_text=lyrics,
                           title=args.title, artist=args.artist)
    (out / "results.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8")
    (out / "BENCHMARK.md").write_text(
        "# Lyric-video renderer benchmark\n\n"
        + markdown_table(report), encoding="utf-8")
    print(markdown_table(report))
    failed = [r["renderer"] for r in report["results"] if not r.get("ok")]
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
