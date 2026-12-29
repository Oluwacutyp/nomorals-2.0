"""Video prompt craft — six-part prompt + frame check.

Ported idea (benchmark credit: masonmosen/muse-video-prompt-skill,
audited 2026-12-29): state the duration up front (single-take cap
30s, default 10s), build the prompt from six named parts instead of
one vague sentence, stitch longer pieces from <=30s segments with a
continuity anchor, then verify the generated clip by sampling frames
and probing its real duration — never trusting the request echo.

Devon-domain implementation, converged into the director department:
prompt vocabulary reuses ``media.directed.prompt_engine`` negatives,
frame sampling reuses ``media_edit.cv_video.extract_frames`` (the
same extractor director QA uses), duration truth comes from ffprobe
when present. No face-lock is promised: identity consistency is
requested in words and checked in frames, not guaranteed.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

__all__ = [
    "DEFAULT_DURATION_S", "MAX_SINGLE_TAKE_S", "VidPrompt",
    "build_prompt", "check_frames", "parse_request", "render_check",
    "render_prompt",
]

DEFAULT_DURATION_S = 10.0
MAX_SINGLE_TAKE_S = 30.0

_DURATION_RE = re.compile(
    r"^\s*(\d+(?:\.\d+)?)\s*(?:s|sec|secs|second|seconds)\b[\s:,-]*",
    re.IGNORECASE)

_CAMERA_CUES = (
    ("close-up", "close-up, tight framing"),
    ("closeup", "close-up, tight framing"),
    ("aerial", "aerial shot, slow drift"),
    ("drone", "aerial shot, slow drift"),
    ("tracking", "cinematic tracking shot"),
    ("follow", "cinematic tracking shot following the subject"),
    ("orbit", "slow orbital camera move"),
    ("pan", "smooth pan"),
    ("handheld", "subtle handheld camera shake"),
    ("selfie", "front-camera selfie framing, slight handheld wobble"),
    ("static", "locked-off static camera"),
    ("wide", "wide shot, full environment visible"),
)
_LIGHT_CUES = (
    ("golden hour", "warm golden-hour light, long shadows"),
    ("sunset", "warm golden-hour light, long shadows"),
    ("neon", "neon practical lights, colored rim light"),
    ("night", "dim blue-toned night lighting"),
    ("studio", "clean studio softbox lighting"),
    ("moody", "low-key moody lighting, deep shadows"),
    ("daylight", "soft natural daylight"),
    ("morning", "soft natural daylight"),
)


@dataclass
class VidPrompt:
    idea: str
    duration_s: float
    parts: dict[str, str]
    segments: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def prompt(self) -> str:
        return "\n".join(
            f"{name}: {text}" for name, text in self.parts.items())


def parse_request(tail: str) -> tuple[float, str]:
    """``15s a dancer in Lagos`` -> (15.0, 'a dancer in Lagos').

    No leading duration defaults to 10s — stated, never silent.
    """
    text = str(tail or "").strip()
    match = _DURATION_RE.match(text)
    if match:
        return float(match.group(1)), text[match.end():].strip()
    return DEFAULT_DURATION_S, text


def _cue(text: str, cues: tuple[tuple[str, str], ...], default: str) -> str:
    low = text.lower()
    for needle, value in cues:
        if needle in low:
            return value
    return default


def _timeline(idea: str, duration_s: float) -> str:
    """Three beats scaled to the take: open, develop, land."""
    third = duration_s / 3.0
    return (
        f"0-{third:.0f}s establish: {idea}; "
        f"{third:.0f}-{2 * third:.0f}s develop the action with one "
        f"clear change; {2 * third:.0f}-{duration_s:.0f}s land on a "
        "held final beat, no abrupt cut")


def build_prompt(idea: str, duration_s: float | None = None) -> VidPrompt:
    """Six-part prompt: subject, scene, action/timeline, camera,
    light/style, continuity. >30s splits into stitch segments."""
    from ..directed.prompt_engine import NEGATIVE_VIDEO

    clean = " ".join(str(idea or "").split())
    if not clean:
        raise ValueError("vidprompt needs an idea")
    duration = float(duration_s or DEFAULT_DURATION_S)
    if duration <= 0:
        raise ValueError("duration must be positive")
    warnings: list[str] = []
    take = min(duration, MAX_SINGLE_TAKE_S)
    if duration > MAX_SINGLE_TAKE_S:
        warnings.append(
            f"{duration:.0f}s exceeds the {MAX_SINGLE_TAKE_S:.0f}s "
            "single-take cap — stitched from segments below, each "
            "anchored on the previous segment's last frame")
    parts = {
        "Subject": clean,
        "Scene": "one coherent location, foreground/midground/"
                 "background depth, no scene change mid-take",
        "Action/timeline": _timeline(clean, take),
        "Camera": _cue(clean, _CAMERA_CUES,
                       "medium shot, slow dolly push-in"),
        "Light/style": _cue(clean, _LIGHT_CUES,
                            "cinematic three-point lighting, soft key, "
                            "natural skin texture, subtle lens grain"),
        "Continuity": (
            "same character, wardrobe and location across every "
            "frame; identity requested in words and verified in "
            "sampled frames — no face-lock is guaranteed. "
            f"Avoid: {NEGATIVE_VIDEO}"),
    }
    segments: list[dict[str, Any]] = []
    if duration > MAX_SINGLE_TAKE_S:
        remaining, index = duration, 1
        while remaining > 0:
            span = min(remaining, MAX_SINGLE_TAKE_S)
            segments.append({
                "index": index, "duration_s": span,
                "anchor": ("opening frame" if index == 1 else
                           f"last frame of segment {index - 1}"),
                "prompt": _timeline(clean, span),
            })
            remaining -= span
            index += 1
    return VidPrompt(idea=clean, duration_s=duration, parts=parts,
                     segments=segments, warnings=warnings)


def render_prompt(vp: VidPrompt) -> str:
    lines = [f"🎬 vidprompt — {vp.duration_s:.0f}s"
             + ("" if vp.duration_s <= MAX_SINGLE_TAKE_S
                else f" in {len(vp.segments)} stitched segments"),
             "", vp.prompt]
    for seg in vp.segments:
        lines += ["", f"Segment {seg['index']} "
                      f"({seg['duration_s']:.0f}s, anchor: "
                      f"{seg['anchor']}):", seg["prompt"]]
    lines += [f"⚠️ {w}" for w in vp.warnings]
    lines += ["", "After generating: /vidprompt check <clip path> "
                  f"{vp.duration_s:.0f}s — samples frames and probes "
                  "the real duration before anyone calls it done."]
    return "\n".join(lines)


def _probe_duration(path: str) -> float | None:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    try:
        out = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries",
             "format=duration", "-of", "csv=p=0", path],
            capture_output=True, text=True, timeout=30)
        return float(out.stdout.strip())
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def check_frames(clip_path: str, expected_duration_s: float | None = None,
                 *, extract_fn: Callable[..., dict] | None = None,
                 probe_fn: Callable[[str], float | None] | None = None,
                 frame_count: int = 5) -> dict[str, Any]:
    """Frame check: sample frames + probe duration, honestly.

    Status is ``ok`` only when frames were actually sampled and (if
    an expectation was given and ffprobe answered) the duration
    matches within 1.5s. Anything missing is ``unavailable`` with
    the reason — never a fabricated pass.
    """
    record: dict[str, Any] = {
        "status": "unavailable", "clip": str(clip_path),
        "frames": [], "duration_s": None,
        "expected_duration_s": expected_duration_s, "notes": ""}
    if not Path(clip_path).is_file():
        record["notes"] = f"clip not found: {clip_path}"
        return record
    if extract_fn is None:
        from ...media_edit.cv_video import extract_frames
        extract_fn = extract_frames
    try:
        res = extract_fn(clip_path, count=max(1, frame_count))
        record["frames"] = [str(f) for f in res.get("frames", [])]
        record["backend"] = res.get("backend", "")
    except Exception as exc:  # noqa: BLE001 - report, never crash
        record["notes"] = f"frame extraction failed: {exc}"
        return record
    if not record["frames"]:
        record["notes"] = "frame extraction produced no frames"
        return record
    probe = probe_fn or _probe_duration
    record["duration_s"] = probe(str(clip_path))
    if expected_duration_s is not None:
        if record["duration_s"] is None:
            record["notes"] = ("frames sampled; ffprobe unavailable, "
                               "duration unverified")
            return record
        if abs(record["duration_s"] - expected_duration_s) > 1.5:
            record["status"] = "mismatch"
            record["notes"] = (
                f"duration {record['duration_s']:.1f}s != expected "
                f"{expected_duration_s:.0f}s")
            return record
    record["status"] = "ok"
    record["notes"] = "frames sampled; inspect them for character/"
    record["notes"] += "scene drift before presenting the clip"
    return record


def render_check(record: dict[str, Any]) -> str:
    icon = {"ok": "✅", "mismatch": "⚠️"}.get(record["status"], "🚫")
    lines = [f"{icon} vidprompt check — {record['status']}",
             f"clip: {record['clip']}"]
    if record.get("duration_s") is not None:
        lines.append(f"duration: {record['duration_s']:.1f}s"
                     + (f" (expected "
                        f"{record['expected_duration_s']:.0f}s)"
                        if record.get("expected_duration_s") else ""))
    if record["frames"]:
        lines.append(f"frames ({len(record['frames'])}):")
        lines += [f"  {f}" for f in record["frames"]]
    if record["notes"]:
        lines.append(record["notes"])
    return "\n".join(lines)
