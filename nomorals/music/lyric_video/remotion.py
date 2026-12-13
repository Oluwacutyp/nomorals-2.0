"""Remotion backend — lyric video as a React composition.

Remotion renders React to MP4: the composition is
``nomorals/music/renderers/remotion/src/LyricVideo.tsx`` — a gradient
+ karaoke line driven by ``useCurrentFrame`` — and the pipeline
passes the song's words as ``--props`` and overrides
width/height/fps/frames per render.  Headless Chromium does the
frames; FFmpeg encodes.

Audio is muxed afterwards with ffmpeg (one explicit pass): the
component stays video-only, so the render never depends on
Remotion's static-file rules for where an audio file may live.

Requirements: Node 18+, FFmpeg, and a headless Chrome the CLI can
use — ``npm run browser`` (``npx remotion browser ensure``)
downloads one into the project's ``node_modules/.remotion`` once.
The pinned engine versions live in
:mod:`nomorals.music.lyric_video.config` and in the repo project's
``package.json``.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from .common import QUALITY_TIERS, JobContext, LyricScript, TimedWord
from .config import REMOTION_VERSION

#: The repo's Remotion project (composition + pinned engine).
PROJECT_DIR = Path(__file__).resolve().parent.parent / "renderers" \
    / "remotion"


def project_dir() -> str:
    return str(PROJECT_DIR)


def remotion_bin() -> str | None:
    """The Remotion CLI: the repo project's local install first,
    then anything on PATH.  None when it is not installed anywhere."""
    local = PROJECT_DIR / "node_modules" / ".bin" / "remotion"
    if local.is_file():
        return str(local)
    return shutil.which("remotion")


def _browser_present() -> bool:
    """True when Remotion's ensured headless Chrome is on disk."""
    base = PROJECT_DIR / "node_modules" / ".remotion"
    if not base.is_dir():
        return False
    return bool(list(base.rglob("chrome-headless-shell*")))


def available() -> tuple[bool, str]:
    """(True, '') when a render can run, else (False, the reason)."""
    if not shutil.which("node"):
        return False, ("node is not installed — the Remotion renderer "
                       "needs it (python/fast renderers don't)")
    if remotion_bin() is None:
        return False, (
            "Remotion is not installed — run `npm install` in "
            "nomorals/music/renderers/remotion "
            f"(pins remotion@{REMOTION_VERSION}), then "
            "`npm run browser` once to download headless Chrome")
    if not _browser_present():
        return False, (
            "Remotion has no browser yet — run `npm run browser` in "
            "nomorals/music/renderers/remotion once "
            "(`npx remotion browser ensure`)")
    return True, ""


def _lines(script: LyricScript, duration_s: float
           ) -> list[dict[str, object]]:
    """Group timed words into short lyric lines (props).

    At most 4 words and ~22 characters per line — the same safe-area
    sizing as the HyperFrames composition, so a long line never
    overflows the 9:16 frame at karaoke size.
    """
    lines: list[dict[str, object]] = []
    chunk: list[TimedWord] = []

    def _flush() -> None:
        if chunk:
            lines.append({"start": chunk[0].start, "end": chunk[-1].end,
                          "text": " ".join(c.text for c in chunk)})
            chunk.clear()

    for wd in script.words:
        text = " ".join([c.text for c in chunk] + [wd.text])
        if chunk and (len(chunk) >= 4 or len(text) > 22):
            _flush()
        chunk.append(wd)
    _flush()
    if not lines:
        lines = [{"start": 0.0, "end": duration_s,
                  "text": " ".join(script.lines)}]
    return lines


def props_for(job: JobContext, script: LyricScript, *,
              duration_s: float) -> dict[str, object]:
    """The ``--props`` JSON for this song."""
    from .lighting import LIGHTING_PALETTES
    from .typography import TYPOGRAPHY_PRESETS

    colors = LIGHTING_PALETTES.get(job.lighting,
                                   LIGHTING_PALETTES["neon"])
    spec = TYPOGRAPHY_PRESETS.get(job.typography,
                                  TYPOGRAPHY_PRESETS["karaoke"])
    return {
        "title": script.title,
        "artist": script.artist,
        "lines": _lines(script, duration_s),
        "bg": colors[0],
        "accent": colors[1],
        "active": str(spec["active"]),
    }


def render(job: JobContext, script: LyricScript, audio_path: str,
           out_path: str, *, duration_s: float,
           envelope: list[float] | None = None,
           beats: list[float] | None = None,
           timeout_s: float | None = None) -> str:
    """Render with Remotion, then mux the audio; returns ``out_path``.

    Video-only render first (the composition never sees the audio
    file), then one ffmpeg mux — the same shape as the Node
    renderer, so a Remotion failure is a render failure, never a
    silent video without sound.
    """
    ok, reason = available()
    if not ok:
        raise ValueError(reason)
    from ...media_edit.videos import ffmpeg_path

    w, h, fps, crf = QUALITY_TIERS[job.quality]
    n_frames = max(1, int(round(duration_s * fps)))
    out = Path(out_path)
    # Same staging rule as HyperFrames: next to the output when
    # that disk has room, else a scratch dir on the home disk
    # (Remotion also spills render temp files via TMPDIR).
    from .hyperframes import staging_dir

    tmpdir = Path(tempfile.mkdtemp(prefix="rem-lyric-",
                                   dir=staging_dir(str(out))))
    try:
        props_path = tmpdir / "props.json"
        props_path.write_text(
            json.dumps(props_for(job, script, duration_s=duration_s)),
            encoding="utf-8")
        video_only = tmpdir / "video-only.mp4"
        env = dict(os.environ)
        env.setdefault("TMPDIR", str(tmpdir))
        t0 = time.monotonic()
        proc = subprocess.run(
            [remotion_bin(), "render",
             str(PROJECT_DIR / "src" / "index.ts"), "LyricVideo",
             str(video_only),
             f"--props={props_path}",
             f"--width={w}", f"--height={h}", f"--fps={int(fps)}",
             f"--frames=0-{n_frames - 1}",
             f"--crf={crf}", "--log=error"],
            capture_output=True, text=True,
            timeout=timeout_s or max(900.0, duration_s * 30),
            env=env, cwd=str(PROJECT_DIR))
        if proc.returncode != 0 or not video_only.is_file():
            tail = ((proc.stdout or "") + (proc.stderr or ""))[-800:]
            raise ValueError(f"remotion render failed: {tail}")
        job.time("remotion-render", time.monotonic() - t0)
        t_mux = time.monotonic()
        mux = subprocess.run(
            [ffmpeg_path(), "-y", "-i", str(video_only),
             "-i", audio_path,
             "-map", "0:v", "-map", "1:a", "-c:v", "copy",
             "-c:a", "aac", "-shortest", str(out)],
            capture_output=True, text=True,
            timeout=max(300.0, duration_s * 10))
        if mux.returncode != 0 or not out.is_file():
            raise ValueError("remotion audio mux failed: "
                             + (mux.stderr or "")[-400:])
        job.time("remotion-mux", time.monotonic() - t_mux)
        return str(out)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
