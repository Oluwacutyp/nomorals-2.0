"""Media pipeline: image/video -> 512x512 animated WebP, audio -> OGG/Opus.

Constraints (from the snippet, treated as requirements to validate, not as
proven server limits): sticker canvas 512x512, animated WebP <= 500 KB,
audio OGG Opus voice-note style (ptt), <= 25 s, waveform + seconds filled.

ffmpeg is used when present; the runner is injectable so tests use a fake
runner or generate tiny real media.  Absence of ffmpeg is an honest,
typed failure -- never a silent pretend-success.
"""
from __future__ import annotations

import json
import math
import shutil
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

STICKER_SIZE = 512
MAX_WEBP_BYTES = 500 * 1024
MAX_AUDIO_SECONDS = 25.0
WAVEFORM_BUCKETS = 64
AUDIO_MIMETYPE = "audio/ogg; codecs=opus"
STICKER_MIMETYPE = "image/webp"


class MediaError(RuntimeError):
    pass


class ConstraintError(MediaError):
    pass


@dataclass(frozen=True)
class RunResult:
    returncode: int
    stdout: bytes = b""
    stderr: bytes = b""


Runner = Callable[[Sequence[str]], RunResult]


def subprocess_runner(argv: Sequence[str]) -> RunResult:
    proc = subprocess.run(list(argv), capture_output=True, timeout=300)
    return RunResult(proc.returncode, proc.stdout, proc.stderr)


@dataclass(frozen=True)
class FfmpegProbe:
    ffmpeg: str | None
    ffprobe: str | None
    has_libwebp_anim: bool = False
    has_libopus: bool = False

    @property
    def available(self) -> bool:
        return bool(self.ffmpeg)


def probe_ffmpeg(runner: Runner = subprocess_runner,
                 which: Callable[[str], str | None] = shutil.which) -> FfmpegProbe:
    ffmpeg, ffprobe = which("ffmpeg"), which("ffprobe")
    if not ffmpeg:
        return FfmpegProbe(None, ffprobe)
    try:
        out = runner([ffmpeg, "-hide_banner", "-encoders"]).stdout.decode(
            "utf-8", "replace")
    except Exception:
        out = ""
    return FfmpegProbe(ffmpeg, ffprobe,
                       has_libwebp_anim="libwebp_anim" in out,
                       has_libopus="libopus" in out or " opus " in out)


@dataclass(frozen=True)
class MediaInfo:
    duration_s: float = 0.0
    width: int = 0
    height: int = 0
    has_video: bool = False
    has_audio: bool = False
    format_name: str = ""


def probe_media(path: str | Path, probe: FfmpegProbe,
                runner: Runner = subprocess_runner) -> MediaInfo:
    if not probe.ffprobe:
        raise MediaError("ffprobe not available")
    res = runner([probe.ffprobe, "-v", "quiet", "-print_format", "json",
                   "-show_format", "-show_streams", str(path)])
    if res.returncode != 0:
        raise MediaError("ffprobe failed")
    return parse_ffprobe_json(res.stdout)


def parse_ffprobe_json(data: bytes) -> MediaInfo:
    if not isinstance(data, (bytes, bytearray)):
        raise MediaError("ffprobe output must be bytes")
    try:
        obj = json.loads(bytes(data).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise MediaError("ffprobe output is damaged") from None
    if not isinstance(obj, dict):
        raise MediaError("ffprobe output is damaged")
    fmt = obj.get("format") or {}
    info = dict(duration_s=float(fmt.get("duration") or 0),
                format_name=str(fmt.get("format_name") or ""))
    streams = obj.get("streams") or []
    if not isinstance(streams, list):
        raise MediaError("ffprobe output is damaged")
    for s in streams:
        if not isinstance(s, dict):
            continue
        if s.get("codec_type") == "video":
            info.update(has_video=True, width=int(s.get("width") or 0),
                        height=int(s.get("height") or 0))
            if not info["duration_s"] and s.get("duration"):
                info["duration_s"] = float(s["duration"])
        elif s.get("codec_type") == "audio":
            info["has_audio"] = True
    return MediaInfo(**info)


# --- Budget ladder -------------------------------------------------------------

@dataclass(frozen=True)
class WebPAttempt:
    quality: int
    fps: int
    max_duration_s: float

    def describe(self) -> str:
        return f"q={self.quality} fps={self.fps} dur<={self.max_duration_s}s"


# Quality first, then frame rate, then duration: motion readability survives
# longer than pixel fidelity at sticker size.  Canvas never shrinks below
# 512 -- the constraint is a fixed canvas, so bytes come out of q/fps/time.
BUDGET_LADDER: tuple[WebPAttempt, ...] = (
    WebPAttempt(80, 20, 10.0), WebPAttempt(65, 20, 10.0),
    WebPAttempt(50, 15, 8.0), WebPAttempt(40, 12, 6.0),
    WebPAttempt(30, 10, 5.0), WebPAttempt(20, 8, 4.0),
    WebPAttempt(12, 6, 3.0),
)


def webp_argv(ffmpeg: str, src: str | Path, dst: str | Path,
              attempt: WebPAttempt, animated: bool = True) -> list[str]:
    if not isinstance(animated, bool):
        raise MediaError("animated must be a boolean")
    vf = (f"fps={attempt.fps},"
          f"scale={STICKER_SIZE}:{STICKER_SIZE}:force_original_aspect_ratio=decrease,"
          f"pad={STICKER_SIZE}:{STICKER_SIZE}:(ow-iw)/2:(oh-ih)/2:color=0x00000000")
    argv = [ffmpeg, "-y", "-i", str(src), "-t", str(attempt.max_duration_s),
            "-vf", vf, "-an", "-c:v", "libwebp_anim" if animated else "libwebp",
            "-lossless", "0", "-q:v", str(attempt.quality),
            "-loop", "0", "-preset", "picture", str(dst)]
    if not animated:
        argv[2:2] = []  # still image: same argv works, single frame out
    return argv


def audio_argv(ffmpeg: str, src: str | Path, dst: str | Path,
               max_seconds: float = MAX_AUDIO_SECONDS) -> list[str]:
    if isinstance(max_seconds, bool) \
            or not isinstance(max_seconds, (int, float)) \
            or not math.isfinite(max_seconds) or max_seconds <= 0:
        raise MediaError("max_seconds must be a positive number")
    return [ffmpeg, "-y", "-i", str(src), "-t", str(max_seconds), "-vn",
            "-c:a", "libopus", "-b:a", "32k", "-ar", "16000", "-ac", "1",
            "-application", "voip", "-f", "ogg", str(dst)]


def pcm_argv(ffmpeg: str, src: str | Path) -> list[str]:
    """Decode to raw s16le mono 16 kHz on stdout, for waveform computation."""
    return [ffmpeg, "-v", "quiet", "-i", str(src), "-t", str(MAX_AUDIO_SECONDS),
            "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"]


# --- Waveform (pure Python) ----------------------------------------------------

def waveform_from_pcm_s16le(pcm: bytes, buckets: int = WAVEFORM_BUCKETS) -> bytes:
    """64-byte 0..100 peak waveform, WhatsApp voice-note style."""
    if not isinstance(pcm, (bytes, bytearray)):
        raise MediaError("pcm must be bytes")
    if isinstance(buckets, bool) or not isinstance(buckets, int) \
            or buckets < 1 or buckets > 1024:
        raise MediaError("buckets must be a positive integer")
    pcm = bytes(pcm)
    n = len(pcm) // 2
    if n == 0:
        return bytes(buckets)
    samples = struct.unpack(f"<{n}h", pcm[:n * 2])
    return waveform_from_samples(samples, buckets)


def waveform_from_samples(samples: Sequence[int],
                          buckets: int = WAVEFORM_BUCKETS) -> bytes:
    if isinstance(samples, (str, bytes)) or samples is None:
        raise MediaError("samples must be a sequence of integers")
    if isinstance(buckets, bool) or not isinstance(buckets, int) \
            or buckets < 1 or buckets > 1024:
        raise MediaError("buckets must be a positive integer")
    if any(isinstance(s, bool) or not isinstance(s, int) for s in samples):
        raise MediaError("samples must be a sequence of integers")
    if not samples:
        return bytes(buckets)
    per = max(1, math.ceil(len(samples) / buckets))
    peaks = []
    for i in range(buckets):
        window = samples[i * per:(i + 1) * per]
        peaks.append(max((abs(s) for s in window), default=0))
    top = max(peaks) or 1
    return bytes(min(100, round(p / top * 100)) for p in peaks)


# --- Validation ----------------------------------------------------------------

@dataclass(frozen=True)
class StickerValidation:
    ok: bool
    problems: tuple[str, ...] = ()


def validate_webp(data: bytes, canvas: tuple[int, int] | None,
                  animated_expected: bool = False,
                  animated_actual: bool = False) -> StickerValidation:
    if not isinstance(data, (bytes, bytearray)):
        raise MediaError("webp data must be bytes")
    for flag in (animated_expected, animated_actual):
        if not isinstance(flag, bool):
            raise MediaError("animated flags must be booleans")
    problems = []
    if len(data) > MAX_WEBP_BYTES:
        problems.append(f"webp {len(data)}B exceeds {MAX_WEBP_BYTES}B budget")
    if canvas != (STICKER_SIZE, STICKER_SIZE):
        problems.append(f"canvas {canvas} != {STICKER_SIZE}x{STICKER_SIZE}")
    if animated_expected and not animated_actual:
        problems.append("expected animated webp, got still")
    return StickerValidation(not problems, tuple(problems))


def validate_audio(seconds: float, size: int) -> StickerValidation:
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) \
            or not math.isfinite(seconds):
        return StickerValidation(False, ("audio duration unknown/zero",))
    if isinstance(size, bool) or not isinstance(size, int):
        return StickerValidation(False, ("audio file empty",))
    problems = []
    if seconds <= 0:
        problems.append("audio duration unknown/zero")
    if seconds > MAX_AUDIO_SECONDS + 0.5:
        problems.append(f"audio {seconds:.1f}s exceeds {MAX_AUDIO_SECONDS}s")
    if size <= 0:
        problems.append("audio file empty")
    return StickerValidation(not problems, tuple(problems))


# --- Pipeline ------------------------------------------------------------------

@dataclass
class ConvertedSticker:
    path: Path
    data: bytes
    attempt: WebPAttempt
    attempts_tried: int


@dataclass
class ConvertedAudio:
    path: Path
    data: bytes
    seconds: int
    waveform: bytes
    ptt: bool = True
    mimetype: str = AUDIO_MIMETYPE


class MediaPipeline:
    def __init__(self, probe: FfmpegProbe | None = None,
                 runner: Runner = subprocess_runner):
        self.runner = runner
        self.probe = probe if probe is not None else probe_ffmpeg(runner)

    def _require(self) -> str:
        if not self.probe.ffmpeg:
            raise MediaError("ffmpeg not found on PATH; media conversion "
                             "unavailable (honest failure, no fallback fake)")
        return self.probe.ffmpeg

    def convert_sticker(self, src: str | Path, dst: str | Path,
                        animated: bool = True) -> ConvertedSticker:
        """Walk the budget ladder until the WebP fits <=500 KB."""
        ffmpeg = self._require()
        dst = Path(dst)
        last_size = None
        for i, attempt in enumerate(BUDGET_LADDER, 1):
            res = self.runner(webp_argv(ffmpeg, src, dst, attempt, animated))
            if res.returncode != 0 or not dst.exists():
                raise MediaError("ffmpeg webp conversion failed")
            data = dst.read_bytes()
            last_size = len(data)
            if len(data) <= MAX_WEBP_BYTES:
                return ConvertedSticker(dst, data, attempt, i)
        raise ConstraintError(
            f"webp still {last_size}B after {len(BUDGET_LADDER)} ladder "
            f"attempts (budget {MAX_WEBP_BYTES}B); source too complex/long")

    def convert_audio(self, src: str | Path, dst: str | Path,
                      duration_hint_s: float = 0.0) -> ConvertedAudio:
        if isinstance(duration_hint_s, bool) \
                or not isinstance(duration_hint_s, (int, float)) \
                or not math.isfinite(duration_hint_s) \
                or duration_hint_s < 0:
            raise MediaError("duration hint must be a number >= 0")
        ffmpeg = self._require()
        dst = Path(dst)
        res = self.runner(audio_argv(ffmpeg, src, dst))
        if res.returncode != 0 or not dst.exists():
            raise MediaError("ffmpeg opus conversion failed")
        pcm = self.runner(pcm_argv(ffmpeg, src))
        waveform = waveform_from_pcm_s16le(pcm.stdout) \
            if pcm.returncode == 0 else bytes(WAVEFORM_BUCKETS)
        seconds = int(math.ceil(min(duration_hint_s or MAX_AUDIO_SECONDS,
                                    MAX_AUDIO_SECONDS)))
        if duration_hint_s <= 0 and pcm.returncode == 0:
            seconds = max(1, int(math.ceil(len(pcm.stdout) / 2 / 16000)))
        data = dst.read_bytes()
        check = validate_audio(seconds, len(data))
        if not check.ok:
            raise ConstraintError("; ".join(check.problems))
        return ConvertedAudio(dst, data, seconds, waveform)
