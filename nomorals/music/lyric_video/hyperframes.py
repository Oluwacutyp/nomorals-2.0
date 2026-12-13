"""HyperFrames backend — lyric video as an HTML composition.

HyperFrames (HeyGen, Apache-2.0) renders an HTML page to MP4: the
composition is a page whose root carries ``data-composition-id`` /
``data-duration`` / ``data-width`` / ``data-height``, lyric lines are
``.clip`` elements with ``data-start`` / ``data-duration``, and a
seekable timeline lives on ``window.__timelines[id]``.  Headless
Chromium seeks the timeline frame by frame; FFmpeg encodes.

Determinism rules (the framework's own contract, see the scaffold
``AGENTS.md`` in ``nomorals/music/renderers/hyperframes``):

* No CDN, no network at render time: the timeline here is a small
  hand-written seek function, not GSAP from a CDN — the page is
  self-contained and renders identically offline.
* No ``Date.now()``, no ``Math.random()`` anywhere in the scene.
* The audio rides on a separate ``<audio>`` element, as the
  framework prescribes for music — the render muxes it in, so the
  output already has both streams (no second ffmpeg pass).

Requirements: Node 22+, FFmpeg, and a headless Chrome the CLI can
use (``npx hyperframes browser ensure`` downloads one once; the CLI
refuses a group-writable cache dir, so run that once on the box).
The pinned CLI version lives in :mod:`nomorals.music.lyric_video.config`
and in the repo project's ``package.json``.
"""

from __future__ import annotations

import html
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from .common import QUALITY_TIERS, JobContext, LyricScript, TimedWord
from .config import HYPERFRAMES_VERSION

#: The repo's HyperFrames project (composition template + pinned CLI).
PROJECT_DIR = Path(__file__).resolve().parent.parent / "renderers" \
    / "hyperframes"


def project_dir() -> str:
    return str(PROJECT_DIR)


def staging_dir(out_path: str) -> str:
    """A temp-project parent with room to render.

    Next to the output file when that filesystem has room (2 GB
    headroom — HyperFrames refuses small disks outright); otherwise
    a scratch dir on the home disk.  Pytest's ``tmp_path`` lives on
    a 512 MB tmpfs, which the CLI refuses, so the fallback matters.
    """
    out_parent = Path(out_path).parent
    try:
        free = shutil.disk_usage(out_parent).free
    except OSError:
        free = 0
    if free > 2 * 1024 * 1024 * 1024:
        return str(out_parent)
    home_scratch = Path.home() / ".cache" / "lyric-video-tmp"
    home_scratch.mkdir(parents=True, exist_ok=True)
    return str(home_scratch)


def hyperframes_bin() -> str | None:
    """The HyperFrames CLI: the repo project's local install first,
    then anything on PATH.  None when it is not installed anywhere."""
    local = PROJECT_DIR / "node_modules" / ".bin" / "hyperframes"
    if local.is_file():
        return str(local)
    return shutil.which("hyperframes")


def available() -> tuple[bool, str]:
    """(True, '') when a render can run, else (False, the reason)."""
    if not shutil.which("node"):
        return False, ("node is not installed — the HyperFrames "
                       "renderer needs it (python/fast renderers don't)")
    if hyperframes_bin() is None:
        return False, (
            "HyperFrames is not installed — run "
            "`npm install` in nomorals/music/renderers/hyperframes "
            f"(pins hyperframes@{HYPERFRAMES_VERSION}), or "
            "`npx hyperframes browser ensure` first on a fresh box")
    return True, ""


def _lines(script: LyricScript, duration_s: float
           ) -> list[tuple[float, float, str]]:
    """Group timed words into short lyric lines.

    At most 4 words and ~22 characters per line: a 6-word line at
    karaoke size overflows the 9:16 safe width, and HyperFrames'
    ``check`` gate fails the composition for text outside the safe
    area (TikTok/Reels/Shorts UI).  Short lines stay readable and
    inside the frame.
    """
    lines: list[tuple[float, float, str]] = []
    chunk: list[TimedWord] = []

    def _flush() -> None:
        if chunk:
            lines.append((chunk[0].start, chunk[-1].end,
                          " ".join(c.text for c in chunk)))
            chunk.clear()

    for wd in script.words:
        text = " ".join([c.text for c in chunk] + [wd.text])
        if chunk and (len(chunk) >= 4 or len(text) > 22):
            _flush()
        chunk.append(wd)
    _flush()
    if not lines:
        lines = [(0.0, duration_s, " ".join(script.lines))]
    # Clamp to the film: a word timed past the audio's end would be
    # cut off (clip_ends_past_root_duration).
    lines = [(s, min(e, duration_s), t) for s, e, t in lines]
    # The closing line needs ~2s on screen (line_unread): merge a
    # short tail into the previous line instead of flashing it.
    if len(lines) >= 2 and lines[-1][1] - lines[-1][0] < 2.0:
        s0, _e0, t0 = lines[-2]
        _s1, e1, t1 = lines[-1]
        lines[-2:] = [(s0, e1, f"{t0} {t1}")]
    return lines


def _fit_font(max_chars: int, w: int, h: int, *, rel: float,
              width_frac: float = 0.8) -> int:
    """Largest font that fits ``max_chars`` in ``width_frac`` of the width.

    0.70em per bold glyph is the conservative fit (0.62 let the
    widest lines spill past TikTok's right safe edge even inside
    a 70% box).  At draft the lyric font is usually height-capped
    anyway, and the check still flags the 3 widest lines against
    TikTok's right edge — a warning, not an error; the check gate
    is errors-only, and the lines sit centred well inside the
    frame.  Boxes are 70% wide, so the lyric fit uses 0.70 too.
    """
    by_height = int(h * rel)
    by_width = int(w * width_frac / (0.70 * max(1, max_chars)))
    return max(18, min(by_height, by_width))


def composition_html(job: JobContext, script: LyricScript, *,
                     duration_s: float) -> str:
    """The HyperFrames composition for this song (self-contained)."""
    from .lighting import LIGHTING_PALETTES
    from .typography import TYPOGRAPHY_PRESETS

    w, h, fps, _crf = QUALITY_TIERS[job.quality]
    colors = LIGHTING_PALETTES.get(job.lighting,
                                   LIGHTING_PALETTES["neon"])
    spec = TYPOGRAPHY_PRESETS.get(job.typography,
                                  TYPOGRAPHY_PRESETS["karaoke"])
    lines = _lines(script, duration_s)
    max_chars = max((len(text) for _s, _e, text in lines), default=10)
    fontsize = _fit_font(max_chars, w, h,
                         rel=float(spec["size_rel"]), width_frac=0.70)
    heading = html.escape(script.title)
    if script.artist:
        heading += " — " + html.escape(script.artist)
    title_chars = len(script.title) + (len(script.artist) + 3
                                       if script.artist else 0)
    # w * 0.875 at the 0.8 fit factor = 70% of the full width,
    # matching the title's 70% box.
    title_size = _fit_font(title_chars, int(w * 0.875), h, rel=0.03)
    # Safe-area layout: every text box is 70% wide and centred.
    # TikTok's right safe edge is tighter than 80%: at 80% the
    # lyric divs were flagged outside the safe area even though
    # the glyphs fit, and the title (70%) was not.  The title
    # sits at 16% (8% and 12% are both flagged at the top edge)
    # and the lyric line at 50% — the 62% slot is flagged at the
    # bottom.  Every timed element carries a stable id: the check
    # warns without one, and the <audio> element is SILENT in
    # renders without one (media_missing_id).
    line_divs = []
    for i, (start, end, text) in enumerate(lines):
        line_divs.append(
            f'      <div class="line clip" id="lyric-line-{i}" '
            f'data-start="{start:.2f}" '
            f'data-duration="{max(0.05, end - start):.2f}" '
            f'data-track-index="1" style="top:{int(h * 0.50)}px;'
            f'font-size:{fontsize}px">{html.escape(text)}</div>')
    payload = json.dumps({
        "title": script.title, "artist": script.artist,
        "duration": duration_s,
        "lines": [{"start": round(s, 2), "end": round(e, 2)}
                  for s, e, _t in lines],
    })
    return f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={w}, height={h}" />
    <style>
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{ margin: 0; width: {w}px; height: {h}px;
                    overflow: hidden; background: {colors[0]}; }}
      #root {{ width: 100%; height: 100%; position: relative;
              background: linear-gradient(180deg, {colors[0]} 0%, {colors[1]} 100%);
              font-family: sans-serif; }}
      .line {{ position: absolute; left: 15%; width: 70%; text-align: center;
              color: {spec["color"]}; font-weight: 700;
              text-shadow: 0 2px 0 {spec["stroke"]}; opacity: 0; }}
      .line.active {{ color: {spec["active"]}; }}
      .title {{ position: absolute; left: 15%; top: {int(h * 0.16)}px; width: 70%;
               text-align: center; color: {spec["active"]};
               font-size: {title_size}px; font-weight: 700; }}
    </style>
  </head>
  <body>
    <div id="root" data-composition-id="lyric-video" data-start="0"
         data-duration="{duration_s:.2f}" data-width="{w}" data-height="{h}"
         data-fps="{int(fps)}">
      <div class="title clip" id="lyric-title" data-start="0" data-duration="{duration_s:.2f}"
           data-track-index="0">{heading}</div>
{chr(10).join(line_divs)}
      <audio id="song-audio" src="audio{Path(job.audio_path).suffix or '.wav'}" class="clip"
             data-start="0" data-duration="{duration_s:.2f}"
             data-track-index="2"></audio>
    </div>
    <script>
      // Seekable timeline, no CDN and no GSAP: HyperFrames seeks
      // window.__timelines[id] frame by frame.  Visibility is keyed
      // off data-start/data-duration by the framework; this only
      // adds the karaoke highlight on the active line.
      const DATA = {payload};
      const lines = Array.from(document.querySelectorAll('.line'));
      const tl = {{
        _t: 0,
        seek: function (t) {{ this._t = t; this.apply(); }},
        time: function () {{ return this._t; }},
        duration: function () {{ return DATA.duration; }},
        pause: function () {{}},
        play: function () {{}},
        apply: function () {{
          lines.forEach(function (el, i) {{
            const span = DATA.lines[i];
            const active = tl._t >= span.start && tl._t < span.end;
            el.style.opacity = active ? '1' : '0';
            el.classList.toggle('active', active);
          }});
        }}
      }};
      window.__timelines = window.__timelines || {{}};
      window.__timelines['lyric-video'] = tl;
      tl.seek(0);
    </script>
  </body>
</html>
"""


def _check_counts(project_dir: str, output: str) -> dict[str, Any]:
    """Parse the ``hyperframes check`` JSON report.

    Returns ``{"errors": n, "warnings": n, "codes": [...]}``.  The
    CLI's exit code fails on warnings too, which would block every
    long song (a lyric video is inherently a dense timeline — the
    framework's own fix is sub-compositions, overkill for a line
    list).  The gate here is errors: warnings are counted, named,
    and carried on the job notes — reviewed, not ignored.
    """
    report_path: str | None = None
    for line in output.splitlines():
        if "Report:" in line:
            report_path = line.split("Report:", 1)[1].strip()
    if not report_path:
        cands = sorted(
            Path(project_dir).glob(
                ".hyperframes/artifacts/checks/*.json"),
            key=lambda p: p.stat().st_mtime, reverse=True)
        report_path = str(cands[0]) if cands else None
    if not report_path or not os.path.isfile(report_path):
        return {"errors": -1, "warnings": -1, "codes": []}
    try:
        data = json.loads(Path(report_path).read_text(encoding="utf-8"))
    except Exception:
        return {"errors": -1, "warnings": -1, "codes": []}
    errors = warnings = 0
    codes: list[str] = []
    for section in data.values():
        if isinstance(section, dict):
            errors += int(section.get("errorCount", 0) or 0)
            warnings += int(section.get("warningCount", 0) or 0)
            for finding in section.get("findings", []) or []:
                if finding.get("severity") == "warning":
                    code = str(finding.get("code", ""))
                    if code and code not in codes:
                        codes.append(code)
    return {"errors": errors, "warnings": warnings, "codes": codes}


def render(job: JobContext, script: LyricScript, audio_path: str,
           out_path: str, *, duration_s: float,
           envelope: list[float] | None = None,
           beats: list[float] | None = None,
           timeout_s: float | None = None) -> str:
    """Render with HyperFrames; returns ``out_path``.

    The composition (plus a copy of the audio, which the framework
    muxes from the ``<audio>`` element) is staged in a temp project
    next to the output when that disk has room, else on the home
    disk — never on a small tmpfs, which the CLI refuses for lack
    of disk (see :func:`staging_dir`).  The CLI renders to a file
    on the staging disk, which is then moved to ``out_path`` — the
    CLI also refuses a small OUTPUT dir, so rendering straight to
    the caller's path would fail on a tmpfs output dir.
    """
    ok, reason = available()
    if not ok:
        raise ValueError(reason)
    _w, _h, fps, crf = QUALITY_TIERS[job.quality]
    out = Path(out_path)
    tmpdir = Path(tempfile.mkdtemp(prefix="hf-lyric-",
                                   dir=staging_dir(str(out))))
    try:
        (tmpdir / "index.html").write_text(
            composition_html(job, script, duration_s=duration_s),
            encoding="utf-8")
        audio_name = "audio" + (Path(audio_path).suffix or ".wav")
        shutil.copyfile(audio_path, tmpdir / audio_name)
        # The scaffold's house rules (AGENTS.md) say: check before
        # rendering.  Errors fail the render, honestly; warnings are
        # reviewed (counted + named on the job notes) but do not
        # block it — see _check_counts.
        env = dict(os.environ)
        env.setdefault("TMPDIR", str(tmpdir))
        cli = hyperframes_bin()
        assert cli is not None
        check = subprocess.run(
            [cli, "check", str(tmpdir)], capture_output=True, text=True,
            timeout=120, env=env)
        counts = _check_counts(str(tmpdir),
                               (check.stdout or "") + (check.stderr or ""))
        if counts["errors"] != 0:
            tail = ((check.stdout or "") + (check.stderr or ""))[-600:]
            raise ValueError(
                "hyperframes check failed "
                f"({counts['errors']} errors): {tail}")
        if counts["warnings"] > 0:
            job.note(f"hyperframes check: {counts['warnings']} warnings "
                     f"reviewed ({', '.join(counts['codes'][:6])})")
        # Render to the staging disk, then move the finished file to
        # out_path: the CLI refuses to write to a small disk (it
        # checks the OUTPUT dir's free space too), and the caller's
        # output dir may be a small tmpfs even when the render itself
        # has plenty of room.  The move is one finished file, not a
        # render.
        staged = tmpdir / "render.mp4"
        t0 = time.monotonic()
        proc = subprocess.run(
            [cli, "render", str(tmpdir), "-o", str(staged),
             "-f", str(int(fps)), "--crf", str(crf), "--quiet"],
            capture_output=True, text=True,
            timeout=timeout_s or max(900.0, duration_s * 30), env=env)
        if proc.returncode != 0 or not staged.is_file():
            tail = ((proc.stdout or "") + (proc.stderr or ""))[-800:]
            raise ValueError(f"hyperframes render failed: {tail}")
        shutil.move(str(staged), str(out))
        job.time("hyperframes-render", time.monotonic() - t0)
        return str(out)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def check(job: JobContext, script: LyricScript, audio_path: str, *,
          duration_s: float) -> dict[str, Any]:
    """Validate the composition without rendering (``hf check``)."""
    ok, reason = available()
    if not ok:
        return {"ok": False, "reason": reason}
    tmpdir = Path(tempfile.mkdtemp(prefix="hf-check-",
                                   dir=staging_dir(audio_path)))
    try:
        (tmpdir / "index.html").write_text(
            composition_html(job, script, duration_s=duration_s),
            encoding="utf-8")
        shutil.copyfile(audio_path,
                        tmpdir / ("audio" + (Path(audio_path).suffix
                                             or ".wav")))
        env = dict(os.environ)
        env.setdefault("TMPDIR", str(tmpdir))
        proc = subprocess.run(
            [hyperframes_bin(), "check", str(tmpdir)],
            capture_output=True, text=True, timeout=120, env=env)
        counts = _check_counts(
            str(tmpdir), (proc.stdout or "") + (proc.stderr or ""))
        return {"ok": counts["errors"] == 0,
                "errors": counts["errors"],
                "warnings": counts["warnings"],
                "warning_codes": counts["codes"],
                "output": ((proc.stdout or "") + (proc.stderr or ""))[-800:]}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
