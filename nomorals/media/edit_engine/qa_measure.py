"""Shared real-QA measurements for code-driven video (slice B).

The ONE measurement path both QA systems use — the lyric-video
:class:`~nomorals.music.lyric_video.quality.QaDept` and the
edit-engine :func:`~nomorals.media.edit_engine.qc.measure_render`
— so a check is never implemented twice with two different
answers.  Every function here *measures* the finished file
(frames, audio, OCR); nothing asserts a number the render was
supposed to have, and anything that could not be measured says
so (``measured: False`` + a named reason) instead of passing
silently.

What lives here (the gaps the census named):

* :func:`check_word_sync` — per-word sync: the expected word must
  be OCR-visible on screen at its sung time (median offset
  <= 150 ms, no word > 400 ms off, none missing).  Replaces the
  lyric QA's duration proxy for sync.
* :func:`check_lighting_palette` — rendered frames must actually
  match the chosen lighting palette (top/bottom strip colours vs
  the palette, plus ffprobe ``signalstats`` luma), instead of the
  old 3-frame luminance-variance proxy.
* :func:`check_typography` — zero clipped text, safe area, and
  WCAG AA contrast (>= 4.5:1) measured from the pixels.
* :func:`detect_duplicated_frames` / :func:`measure_motion_smoothness`
  — frame-hash judder / duplicated-frame detection.
* :func:`measure_lighting_signalstats` — ffprobe ``signalstats``
  luma stats per frame (YAVG/YHIGH/YLOW).
* :func:`measure_loudness` — integrated LUFS measured with the
  ffmpeg ``loudnorm`` first pass (target -16 LUFS +/- 1 for
  social delivery); normalisation itself lives in
  :func:`nomorals.media.edit_engine.audio.normalize_loudness`
  (two-pass) and :func:`nomorals.media_edit.videos.loudnorm`
  (single-pass) — this module measures, it does not re-implement
  the filter.
* :func:`measure_beat_sync` — visual change events vs audio
  onsets (:func:`nomorals.media.edit_engine.audio.detect_onsets`,
  numpy spectral-flux onset detection — no librosa/aubio needed).

Honesty notes the callers must respect:

* OCR needs an engine.  RapidOCR (``rapidocr-onnxruntime``) is
  tried first, then the ``tesseract`` binary; with neither, the
  OCR-backed checks report ``measured: False`` and the caller
  must not treat that as a pass or a fail — the lyric QA records
  it and notes how to get an engine.
* Lyric videos are legitimately mostly-static pictures (a solid
  field + text that changes at line boundaries), so the judder
  detector will flag long frozen spans on them — that is a true
  statement about the picture, not a defect.  Judder gates
  motion-expected renders (edit-engine timelines, T3 cuts), never
  the lyric gate; the lyric QA records the numbers without
  failing on them.
* Beat sync is only measurable when the picture actually moves
  on beats.  A render whose visual-change series has no clear
  peaks reports ``measured: False`` instead of a fabricated
  alignment score.
"""

from __future__ import annotations

import difflib
import math
import re
import shutil
import statistics
import subprocess
from pathlib import Path
from typing import Any

from .failures import record_failure

# ── pass bars (comparison census §4.3, verbatim) ─────────────────────────────
WORD_SYNC_MEDIAN_MAX_S = 0.15   # median absolute word offset
WORD_SYNC_SINGLE_MAX_S = 0.40   # no single word further off than this
CONTRAST_MIN = 4.5              # WCAG AA body-text contrast
JUDDER_PER_10S_MAX = 1.0        # motion smoothness: judder events / 10 s
LOUDNESS_TARGET_LUFS = -16.0    # social-delivery target
LOUDNESS_TOLERANCE_LUFS = 1.0
BEAT_SYNC_MEDIAN_MAX_S = 0.15
BEAT_SYNC_MATCHED_MIN = 0.8     # fraction of onsets with a visual peak near
SAFE_AREA_MARGIN_X = 0.04       # text must stay inside 4% / 96% horizontally
SAFE_AREA_MARGIN_Y = 0.05       # ... and 5% / 95% vertically
PALETTE_DIST_MAX = 60.0         # Euclidean RGB distance, 0..441

#: Caption band for lyric renders (typography draws at ~62% height,
#: lines stack below it): the band OCR and contrast read from.
CAPTION_BAND = (0.50, 0.90)

#: Words sampled per word-sync check (evenly spread); OCR costs
#: ~0.3-1 s per frame, so the whole song is not OCR'd on every QA run.
WORD_SYNC_SAMPLES = 12

#: Caption-band upscale for OCR: 1.5x is the measured sweet spot
#: (same read accuracy as 2x, about half the inference time).
OCR_UPSCALE = 1.5

__all__ = [
    "WORD_SYNC_MEDIAN_MAX_S", "WORD_SYNC_SINGLE_MAX_S", "CONTRAST_MIN",
    "JUDDER_PER_10S_MAX", "LOUDNESS_TARGET_LUFS",
    "LOUDNESS_TOLERANCE_LUFS", "BEAT_SYNC_MEDIAN_MAX_S",
    "ocr_engine_name", "ocr_image", "check_word_sync",
    "measure_lighting_signalstats", "check_lighting_palette",
    "check_typography", "detect_duplicated_frames",
    "measure_motion_smoothness", "measure_beat_sync",
    "measure_loudness", "relative_luminance", "contrast_ratio",
]


# ── OCR ─────────────────────────────────────────────────────────────────────

_OCR_ENGINE: Any = None
_OCR_ENGINE_TRIED = False


def ocr_engine_name() -> str | None:
    """The OCR engine available here: ``"rapidocr"``, ``"tesseract"``,
    or None (no engine installed)."""
    global _OCR_ENGINE, _OCR_ENGINE_TRIED
    if _OCR_ENGINE_TRIED:
        return _OCR_ENGINE
    _OCR_ENGINE_TRIED = True
    try:
        import rapidocr_onnxruntime  # noqa: F401
        _OCR_ENGINE = "rapidocr"
        return _OCR_ENGINE
    except Exception:  # noqa: BLE001 — optional engine probe, absence is data
        pass
    if shutil.which("tesseract"):
        _OCR_ENGINE = "tesseract"
        return _OCR_ENGINE
    _OCR_ENGINE = None
    return None


def _rapidocr():
    """The RapidOCR engine, built once per process — constructing it
    loads the detection/recognition models (~seconds), so a fresh
    engine per frame would make every QA run minutes long."""
    global _RAPIDOCR_ENGINE
    if _RAPIDOCR_ENGINE is None:
        from rapidocr_onnxruntime import RapidOCR
        _RAPIDOCR_ENGINE = RapidOCR()
    return _RAPIDOCR_ENGINE


_RAPIDOCR_ENGINE: Any = None


def ocr_image(image: Any) -> list[dict[str, Any]]:
    """OCR one PIL image → ``[{text, box, confidence}]``.

    ``box`` is ``(x0, y0, x1, y1)`` in image pixels, or None when
    the engine gives no boxes (tesseract plain-text fallback).
    Empty list = no text found (not an error).
    """
    engine = ocr_engine_name()
    if engine is None:
        raise RuntimeError(
            "no OCR engine available — install rapidocr-onnxruntime "
            "(pip) or the tesseract binary to run OCR-backed QA")
    if engine == "rapidocr":
        import numpy as np
        result, _ = _rapidocr()(np.asarray(image))
        out: list[dict[str, Any]] = []
        for box, text, conf in (result or []):
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            out.append({"text": str(text),
                        "box": (float(min(xs)), float(min(ys)),
                                float(max(xs)), float(max(ys))),
                        "confidence": float(conf)})
        return out
    # tesseract fallback: TSV word boxes.
    import tempfile
    with tempfile.NamedTemporaryFile(suffix=".png",
                                     delete=False) as tmp:
        image.save(tmp.name)
        path = tmp.name
    try:
        proc = subprocess.run(
            ["tesseract", path, "stdout", "--psm", "6", "tsv"],
            capture_output=True, text=True, timeout=120)
    finally:
        Path(path).unlink(missing_ok=True)
    out = []
    lines = (proc.stdout or "").splitlines()
    if not lines:
        return out
    header = lines[0].split("\t")
    idx = {name: i for i, name in enumerate(header)}
    for line in lines[1:]:
        parts = line.split("\t")
        try:
            text = parts[idx["text"]].strip()
            conf = float(parts[idx["conf"]])
            x = float(parts[idx["left"]])
            y = float(parts[idx["top"]])
            w = float(parts[idx["width"]])
            h = float(parts[idx["height"]])
        except (KeyError, IndexError, ValueError):
            continue
        if text:
            out.append({"text": text, "box": (x, y, x + w, y + h),
                        "confidence": conf / 100.0})
    return out


# ── frame grabs ─────────────────────────────────────────────────────────────

def _grab_frame(path: str | Path, t: float, width: int
                ) -> Any | None:
    """One frame at ``t`` as a numpy RGB array (``width`` wide,
    aspect kept), or None when it cannot be decoded."""
    import numpy as np

    from ...media_edit.videos import ffmpeg_path
    proc = subprocess.run(
        [ffmpeg_path(), "-v", "error", "-ss", f"{max(0.0, t):.3f}",
         "-i", str(path), "-frames:v", "1", "-vf",
         f"scale={width}:-2,format=rgb24", "-f", "rawvideo", "-"],
        capture_output=True, timeout=120)
    raw = proc.stdout or b""
    if len(raw) < width * 3:
        return None
    h = len(raw) // (width * 3)
    if h <= 0:
        return None
    return np.frombuffer(raw[:width * h * 3], dtype=np.uint8).reshape(
        h, width, 3)


def _frame_series(path: str | Path, *, sample_fps: float = 10.0,
                  width: int = 160) -> tuple[list[Any], float]:
    """Decode the whole render at ``sample_fps`` as small gray frames
    → (frames, duration_s).  The series judder + beat-sync read."""
    import numpy as np

    from ...media_edit.videos import ffmpeg_path, video_probe
    try:
        duration = float(video_probe(str(path)).get("duration") or 0.0)
    except Exception as exc:  # noqa: BLE001 - duration falls back to frame count
        record_failure("qa_measure._frame_series:duration", exc)
        duration = 0.0
    proc = subprocess.run(
        [ffmpeg_path(), "-v", "error", "-i", str(path), "-vf",
         f"fps={sample_fps},scale={width}:-2,format=gray",
         "-f", "rawvideo", "-"],
        capture_output=True, timeout=600)
    raw = proc.stdout or b""
    if not raw:
        return [], duration
    # Height is unknown up front: infer from the frame count ffmpeg
    # implies — read the probe for the aspect instead.
    try:
        info = video_probe(str(path))
        streams = info.get("streams") or []
        vid = next((s for s in streams if s.get("type") == "video"), None)
        vw = int(vid.get("width") or width)
        vh = int(vid.get("height") or width)
        h = max(1, round(width * vh / max(1, vw)))
    except Exception as exc:  # noqa: BLE001 - square-frame fallback, recorded
        record_failure("qa_measure._frame_series:geometry", exc)
        h = width
    frame_bytes = width * h
    n = len(raw) // frame_bytes
    frames = [np.frombuffer(raw[i * frame_bytes:(i + 1) * frame_bytes],
                            dtype=np.uint8).astype(float).reshape(h, width)
              for i in range(n)]
    if duration <= 0 and frames:
        duration = len(frames) / sample_fps
    return frames, duration


def _norm_word(text: Any) -> str:
    return "".join(ch for ch in str(text or "").lower() if ch.isalnum())


def _word_in_texts(word: str, texts: list[str]) -> bool:
    """The word is on screen: exact normalised match, or a fuzzy
    token match (OCR misreads one letter — "somethir" is still
    "something" on screen)."""
    want = _norm_word(word)
    if not want:
        return False
    joined = " ".join(_norm_word(t) for t in texts)
    if want in joined.replace(" ", ""):
        return True
    for token in joined.split():
        if difflib.SequenceMatcher(None, want, token).ratio() >= 0.85:
            return True
    return False


# ── word sync (OCR-sampled caption sync) ─────────────────────────────────────

def check_word_sync(path: str | Path, words: list[Any], *,
                    duration_s: float = 0.0,
                    sample_words: int = WORD_SYNC_SAMPLES
                    ) -> dict[str, Any]:
    """Per-word sync, measured from the render: sample words spread
    across the song, OCR the caption band at each word's midpoint,
    and record the offset of the displayed word vs its audio time.

    ``words`` are ``TimedWord``-shaped (``.text/.start/.end``) or
    dicts.  Returns ``measured`` False (with the reason) when there
    are no words or no OCR engine — never a fabricated pass.
    """
    normed = []
    for w in words or []:
        if isinstance(w, dict):
            normed.append((str(w.get("text", "")),
                           float(w.get("start", 0.0)),
                           float(w.get("end", 0.0))))
        else:
            normed.append((str(getattr(w, "text", "")),
                           float(getattr(w, "start", 0.0)),
                           float(getattr(w, "end", 0.0))))
    normed = [w for w in normed if _norm_word(w[0])]
    if not normed:
        return {"measured": False, "ok": None,
                "reason": "no timed words supplied — sync not measurable",
                "sampled": 0, "checked": 0, "missing": [],
                "median_abs_offset_s": None, "max_abs_offset_s": None}
    engine = ocr_engine_name()
    if engine is None:
        return {"measured": False, "ok": None,
                "reason": "no OCR engine available — install "
                          "rapidocr-onnxruntime (pip) or tesseract "
                          "to measure caption sync",
                "sampled": 0, "checked": 0, "missing": [],
                "median_abs_offset_s": None, "max_abs_offset_s": None,
                "engine": None}
    step = max(1, len(normed) // sample_words)
    sampled = normed[::step][:sample_words]
    if len(sampled) < 3:
        sampled = normed[:sample_words]

    def _texts_at(t: float) -> list[str]:
        frame = _grab_frame(path, t, 540)
        if frame is None:
            return []
        from PIL import Image
        h, w = frame.shape[:2]
        y0 = int(h * CAPTION_BAND[0])
        y1 = int(h * CAPTION_BAND[1])
        band = Image.fromarray(frame[y0:y1])
        big = band.resize((int(w * OCR_UPSCALE),
                         int((y1 - y0) * OCR_UPSCALE)))
        try:
            return [r["text"] for r in ocr_image(big)]
        except Exception as exc:  # noqa: BLE001 - OCR miss reads as no text
            record_failure("qa_measure.check_word_sync:ocr", exc)
            return []

    offsets: list[float] = []
    missing: list[str] = []
    for text, start, end in sampled:
        mid = (start + end) / 2.0
        if _word_in_texts(text, _texts_at(mid)):
            offsets.append(0.0)
            continue
        found: float | None = None
        for delta in (-0.4, -0.3, -0.2, -0.1, 0.1, 0.2, 0.3, 0.4):
            t = mid + delta
            if t < 0 or (duration_s and t > duration_s):
                continue
            if _word_in_texts(text, _texts_at(t)):
                found = delta
                break
        if found is None:
            missing.append(text)
        else:
            offsets.append(abs(found))
    if offsets:
        median = round(statistics.median(offsets), 3)
        mx = round(max(offsets), 3)
    else:
        median = mx = None
    ok = (not missing and median is not None
          and median <= WORD_SYNC_MEDIAN_MAX_S
          and mx is not None and mx <= WORD_SYNC_SINGLE_MAX_S)
    return {"measured": True, "ok": ok, "engine": engine,
            "sampled": len(sampled), "checked": len(sampled),
            "missing": missing,
            "median_abs_offset_s": median, "max_abs_offset_s": mx,
            "offsets_s": [round(o, 3) for o in offsets]}


# ── lighting: signalstats + palette ──────────────────────────────────────────

_SIGNALSTATS_KEYS = ("YAVG", "YHIGH", "YLOW", "UAVG", "VAVG")


def measure_lighting_signalstats(path: str | Path) -> dict[str, Any]:
    """Per-frame luma stats via the ffmpeg ``signalstats`` filter
    (``metadata=print`` so the values actually reach stderr).

    Returns means/percentiles over all frames, or ``measured: False``
    with the reason when the filter produced nothing.
    """
    from ...media_edit.videos import ffmpeg_path
    # Bare `metadata=print`: the multi-`key=` form prints nothing
    # on this ffmpeg build (verified 2026-12-14), so print all
    # frame metadata and pick out the signalstats keys.
    proc = subprocess.run(
        [ffmpeg_path(), "-v", "info", "-i", str(path), "-vf",
         "signalstats,metadata=print", "-f", "null", "-"],
        capture_output=True, text=True, timeout=600)
    series: dict[str, list[float]] = {k: [] for k in _SIGNALSTATS_KEYS}
    pat = re.compile(r"lavfi\.signalstats\.(\w+)=([0-9.]+)")
    for line in (proc.stderr or "").splitlines():
        m = pat.search(line)
        if m and m.group(1) in series:
            try:
                series[m.group(1)].append(float(m.group(2)))
            except ValueError:
                continue
    if not series["YAVG"]:
        return {"measured": False,
                "reason": "signalstats produced no per-frame values"}
    import numpy as np
    out: dict[str, Any] = {"measured": True,
                           "frames": len(series["YAVG"])}
    for key, vals in series.items():
        arr = np.asarray(vals, dtype=float)
        out[f"mean_{key.lower()}"] = round(float(arr.mean()), 2)
        out[f"p1_{key.lower()}"] = round(float(np.percentile(arr, 1)), 2)
        out[f"p99_{key.lower()}"] = round(
            float(np.percentile(arr, 99)), 2)
        out[f"min_{key.lower()}"] = round(float(arr.min()), 2)
        out[f"max_{key.lower()}"] = round(float(arr.max()), 2)
    return out


def _hex_rgb(hexstr: str) -> tuple[float, float, float]:
    c = hexstr.lstrip("#")
    return (float(int(c[0:2], 16)), float(int(c[2:4], 16)),
            float(int(c[4:6], 16)))


def _rgb_dist(a: Any, b: tuple[float, float, float]) -> float:
    return math.sqrt(sum((float(x) - float(y)) ** 2
                         for x, y in zip(a, b)))


def check_lighting_palette(path: str | Path,
                           palette: tuple[str, str], *,
                           gradient: bool = True,
                           sample_times: tuple[float, ...] = (0.25, 0.5, 0.75)
                           ) -> dict[str, Any]:
    """The rendered frames actually match the chosen lighting
    palette: the top strip must read as the palette's first colour
    and — for gradient renders — the bottom strip as its second.

    ``gradient=False`` is the fast renderer's solid field (one
    colour top to bottom, by design).  Cover-art glow renders
    have no palette to assert against — callers must not call
    this for them.
    """
    import numpy as np

    c0 = _hex_rgb(palette[0])
    c1 = _hex_rgb(palette[1])
    from ...media_edit.videos import video_probe
    try:
        duration = float(video_probe(str(path)).get("duration") or 0.0)
    except Exception as exc:  # noqa: BLE001 - unprobable reads as unmeasured
        record_failure("qa_measure.check_lighting_palette:duration", exc)
        duration = 0.0
    if duration <= 0:
        return {"measured": False, "ok": None,
                "reason": "render duration unprobable — palette "
                          "not measurable"}
    top_dists, bot_dists = [], []
    for frac in sample_times:
        frame = _grab_frame(path, frac * duration, 160)
        if frame is None:
            continue
        h = frame.shape[0]
        top = frame[0:max(1, h // 20)].reshape(-1, 3).mean(axis=0)
        bot = frame[-max(1, h // 20):].reshape(-1, 3).mean(axis=0)
        top_dists.append(_rgb_dist(top, c0))
        bot_dists.append(_rgb_dist(bot, c1 if gradient else c0))
    if not top_dists:
        return {"measured": False, "ok": None,
                "reason": "no frame could be grabbed — palette "
                          "not measurable"}
    stats = measure_lighting_signalstats(path)
    top_d = round(max(top_dists), 1)
    bot_d = round(max(bot_dists), 1)
    blown = bool(stats.get("measured")
                 and stats.get("p99_yhigh", 0) >= 250)
    ok = (top_d <= PALETTE_DIST_MAX and bot_d <= PALETTE_DIST_MAX
          and not blown)
    return {"measured": True, "ok": ok, "palette": list(palette),
            "gradient": gradient,
            "top_dist": top_d, "bottom_dist": bot_d,
            "blown_highlights": blown,
            "signalstats": stats}


# ── typography: clipped / safe area / contrast ───────────────────────────────

def relative_luminance(rgb: Any) -> float:
    """WCAG relative luminance of an sRGB colour (0..255)."""
    import numpy as np
    c = np.clip(np.asarray(rgb, dtype=float) / 255.0, 0.0, 1.0)
    c = np.where(c <= 0.03928, c / 12.92,
                 ((c + 0.055) / 1.055) ** 2.4)
    return float(0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2])


def contrast_ratio(fg: Any, bg: Any) -> float:
    """WCAG contrast ratio between two sRGB colours."""
    l1 = relative_luminance(fg)
    l2 = relative_luminance(bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def _band_has_text(frame: Any) -> bool:
    """Is there anything text-like in the caption band at all?

    Lyric lines are timed: a sample taken after the last line (or
    in an instrumental gap) shows a flat field, and scoring its
    contrast as 1.0:1 failed every fast-render lyric video whose
    words ended before the audio did — eight rework renders to a
    different backend for a frame with no type on it (wave 70,
    shard5-chunk012 leaf).  A flat band is *no measurement*, not
    illegible type; only frames carrying a luma spread a glyph
    could make are scored.
    """
    import numpy as np
    h, _w = frame.shape[:2]
    band = frame[int(h * CAPTION_BAND[0]):int(h * CAPTION_BAND[1])]
    gray = band.astype(float).mean(axis=2)
    luma = gray.reshape(-1)
    median = float(np.percentile(luma, 50))
    if _band_has_glyph_components(gray, median):
        return True
    spread = (float(np.percentile(luma, 99)) - median > 25.0
              or median - float(np.percentile(luma, 1)) > 25.0)
    if not spread:
        return False
    # Spread alone is not type: a gradient/performer field spreads
    # too (its no-text frames scored 3.49:1 and failed the python
    # renderer the same way).  Glyphs are high-frequency — sharp
    # horizontal edges across ~1%+ of the band at the 540px grab
    # width (measured: text frames 0.015-0.031, performer-only
    # 0.0065, flat field 0).
    edge_frac = float((np.abs(np.diff(gray, axis=1)) > 40).mean())
    return edge_frac >= 0.01


def _band_has_glyph_components(gray: Any, median: float) -> bool:
    """Small / low-contrast type the spread+edge bars cannot see.

    Those bars were calibrated on large lyric type: a small
    caption (``hello world`` at the default font, 540px grab)
    covers <1% of the band, so its p99 luma barely moves and its
    sharp-edge fraction is ~0.001-0.009 — dark-on-dark type
    (60 on 0) read as *no text at all* and the contrast check
    reported unmeasured instead of failing it, which is exactly
    the illegible-type case the check exists to catch.

    Glyphs have a shape a field does not: the pixels that depart
    from the band median form several small disconnected
    components (letterforms), and those components account for
    most of the departing pixels.  A gradient/performer field
    departs in a few huge components; a flat field does not
    depart at all.  Measured: dark small text 10+ glyph-sized
    components, ~100% of outlier pixels; bright small text 7;
    gradient-only frame 3 components, largest ~8.6k px, glyph
    share ~0.  Outlier coverage above 5% of the band is a field,
    not type, and is left to the spread+edge path.
    """
    import numpy as np
    mask = np.abs(gray - median) > 20.0
    total = int(mask.sum())
    if total < 30 or total > 0.05 * mask.size:
        return False
    remaining = {tuple(p) for p in np.argwhere(mask)}
    glyph_components = 0
    glyph_pixels = 0
    while remaining:
        seed = remaining.pop()
        stack = [seed]
        size = 0
        while stack:
            y, x = stack.pop()
            size += 1
            for nb in ((y - 1, x), (y + 1, x), (y, x - 1),
                       (y, x + 1)):
                if nb in remaining:
                    remaining.discard(nb)
                    stack.append(nb)
        if 3 <= size <= 2000:
            glyph_components += 1
            glyph_pixels += size
    return (glyph_components >= 5
            and glyph_pixels >= 0.5 * total)


def _band_contrast(frame: Any) -> float:
    """Caption-band contrast, the way the renderers actually achieve
    legibility: bright text pixels (top 1% luma) vs the field behind
    them (band median), OR — when the fill itself is close to the
    field — the text's dark stroke/outline vs the field (both
    renderers stroke every glyph, and a stroke that separates the
    fill from the field is what makes outlined type readable).
    Returns the best honest ratio of the two mechanisms."""
    import numpy as np
    h, w = frame.shape[:2]
    band = frame[int(h * CAPTION_BAND[0]):int(h * CAPTION_BAND[1])]
    flat = band.reshape(-1, 3).astype(float)
    luma = flat.mean(axis=1)
    bright = flat[luma >= np.percentile(luma, 99)]
    bg = np.median(flat, axis=0)
    text = bright.mean(axis=0)
    fill_vs_field = contrast_ratio(text, bg)
    # Stroke: the darkest 0.5% of the band — glyph outlines are a
    # thin near-black rim, and the darkest 5% averages in the
    # gradient/performer field behind the caption, diluting the
    # stroke to field colour and failing stroked white type over
    # a bright performer (wave 70).  It only counts as a stroke
    # when genuinely darker than the field (otherwise it IS the
    # field, and this is just the fill ratio again).
    dark = flat[luma <= np.percentile(luma, 0.5)]
    stroke = dark.mean(axis=0)
    if relative_luminance(stroke) < 0.5 * relative_luminance(bg):
        stroke_vs_field = contrast_ratio(stroke, bg)
        fill_vs_stroke = contrast_ratio(text, stroke)
        if stroke_vs_field >= CONTRAST_MIN \
                and fill_vs_stroke >= CONTRAST_MIN:
            return max(fill_vs_field, stroke_vs_field)
    return fill_vs_field


def _band_edge_text(frame: Any) -> bool:
    """Bright text pixels touching the left/right frame edge inside
    the caption band — the pixel-level clipped-text signal (no OCR
    needed: a glyph cut by the frame leaves bright pixels in the
    outermost columns)."""
    import numpy as np
    h, w = frame.shape[:2]
    band = frame[int(h * CAPTION_BAND[0]):int(h * CAPTION_BAND[1])]
    edge = np.concatenate([band[:, :2].reshape(-1, 3),
                           band[:, -2:].reshape(-1, 3)]).astype(float)
    return bool((edge.mean(axis=1) > 200).any())


def check_typography(path: str | Path, *,
                     duration_s: float = 0.0,
                     sample_times: tuple[float, ...] = (0.15, 0.35, 0.5,
                                                         0.65, 0.85)
                     ) -> dict[str, Any]:
    """Typography, measured from the pixels: no text clipped by the
    frame edge, all text inside the safe area, caption-band
    contrast >= WCAG AA 4.5:1.

    OCR boxes (when an engine exists) give the safe-area verdict;
    the edge-pixel check catches clipping with or without OCR.
    """
    from ...media_edit.videos import video_probe
    try:
        duration = float(duration_s) or float(
            video_probe(str(path)).get("duration") or 0.0)
    except Exception as exc:  # noqa: BLE001 - unprobable reads as unmeasured
        record_failure("qa_measure.check_typography:duration", exc)
        duration = float(duration_s) or 0.0
    if duration <= 0:
        return {"measured": False, "ok": None,
                "reason": "render duration unprobable — typography "
                          "not measurable"}
    engine = ocr_engine_name()
    clipped = False
    safe_violations: list[dict[str, Any]] = []
    contrasts: list[float] = []
    frames_checked = 0
    for frac in sample_times:
        t = frac * duration
        frame = _grab_frame(path, t, 540)
        if frame is None:
            continue
        frames_checked += 1
        h, w = frame.shape[:2]
        if _band_edge_text(frame):
            clipped = True
        if _band_has_text(frame):
            contrasts.append(_band_contrast(frame))
        if engine is not None:
            from PIL import Image
            y0 = int(h * CAPTION_BAND[0])
            y1 = int(h * CAPTION_BAND[1])
            band = Image.fromarray(frame[y0:y1])
            big = band.resize((int(w * OCR_UPSCALE),
                         int((y1 - y0) * OCR_UPSCALE)))
            try:
                boxes = ocr_image(big)
            except Exception as exc:  # noqa: BLE001 - OCR miss, edge check stands
                record_failure("qa_measure.check_typography:ocr", exc)
                boxes = []
            for b in boxes:
                box = b.get("box")
                if not box:
                    continue
                x0, y0b, x1, y1b = box
                x0, x1 = x0 / OCR_UPSCALE, x1 / OCR_UPSCALE
                y0b = y0b / OCR_UPSCALE + y0
                y1b = y1b / OCR_UPSCALE + y0
                if x0 <= 1 or x1 >= w - 1 or y0b <= 1 or y1b >= h - 1:
                    clipped = True
                if (x0 < w * SAFE_AREA_MARGIN_X
                        or x1 > w * (1 - SAFE_AREA_MARGIN_X)
                        or y0b < h * SAFE_AREA_MARGIN_Y
                        or y1b > h * (1 - SAFE_AREA_MARGIN_Y)):
                    safe_violations.append({
                        "t": round(t, 2), "text": b.get("text", ""),
                        "box": [round(x0, 1), round(y0b, 1),
                                round(x1, 1), round(y1b, 1)]})
    if frames_checked == 0:
        return {"measured": False, "ok": None,
                "reason": "no frame could be grabbed — typography "
                          "not measurable"}
    if not contrasts and not clipped and not safe_violations:
        return {"measured": False, "ok": None,
                "reason": "no sampled frame carries caption text — "
                          "typography not measurable"}
    min_contrast = round(min(contrasts), 2) if contrasts else None
    ok = (not clipped and not safe_violations
          and min_contrast is not None and min_contrast >= CONTRAST_MIN)
    return {"measured": True, "ok": ok, "engine": engine,
            "frames_checked": frames_checked,
            "clipped_text": clipped,
            "safe_area_violations": safe_violations,
            "min_contrast": min_contrast,
            "contrast_min": CONTRAST_MIN}


# ── judder / duplicated frames / motion smoothness ───────────────────────────

def detect_duplicated_frames(path: str | Path, *,
                             sample_fps: float = 10.0,
                             width: int = 160,
                             diff_threshold: float = 0.75
                             ) -> dict[str, Any]:
    """Frame-hash judder detection: decode at ``sample_fps``, hash
    each small gray frame, and count consecutive near-identical
    frames.  A frozen span is >= 3 sampled frames in a row with no
    change (one judder event); isolated single-frame repeats are
    reported but not counted as judder.

    ``diff_threshold`` is the mean absolute per-pixel gray
    difference below which two frames count as identical.
    """
    frames, duration = _frame_series(path, sample_fps=sample_fps,
                                     width=width)
    if len(frames) < 3:
        return {"measured": False, "ok": None,
                "reason": "fewer than 3 frames decoded — judder "
                          "not measurable",
                "frames": len(frames), "duration_s": round(duration, 2)}
    import numpy as np
    diffs = [float(np.abs(frames[i] - frames[i - 1]).mean())
             for i in range(1, len(frames))]
    dup_pairs = sum(1 for d in diffs if d < diff_threshold)
    spans: list[dict[str, Any]] = []
    run = 0
    for i, d in enumerate(diffs):
        if d < diff_threshold:
            run += 1
        else:
            if run >= 2:
                spans.append({"start_frame": i - run,
                              "frames": run + 1,
                              "start_s": round((i - run) / sample_fps, 2),
                              "duration_s": round(
                                  (run + 1) / sample_fps, 2)})
            run = 0
    if run >= 2:
        spans.append({"start_frame": len(diffs) - run,
                      "frames": run + 1,
                      "start_s": round((len(diffs) - run) / sample_fps, 2),
                      "duration_s": round((run + 1) / sample_fps, 2)})
    per_10s = (round(len(spans) / max(duration, 1e-6) * 10, 2)
               if duration > 0 else None)
    ok = dup_pairs == 0 and (per_10s is not None
                             and per_10s <= JUDDER_PER_10S_MAX)
    return {"measured": True, "ok": ok,
            "frames": len(frames), "duration_s": round(duration, 2),
            "sample_fps": sample_fps,
            "duplicated_frames": dup_pairs,
            "frozen_spans": spans,
            "judder_events": len(spans),
            "judder_per_10s": per_10s,
            "max_freeze_s": round(max(
                (s["duration_s"] for s in spans), default=0.0), 2)}


def measure_motion_smoothness(path: str | Path, **kw: Any
                              ) -> dict[str, Any]:
    """Motion smoothness for motion-expected renders: the judder
    detector's verdict, shaped for the harness — ``ok`` is True
    only with zero duplicated frames and <= 1 judder event per
    10 s.  Lyric videos are NOT gated on this (see the module
    docstring); the numbers are still recorded by the lyric QA."""
    return detect_duplicated_frames(path, **kw)


# ── beat sync ────────────────────────────────────────────────────────────────

def measure_beat_sync(path: str | Path, onsets: list[float], *,
                      duration_s: float = 0.0,
                      sample_fps: float = 10.0,
                      tolerance_s: float = BEAT_SYNC_MEDIAN_MAX_S
                      ) -> dict[str, Any]:
    """Visual change events vs audio onsets: peaks in the
    frame-difference series matched to the nearest onset.

    ``measured`` is False when the picture has too few clear
    change peaks to align (a static render has no beat sync to
    measure) — that is an honest "unmeasured", not a pass.
    """
    frames, duration = _frame_series(path, sample_fps=sample_fps,
                                     width=160)
    if duration_s:
        duration = float(duration_s)
    onsets = sorted(float(o) for o in (onsets or []))
    if len(onsets) < 3:
        return {"measured": False, "ok": None,
                "reason": f"only {len(onsets)} audio onsets — "
                          "beat sync needs >= 3",
                "onsets": len(onsets)}
    if len(frames) < 5:
        return {"measured": False, "ok": None,
                "reason": "fewer than 5 frames decoded — beat sync "
                          "not measurable",
                "onsets": len(onsets)}
    import numpy as np
    diffs = np.array([float(np.abs(frames[i] - frames[i - 1]).mean())
                      for i in range(1, len(frames))])
    med = float(np.median(diffs))
    mad = float(np.median(np.abs(diffs - med))) or 1e-9
    thr = med + 3 * mad
    peaks: list[float] = []
    for i in range(1, len(diffs) - 1):
        if diffs[i] > thr and diffs[i] >= diffs[i - 1] \
                and diffs[i] >= diffs[i + 1]:
            peaks.append(round((i + 1) / sample_fps, 3))
    if len(peaks) < 3:
        return {"measured": False, "ok": None,
                "reason": f"only {len(peaks)} clear visual-change "
                          "peaks — the picture does not move on "
                          "beats, so beat sync is unmeasured",
                "onsets": len(onsets), "visual_peaks": len(peaks)}
    offsets: list[float] = []
    matched = 0
    for onset in onsets:
        nearest = min(peaks, key=lambda p: abs(p - onset))
        delta = abs(nearest - onset)
        offsets.append(delta)
        if delta <= tolerance_s:
            matched += 1
    median = round(statistics.median(offsets), 3)
    matched_frac = round(matched / len(onsets), 3)
    ok = (median <= BEAT_SYNC_MEDIAN_MAX_S
          and matched_frac >= BEAT_SYNC_MATCHED_MIN)
    return {"measured": True, "ok": ok, "onsets": len(onsets),
            "visual_peaks": len(peaks),
            "median_abs_offset_s": median,
            "matched_fraction": matched_frac,
            "offsets_s": [round(o, 3) for o in offsets]}


# ── loudness (measured, never asserted) ──────────────────────────────────────

def measure_loudness(path: str | Path, *,
                     target_lufs: float = LOUDNESS_TARGET_LUFS,
                     tolerance_lufs: float = LOUDNESS_TOLERANCE_LUFS
                     ) -> dict[str, Any]:
    """Integrated LUFS + true peak, measured with the ffmpeg
    loudnorm first pass (the same rung the edit-engine QC uses).
    ``ok`` is True only when the measured integrated loudness is
    within ``tolerance_lufs`` of the target."""
    from .audio import loudness_measure
    try:
        m = loudness_measure(path)
    except Exception as exc:  # noqa: BLE001 - measurement failure is data
        return {"measured": False, "ok": None,
                "reason": f"loudnorm measurement failed: {exc}"}
    integrated = float(m["input_i"])
    if not math.isfinite(integrated):
        integrated = -70.0  # BS.1770 absolute-gate floor: digital silence
    peak = float(m["input_tp"])
    ok = abs(integrated - target_lufs) <= tolerance_lufs
    return {"measured": True, "ok": ok,
            "integrated_lufs": round(integrated, 2),
            "true_peak_dbtp": (round(peak, 2)
                               if math.isfinite(peak) else None),
            "target_lufs": target_lufs,
            "tolerance_lufs": tolerance_lufs}
