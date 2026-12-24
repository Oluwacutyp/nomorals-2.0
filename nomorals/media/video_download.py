"""Video download organ: paste a link, get the video back in chat.

The standalone "video downloader bot" shape, ported into Devon herself —
no second bot, no second token, no outside branding.  The brain's
``download`` intent and a bare video link both land here; ``/download``
keeps its own heavier chain (proxy/browser stages) for the cases this
leg cannot serve.

How it works, end to end:

* **Route dynamically, never by platform list.** yt-dlp's extractors
  route the URL (1000+ sites).  The only shape checks are direct
  media files (``.mp4`` / ``.mp3`` …), which need no network to name.
* **Format ladder, in the script's shape.**  One format spec per rung,
  each carrying the script's own fallback chain (mp4 first, then the
  best single file at that height): best, then 720p, 480p, 360p.
  A probe first picks the tallest rung that fits the send cap, so a
  long video does not download three times before landing.
* **Real progress, never a timed bar.**  The yt-dlp progress hook's
  own byte counters feed ``progress_event``; the bundled sink reports
  them throttled (time + percentage step) onto the job's progress
  line.  Nothing here advances on a clock.
* **The 50 MB Bot API cap is the organ's rule.**  The preferred format
  is the best that fits; a file over the cap steps down the ladder;
  the last rung is an ffmpeg downscale (the shared compress tool),
  and the reply SAYS the video was shrunk.  When even that does not
  fit, the reply says so plainly and names where the file is saved —
  never silence, never a fake file.
* **Per-user tmpdir, delete after send.**  Files land under
  ``data/downloads/video/<user>/`` and are deleted once the send
  lands.  A send failure keeps the file and says where it is.

Every public function never raises: outcomes are ``VideoResult`` /
``VideoDelivery`` dataclasses carrying the attempt trail, so the
caller reports what was tried instead of a bare failure.
"""

from __future__ import annotations

import contextlib
import re
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from .caps import telegram_video_cap_bytes
from .cookies import YTDLP_INSTALL_HELP
from .resolver import ensure_ytdlp, ytdlp_available

_log = get_logger(__name__)

__all__ = [
    "TELEGRAM_VIDEO_CAP_BYTES",
    "VideoResult",
    "VideoDelivery",
    "classify_url",
    "pick_start_height",
    "download_video",
    "downscale_to_fit",
    "user_video_dir",
    "cleanup_video",
    "deliver_video",
    "throttled_report_progress",
]

#: Bot API ``sendVideo`` cap — the organ enforces it on every path,
#: including the MTProto path whose own cap is higher, because the
#: bot path is the one the cap bites on and the rule must be one rule.
TELEGRAM_VIDEO_CAP_BYTES = 50 * 1024 * 1024  # legacy default; NM_MEDIA_TELEGRAM_VIDEO_CAP_BYTES

_VIDEO_EXTS = frozenset({".mp4", ".webm", ".mkv", ".mov", ".m4v"})
_AUDIO_EXTS = frozenset({".mp3", ".m4a", ".ogg", ".opus", ".flac",
                          ".wav", ".aac"})

#: Ladder rungs below the probe-picked start (heights in pixels).
_RUNG_HEIGHTS = (1080, 720, 480, 360)


@dataclass
class VideoResult:
    """The outcome of :func:`download_video` — never raises."""

    ok: bool = False
    path: str = ""          # the downloaded file (kept on failure too,
                            # when a file exists to name)
    title: str = ""
    size_bytes: int = 0
    duration_s: float = 0.0
    downscaled: bool = False  # True when the file was shrunk to fit
    format_label: str = ""  # the rung that landed ("best", "720p", ...)
    attempts: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    hint: str = ""


@dataclass
class VideoDelivery:
    """The outcome of :func:`deliver_video` — the receipt is the
    reply text the job sends back.  ``sent`` is True only when the
    file actually went out; ``cleaned`` is True when the file was
    deleted after the send."""

    ok: bool = False
    sent: bool = False
    cleaned: bool = False
    path: str = ""
    title: str = ""
    size_bytes: int = 0
    downscaled: bool = False
    receipt: str = ""


# ── classification ────────────────────────────────────────────────────

def _fmt_is_video(fmt: dict[str, Any]) -> bool:
    """Is one probe format a video stream?  The probe's summary
    carries ext + resolution; an audio-only row reads
    ``"audio only"`` and never counts as video.  A video container
    (mp4/webm/mkv/mov) with no resolution listed still counts — a
    direct file's single format carries no resolution, and an
    audio-only stream in a video container is rarer than the
    missing field."""
    try:
        ext = str(fmt.get("ext") or "").lower()
        if ext not in {".mp4", ".webm", ".mkv", ".mov", ".m4v",
                       "mp4", "webm", "mkv", "mov", "m4v"}:
            return False
        res = str(fmt.get("resolution") or "").lower()
        return "audio" not in res
    except Exception:  # noqa: BLE001 - a malformed row is not video
        return False


def _fmt_is_audio(fmt: dict[str, Any]) -> bool:
    try:
        ext = str(fmt.get("ext") or "").lower()
        if ext in {"mp3", "m4a", "ogg", "opus", "flac", "wav", "aac",
                   ".mp3", ".m4a", ".ogg", ".opus", ".flac", ".wav",
                   ".aac"}:
            return True
        return "audio only" in str(fmt.get("resolution") or "").lower()
    except Exception:  # noqa: BLE001
        return False


def _height_of(resolution: Any) -> int | None:
    """Pixel height from a yt-dlp resolution string (``"1280x720"``,
    ``"720p"``) or None when it carries no height."""
    try:
        text = str(resolution or "").strip().lower()
        m = re.search(r"(\d{3,4})\s*x\s*(\d{3,4})", text)
        if m:
            return int(m.group(2))
        m = re.fullmatch(r"(\d{3,4})p", text)
        if m:
            return int(m.group(1))
        return None
    except (TypeError, ValueError):
        return None


def classify_url(url: str, *, probe_fn: Callable | None = None,
                 timeout: float = 15.0) -> tuple[str, dict | None]:
    """Is *url* a video, audio, or neither — by content, not by a
    platform list.  Returns ``("video"|"audio"|"unknown", info)``;
    ``info`` is the probe's summary (or None) so the caller can
    reuse it instead of probing twice.  Never raises; anything
    unprovable is ``"unknown"`` and the caller's old path stands.

    A direct media file is named by shape alone (no network, no
    list).  Anything else is probed with yt-dlp's extract-only
    call — the extractors route dynamically, so a new site works
    the day yt-dlp learns it, with no code change here.
    """
    u = (url or "").strip()
    if not u.lower().startswith(("http://", "https://")):
        return "unknown", None
    try:
        ext = Path(urllib.parse.urlparse(u).path or "").suffix.lower()
    except Exception:  # noqa: BLE001 - an unparsable URL is unknown
        ext = ""
    if ext in _VIDEO_EXTS:
        return "video", None
    if ext in _AUDIO_EXTS:
        return "audio", None
    if probe_fn is None and not ytdlp_available() \
            and not ensure_ytdlp():
        # No extractor on the box and provisioning failed: the
        # honest answer is "cannot tell", and the caller's old path
        # reports the missing tool instead of this organ guessing.
        return "unknown", None
    try:
        from ..tools import media as media_tools

        info = (probe_fn(u) if probe_fn is not None
                else media_tools.probe(u, timeout=timeout))
    except Exception as exc:  # noqa: BLE001 - a probe failure is
        # "unknown", never a crash into the intent path
        _log.debug("video classify: probe failed for %s: %s", u[:80], exc)
        return "unknown", None
    if not isinstance(info, dict):
        return "unknown", None
    formats = info.get("formats") or []
    if any(_fmt_is_video(f) for f in formats):
        return "video", info
    if formats:
        return "audio", info
    return "unknown", info


def pick_start_height(info: dict | None,
                      cap_bytes: int | None = None
                      ) -> int | None:
    """The tallest rung whose best known combo fits the cap, from a
    probe summary — or None when no format carries a filesize (the
    ladder then starts at best and measures after the download).
    The audio leg is the largest known audio filesize (conservative):
    the combo is video + audio, never video alone."""
    if not isinstance(info, dict):
        return None
    formats = info.get("formats") or []
    audio_size = 0
    for fmt in formats:
        if _fmt_is_audio(fmt) and isinstance(fmt.get("filesize"), int):
            audio_size = max(audio_size, int(fmt["filesize"]))
    cap = (telegram_video_cap_bytes()
           if cap_bytes is None else int(cap_bytes))
    best: int | None = None
    for fmt in formats:
        if not _fmt_is_video(fmt):
            continue
        height = _height_of(fmt.get("resolution"))
        size = fmt.get("filesize")
        if height is None or not isinstance(size, int):
            continue
        if (not cap or int(size) + audio_size <= cap) and (
                best is None or height > best):
            best = height
    return best


# ── the ladder ────────────────────────────────────────────────────────

def _format_spec(height: int | None) -> str:
    """One rung's yt-dlp format spec — the script's fallback chain
    inside the rung (mp4 first, then the best single file at that
    height), so a missing ffmpeg still lands a single file instead
    of failing the merge."""
    if height is None:
        return ("bestvideo[ext=mp4]+bestaudio[ext=m4a]/"
                "best[ext=mp4]/best")
    return (f"bestvideo[ext=mp4][height<={height}]+bestaudio[ext=m4a]/"
            f"best[ext=mp4][height<={height}]/best[height<={height}]")


def _rungs(start_height: int | None) -> list[int | None]:
    """Rung heights in order: the probe-picked start, then every
    lower rung.  ``None`` (best) starts the ladder with the
    uncapped best rung, then the height rungs."""
    if start_height is None:
        return [None, 720, 480, 360]
    return [start_height] + [h for h in _RUNG_HEIGHTS
                             if h < start_height]


def _unlink(path: str) -> None:
    with contextlib.suppress(OSError):
        Path(path).unlink(missing_ok=True)


def downscale_to_fit(path: str, cap_bytes: int | None = None,
                     *, compress_fn: Callable | None = None
                     ) -> tuple[str | None, str]:
    """Shrink *path* with the shared ffmpeg compress tool until it
    fits the cap.  Returns ``(new_path, note)`` — ``(None, reason)``
    when shrinking failed or still does not fit (the compressed copy
    is deleted then; the original stays for the caller's honest
    note).  Never raises."""
    cap = (telegram_video_cap_bytes()
           if cap_bytes is None else int(cap_bytes))
    try:
        from ..tools.compress import compress_file

        fn = compress_fn or compress_file
        report = fn(path)
    except Exception as exc:  # noqa: BLE001 - a broken compressor is
        # a failed rung, never a crash
        return None, f"shrinking failed: {exc}"
    try:
        if not isinstance(report, dict) or not report.get("ok"):
            reason = str(report.get("reason") or report.get("error")
                         or "no compressor available for this file")
            return None, reason
        new_path = str(report.get("path") or "")
        new_bytes = int(report.get("new_bytes") or 0)
        if not new_path or not Path(new_path).is_file() or new_bytes <= 0:
            return None, "shrinking produced no file"
        if cap and new_bytes > cap:
            _unlink(new_path)
            return None, (f"still {new_bytes / 1048576:.1f} MB after "
                          "shrinking — over the cap")
        _unlink(path)  # the shrunk copy is the deliverable now
        return new_path, (f"shrunk to {new_bytes / 1048576:.1f} MB")
    except Exception as exc:  # noqa: BLE001
        return None, f"shrinking failed: {exc}"


def download_video(url: str, dest_dir: str | Path, *,
                   info: dict | None = None,
                   progress_event: Callable[[int, int | None], None] | None = None,
                   progress: Callable[[str], None] | None = None,
                   download_fn: Callable | None = None,
                   compress_fn: Callable | None = None,
                   cap_bytes: int | None = None,
                   quality: str = "best"
                   ) -> VideoResult:
    """Download *url* as a video that fits the send cap.  Never raises.

    The probe picks the tallest rung that fits; each rung downloads
    through the shared yt-dlp seam (:func:`nomorals.tools.media.download`
    — its progress hook feeds ``progress_event`` real byte counters)
    and is measured on disk; an over-cap file is deleted and the
    ladder steps down; the last rung is an ffmpeg downscale.  The
    attempts trail records every rung, so the reply can say what was
    tried.  ``download_fn`` / ``compress_fn`` are the injection seams
    the tests drive (same call shapes as the real functions).
    """
    cap = (telegram_video_cap_bytes()
           if cap_bytes is None else int(cap_bytes))
    result = VideoResult()
    u = (url or "").strip()
    if not u.lower().startswith(("http://", "https://")):
        result.errors.append("not a link")
        result.hint = "paste a link starting with https://"
        return result
    # An injected download_fn IS the extractor seam: provisioning
    # yt-dlp must not gate it (fake transports stay isolated).
    if download_fn is None and not ytdlp_available() \
            and not ensure_ytdlp():
        result.errors.append("yt-dlp is not available on this box")
        result.hint = YTDLP_INSTALL_HELP
        return result
    dest = Path(dest_dir)
    try:
        dest.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        result.errors.append(f"cannot use the download folder: {exc}")
        return result
    if info is None:
        try:
            from ..tools import media as media_tools

            info = media_tools.probe(u, timeout=30.0)
            result.attempts.append("probe — ok")
        except Exception as exc:  # noqa: BLE001 - a failed probe is
            # not fatal: the ladder runs blind and measures after
            result.attempts.append(f"probe — failed: {str(exc)[:120]}")
            info = None
    if isinstance(info, dict):
        result.title = str(info.get("title") or "") or u
        try:
            result.duration_s = float(info.get("duration") or 0)
        except (TypeError, ValueError):
            result.duration_s = 0.0
    else:
        result.title = u
    start = pick_start_height(info, cap)
    # Unified quality vocabulary: a named height caps the ladder's
    # start rung (stepping down from there still applies); "best"
    # keeps the probe-picked start.
    _qm = re.fullmatch(r"(\d{3,4})p", str(quality or "").strip().lower())
    if _qm:
        wanted = int(_qm.group(1))
        start = wanted if start is None else min(start, wanted)
    fn = download_fn
    if fn is None:
        from ..tools import media as media_tools

        fn = media_tools.download
    candidate: str | None = None  # oversize file kept for the downscale
    for height in _rungs(start):
        label = "best" if height is None else f"{height}p"
        spec = _format_spec(height)
        try:
            dl = fn(u, dest, format_spec=spec,
                    progress_event=progress_event, progress=progress)
        except Exception as exc:  # noqa: BLE001 - one rung failing
            # never kills the ladder; the next rung is the next try
            result.attempts.append(f"{label} — failed: {str(exc)[:160]}")
            result.errors.append(f"{label}: {exc}")
            continue
        path = str((dl or {}).get("path") or "")
        size = int((dl or {}).get("bytes") or 0)
        if not path or not Path(path).is_file():
            result.attempts.append(f"{label} — no file produced")
            result.errors.append(f"{label}: no file produced")
            continue
        if not cap or size <= cap:
            if candidate is not None and candidate != path:
                _unlink(candidate)
            result.ok = True
            result.path = path
            result.size_bytes = size
            result.format_label = label
            result.attempts.append(
                f"{label} — ok ({size / 1048576:.1f} MB)")
            return result
        result.attempts.append(
            f"{label} — {size / 1048576:.1f} MB, over the "
            f"{cap / 1048576:.0f} MB cap")
        if candidate is not None and candidate != path:
            _unlink(candidate)
        candidate = path
    if candidate is not None:
        shrunk, note = downscale_to_fit(candidate, cap,
                                         compress_fn=compress_fn)
        if shrunk is not None:
            size = Path(shrunk).stat().st_size
            result.ok = True
            result.path = shrunk
            result.size_bytes = size
            result.downscaled = True
            result.format_label = f"downscaled ({note})"
            result.attempts.append(f"downscale — ok ({note})")
            return result
        result.path = candidate
        try:
            result.size_bytes = Path(candidate).stat().st_size
        except OSError:
            result.size_bytes = 0
        result.errors.append(f"downscale — {note}")
        result.hint = ("downloaded but too big to send as a video, "
                       "even after shrinking — "
                       f"it's saved at {candidate}")
        return result
    result.errors.append("every format failed")
    result.hint = "the link may be private, removed, or unsupported"
    return result


# ── delivery ──────────────────────────────────────────────────────────

def user_video_dir(base_dir: str | Path, user_id: str) -> Path:
    """The per-user download folder under *base_dir* (``video/<user>``).
    The id is sanitised — a chat key or sender id must never become a
    path traversal."""
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", str(user_id or "").strip())
    safe = safe[:64] or "anon"
    d = Path(base_dir) / "video" / safe
    d.mkdir(parents=True, exist_ok=True)
    return d


def cleanup_video(path: str) -> bool:
    """Delete *path* and its compressed sibling, and the user folder
    when it is left empty.  Best-effort, never raises.  Returns True
    when the file itself is gone."""
    try:
        p = Path(path)
        _unlink(str(p))
        stem = p.with_name(f"{p.stem}.compressed{p.suffix}")
        _unlink(str(stem))
        with contextlib.suppress(OSError):
            p.parent.rmdir()  # only succeeds when the folder is empty
        return not p.exists()
    except Exception:  # noqa: BLE001 - cleanup never raises
        return False


def throttled_report_progress(*, min_interval_s: float = 5.0,
                              min_pct_step: float = 10.0
                              ) -> Callable[[int, int | None], None]:
    """A ``progress_event`` sink for the yt-dlp hook: real byte
    counters rendered throttled onto the job's progress line — at
    most every ``min_interval_s`` seconds, or when the percentage
    moved ``min_pct_step`` points, or at 100%.  Never raises (a
    broken sink must never kill the download it reports on).

    This is the shared sink now — one mechanism for music and
    video alike (:func:`nomorals.core.progress_events.
    tracker_progress_sink`); the text and the throttle are
    byte-identical to the wrapper this replaces.
    """
    from ..core.progress_events import tracker_progress_sink

    return tracker_progress_sink(min_interval_s=min_interval_s,
                                 min_pct_step=min_pct_step)


def deliver_video(url: str, *, base_dir: str | Path, user_id: str,
                  send: Callable[[str, str], tuple[bool, str]] | None = None,
                  info: dict | None = None,
                  progress_event: Callable[[int, int | None], None] | None = None,
                  progress: Callable[[str], None] | None = None,
                  download_fn: Callable | None = None,
                  compress_fn: Callable | None = None,
                  cap_bytes: int | None = None,
                  quality: str = "best",
                  size_policy: str = "step_down"
                  ) -> VideoDelivery:
    """Download *url* and hand the video to *send* — or, with no
    sender (console), just save it and say where.  ``send(path,
    title)`` returns ``(ok, error)``; the file is deleted only after
    a send that actually landed.  The receipt is the reply text.
    Never raises."""
    cap = (telegram_video_cap_bytes()
           if cap_bytes is None else int(cap_bytes))
    delivery = VideoDelivery()
    try:
        dest = user_video_dir(base_dir, user_id)
    except Exception as exc:  # noqa: BLE001 - a bad base dir is a
        # failed delivery, honestly reported
        delivery.receipt = f"❌ couldn't download {url[:80]}: {exc}"
        return delivery
    # Canonical download service, video-organ strategy: the ladder
    # above is the strategy, the service is the contract every door
    # shares (quality/size vocabulary included). Injected fakes keep
    # their historical call shape through the video_fn seam.
    from .download_service import DownloadRequest, download_media

    def _video_fn(req, dest_dir, cap):
        return download_video(
            req.url, dest_dir, info=req.info,
            progress_event=req.progress_event, progress=req.progress,
            download_fn=download_fn, compress_fn=compress_fn,
            cap_bytes=cap, quality=quality)

    svc = download_media(
        DownloadRequest(
            url=url, want="video", quality=quality, dest_dir=dest,
            delivery="send" if send is not None else "save",
            size_policy=("none" if cap == 0 else size_policy),
            max_bytes=(None if cap == 0 else cap),
            info=info, progress_event=progress_event,
            progress=progress, route="video",
            source_door="video_organ"),
        video_fn=_video_fn)
    result = VideoResult(
        ok=svc.ok, path=svc.path, title=svc.title,
        size_bytes=svc.size_bytes,
        duration_s=float(svc.duration_s or 0),
        downscaled=svc.downscaled,
        format_label=str(svc.metadata.get("format_label") or ""),
        attempts=list(svc.attempts),
        errors=[] if svc.ok else [svc.likely_cause or svc.failure],
        hint=svc.hint or ("" if svc.ok else svc.likely_cause))
    delivery.path = result.path
    delivery.title = result.title
    delivery.size_bytes = result.size_bytes
    delivery.downscaled = result.downscaled
    if not result.ok:
        note = result.hint or (result.errors[-1] if result.errors
                               else "download failed")
        lines = [f"❌ couldn't download {url[:80]}:", f"  {note}"]
        if result.path:
            lines.append(f"  saved at {result.path}")
        if result.attempts:
            lines.append(f"  tried: {'; '.join(result.attempts)}")
        delivery.receipt = "\n".join(lines)
        return delivery
    size_mb = result.size_bytes / 1048576
    if send is None:
        delivery.ok = True
        delivery.receipt = (f"🎬 saved {result.title} — {size_mb:.1f} MB "
                            f"at {result.path}")
        return delivery
    try:
        sent, send_error = send(result.path, result.title)
    except Exception as exc:  # noqa: BLE001 - a broken sender is a
        # failed delivery, never a crash
        sent, send_error = False, str(exc)
    if not sent:
        delivery.receipt = (
            f"❌ downloaded “{result.title}” but couldn't send it: "
            f"{send_error} (it's saved at {result.path})")
        return delivery
    delivery.ok = True
    delivery.sent = True
    delivery.cleaned = cleanup_video(result.path)
    note = (" (shrunk to fit the 50 MB cap)"
            if result.downscaled else "")
    delivery.receipt = f"🎬 {result.title}{note}"
    return delivery
