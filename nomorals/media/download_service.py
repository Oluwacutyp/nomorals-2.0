"""Canonical download service — ONE request/result contract, every door.

Before this module three engines disagreed: ``/download`` rode the rich
``fetch_media`` chain, ``/video download`` skipped platform routing and
quality, ``/aio`` refused generic sites, the NL brain path had its own
organ (and a dead ``max_mb=`` fallback that raised ``TypeError``), size
caps were none vs a hard 50 MB vs 200 MB depending on the door, and the
descriptor ``quality_map`` was advertised but never applied.

Now every door builds a :class:`DownloadRequest` and calls
:func:`download_media`, which never raises and delegates to the existing
strategies — it adds the contract, not a second produce path:

* ``fetch`` — :func:`nomorals.media.downloader.fetch_media` (the chain,
  verification, descriptor gates, GIF/image wants);
* ``chain`` — ``MediaDownloader.download`` directly (any-file semantics
  for ``media_download`` / ``media_pipeline``);
* ``tiktok`` / ``instagram`` — the platform routes in
  :mod:`nomorals.media.platforms` (watermark truth, login-wall naming);
* ``spotify`` — identify-only: Spotify serves previews, so the service
  returns the identified metadata with ``failure="spotify_match_required"``
  and the caller (runtime) runs identify-and-match delivery;
* ``video`` — the video organ's format ladder
  (:func:`nomorals.media.video_download.download_video`) with real
  progress counters, for the NL video-delivery path;
* ``raw`` — the yt-dlp seam (:func:`nomorals.tools.media.download`) for
  playlist-all and the coremind save-to-disk fallback.

Unified vocabulary:

* ``want``: video | audio | image | gif | file
* ``quality``: best | 1080p | 720p | 480p | 360p | <height>p (e.g.
  2160p) | custom (with ``format_spec``) — a bare yt-dlp
  format string is also accepted and read as custom.
* ``size_policy``: none | platform | step_down | shrink | document |
  refuse. ``max_bytes=None`` is unlimited; a policy that needs a cap
  and has none uses ``NM_DOWNLOAD_MAX_MB`` or the 50 MB platform cap.
* ``playlist``: single | all, ``playlist_cap=None`` is unlimited.
* ``delivery``: send | save | both — recorded on the request/result;
  the actual send seam stays with the caller (runtime/coremind), the
  service returns path + metadata + ``delivery_hint``.

Defaults come from ``NM_DOWNLOAD_*`` env (WANT, QUALITY, SIZE_POLICY,
MAX_MB — 0/unlimited/none means no cap, PLAYLIST, PLAYLIST_CAP,
DELIVERY, SWARM, TIMEOUT_S, PLATFORM_MAX_MB). An explicitly passed
field always wins over env; ``max_bytes=None`` explicitly means
unlimited even when env sets a cap.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable

from ..core.limits import register_cap
from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "DownloadRequest",
    "DownloadResult",
    "WANTS",
    "SIZE_POLICIES",
    "DELIVERIES",
    "PLATFORM_CAP_BYTES",
    "normalize_quality",
    "quality_format_spec",
    "parse_download_tail",
    "request_from_tail",
    "download_media",
]

WANTS = ("video", "audio", "image", "gif", "file")
SIZE_POLICIES = ("none", "platform", "step_down", "shrink", "document",
                 "refuse")
DELIVERIES = ("send", "save", "both")
ROUTES = ("auto", "fetch", "chain", "raw", "video", "tiktok",
          "instagram", "spotify")

#: Bot-API inline-video cap — the default cap for policies that need
#: one (platform/step_down/shrink/document/refuse) when neither the
#: request nor NM_DOWNLOAD_MAX_MB names a cap.
#: ``NM_MEDIA_DOWNLOAD_PLATFORM_CAP_BYTES``; 0 = unlimited (a
#: request with no cap of its own is truly unbounded — the video
#: organ treats a 0 cap as "no cap" at every enforcement point).
PLATFORM_CAP_BYTES = register_cap(
    "NM_MEDIA_DOWNLOAD_PLATFORM_CAP_BYTES", 50 * 1024 * 1024,
    area="media",
    what="default platform cap for download size policies, bytes",
    protective=True)

_QUALITY_FORMATS = {
    "best": "bestvideo*+bestaudio/best",
    "1080p": "best[height<=1080]",
    "720p": "best[height<=720]",
    "480p": "best[height<=480]",
    "360p": "best[height<=360]",
}
_QUALITY_ALIASES = {
    "max": "best", "highest": "best", "top": "best",
    "uhd": "2160p", "qhd": "1440p",
    "fhd": "1080p", "fullhd": "1080p", "full-hd": "1080p",
    "hd": "720p", "sd": "480p",
}
_HEIGHT_RE = re.compile(r"^(\d{3,4})p?$")
_STEP_DOWN_RUNGS = (1080, 720, 480, 360)

_UNSET: Any = object()


def _env(name: str) -> str:
    return str(os.environ.get(name, "") or "").strip()


def _env_max_bytes() -> int | None:
    raw = _env("NM_DOWNLOAD_MAX_MB").lower()
    if not raw or raw in ("0", "none", "unlimited", "inf", "-1"):
        return None
    try:
        mb = float(raw)
    except ValueError:
        return None
    return int(mb * 1024 * 1024) if mb > 0 else None


def normalize_quality(quality: Any, format_spec: str = ""
                      ) -> tuple[str, str, str]:
    """``(label, format_spec, error)`` for any quality spelling.

    ``best``/``1080p``/…/``<height>p``/aliases (4k, hd…) normalize to a
    label with its ladder spec; ``custom`` or a raw yt-dlp selector
    (contains ``[``, ``+``, ``/`` or starts best/worst) is custom and
    carries the spec verbatim. Unknown spellings return an error
    naming the vocabulary — never a silent downgrade.
    """
    spec = str(format_spec or "").strip()
    q = str(quality or "").strip().lower()
    if spec:
        return (q if q and q != "custom" else "custom"), spec, ""
    if not q or q == "best":
        return "best", _QUALITY_FORMATS["best"], ""
    if q in _QUALITY_ALIASES:
        q = _QUALITY_ALIASES[q]
    if q in _QUALITY_FORMATS:
        return q, _QUALITY_FORMATS[q], ""
    m = _HEIGHT_RE.match(q)
    if m:
        height = int(m.group(1))
        return f"{height}p", f"best[height<={height}]", ""
    if q == "custom":
        return "", "", ("quality 'custom' needs a format_spec "
                        "(a yt-dlp format selector)")
    if any(ch in q for ch in "[+/") or q.startswith(("best", "worst")):
        return "custom", str(quality).strip(), ""
    return "", "", (f"unknown quality {quality!r} — I offer best, "
                    "1080p, 720p, 480p, 360p, any <height>p, or a "
                    "custom yt-dlp format_spec")


def quality_format_spec(label: str,
                        quality_map: dict[str, str] | None = None,
                        *, want: str = "video") -> str:
    """The yt-dlp spec for *label* — the descriptor's own
    ``quality_map`` wins over the shared ladder (the advertised map
    is now the applied map)."""
    qmap = {str(k).lower(): str(v)
            for k, v in (quality_map or {}).items() if v}
    if want == "audio":
        return qmap.get("audio", "bestaudio/best")
    if label in qmap:
        return qmap[label]
    _label, spec, _err = normalize_quality(label)
    return spec


@dataclass
class DownloadRequest:
    """One download ask, door-independent. ``None`` fields resolve
    from ``NM_DOWNLOAD_*`` env in ``__post_init__``; explicit values
    (including ``max_bytes=None`` = unlimited) always win."""

    url: str = ""
    want: str | None = None            # video|audio|image|gif|file
    quality: str | None = None         # best|1080p|…|<height>p|custom
    format_spec: str = ""              # custom yt-dlp selector
    dest_dir: str | Path | None = None
    context: Any = field(default=None, repr=False, compare=False)
    delivery: str | None = None        # send|save|both (caller sends)
    size_policy: str | None = None     # none|platform|step_down|…
    max_bytes: int | None = _UNSET     # None = unlimited
    playlist: str | None = None        # single|all
    playlist_cap: int | None = _UNSET  # None = unlimited
    swarm: bool | None = None
    swarm_min_bytes: int | None = None
    timeout: float | None = None
    gif_seconds: float = 10.0
    gif_width: int = 480
    route: str = "auto"
    platform: str = ""                 # "" = detect from URL
    page_url: str = ""
    info: dict | None = field(default=None, repr=False, compare=False)
    progress_event: Callable | None = field(
        default=None, repr=False, compare=False)
    progress: Callable | None = field(
        default=None, repr=False, compare=False)
    source_door: str = ""              # /download, brain, cli… (audit)
    #: Internal during-transfer fetch cap, set ONLY by the
    #: step_down retry rung (see _fetch_cap_bytes).  Not a policy
    #: knob: callers name caps through max_bytes/size_policy.
    fetch_max_bytes: int | None = field(
        default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.want is None:
            self.want = _env("NM_DOWNLOAD_WANT").lower() or "video"
        if self.quality is None:
            self.quality = _env("NM_DOWNLOAD_QUALITY").lower() or "best"
        if self.delivery is None:
            self.delivery = _env("NM_DOWNLOAD_DELIVERY").lower() or "save"
        if self.size_policy is None:
            self.size_policy = (
                _env("NM_DOWNLOAD_SIZE_POLICY").lower() or "none")
        if self.max_bytes is _UNSET:
            self.max_bytes = _env_max_bytes()
        if self.playlist is None:
            self.playlist = _env("NM_DOWNLOAD_PLAYLIST").lower() or "single"
        if self.playlist_cap is _UNSET:
            raw = _env("NM_DOWNLOAD_PLAYLIST_CAP")
            try:
                cap = int(raw) if raw else 0
            except ValueError:
                cap = 0
            self.playlist_cap = cap if cap > 0 else None
        if self.swarm is None:
            self.swarm = _env("NM_DOWNLOAD_SWARM").lower() in (
                "1", "true", "yes", "on")
        if self.timeout is None:
            try:
                self.timeout = float(_env("NM_DOWNLOAD_TIMEOUT_S") or 1800.0)
            except ValueError:
                self.timeout = 1800.0
        self.want = str(self.want or "video").strip().lower()
        if self.want in ("photo", "picture"):
            self.want = "image"
        self.delivery = str(self.delivery or "save").strip().lower()
        self.size_policy = str(
            self.size_policy or "none").strip().lower().replace("-", "_")
        self.playlist = str(self.playlist or "single").strip().lower()
        self.route = str(self.route or "auto").strip().lower()

    @property
    def audio_only(self) -> bool:
        return self.want == "audio"

    def cap_bytes(self) -> int | None:
        """The cap this request enforces, or None (unlimited)."""
        if self.size_policy == "none":
            return None
        if self.max_bytes:
            return int(self.max_bytes)
        env_cap = _env_max_bytes()
        if env_cap:
            return env_cap
        raw = _env("NM_DOWNLOAD_PLATFORM_MAX_MB")
        if raw:
            try:
                mb = float(raw)
            except ValueError:
                mb = 0.0
            if mb == 0:
                return None  # explicit 0 = unlimited (house convention)
            if mb > 0:
                return int(mb * 1024 * 1024)
        return PLATFORM_CAP_BYTES

    def summary(self) -> dict[str, Any]:
        label, spec, _err = normalize_quality(self.quality,
                                              self.format_spec)
        return {
            "url": self.url, "want": self.want, "quality": label,
            "format_spec": spec, "delivery": self.delivery,
            "size_policy": self.size_policy,
            "max_bytes": self.max_bytes, "playlist": self.playlist,
            "playlist_cap": self.playlist_cap, "swarm": bool(self.swarm),
            "route": self.route, "source_door": self.source_door,
        }


def _fetch_cap_bytes(req: DownloadRequest) -> int | None:
    """The cap enforced DURING transfer for this run, or None.

    Deliberately narrower than :meth:`DownloadRequest.cap_bytes`:
    only ``refuse`` (the file will be rejected over cap anyway, so
    fetching past it is pure waste) and a ``step_down`` *retry*
    rung (``fetch_max_bytes``, set by ``_apply_size_policy``)
    cap the fetch itself.  Every other policy keeps its shipped
    shape: ``none``/explicit-unlimited fetches uncapped (H-22),
    ``platform``/``document`` need the oversize file to deliver
    as a document, ``shrink`` needs it to downscale, and the
    ``step_down`` first fetch needs it as the shrink fallback /
    best-oversize evidence.  Their caps stay post-download."""
    if req.fetch_max_bytes:
        return int(req.fetch_max_bytes)
    if req.size_policy == "refuse":
        return req.cap_bytes()
    return None


#: Markers a during-transfer cap abort leaves in a stage/failure
#: text (kit/swarm ``size_cap``, yt-dlp ``max-filesize``, core
#: HttpClient's body-cap error).  Used to name a refuse-policy
#: cap abort ``size_cap`` instead of a generic download failure.
_SIZE_CAP_MARKERS = (
    "size_cap", "max-filesize", "max_filesize",
    "exceeds cap", "exceeds the cap", "body exceeds",
    "larger than max", "over the cap",
)


def _looks_like_size_cap(result: DownloadResult) -> bool:
    text = " ".join(
        [result.failure or "", result.likely_cause or ""]
        + list(result.attempts or [])
        + list(result.stages or [])).lower()
    return any(marker in text for marker in _SIZE_CAP_MARKERS)


@dataclass
class DownloadResult:
    """The outcome of :func:`download_media` — never raises."""

    ok: bool = False
    url: str = ""
    path: str = ""
    paths: list[str] = field(default_factory=list)
    title: str = ""
    kind: str = ""              # video|audio|image|file — what landed
    format: str = ""            # landed extension
    size_bytes: int = 0
    duration_s: float | None = None
    service: str = ""
    platform: str = ""
    route: str = ""             # strategy that ran
    want: str = "video"
    quality: str = "best"
    format_spec: str = ""       # spec actually applied
    size_policy: str = "none"
    max_bytes: int | None = None
    over_cap: bool = False
    delivery: str = "save"
    delivery_hint: str = ""     # video|audio|image|document|save
    downscaled: bool = False
    watermarked: bool | None = None
    licence: str = ""
    service_health: str = ""
    failure: str = ""
    likely_cause: str = ""
    hint: str = ""
    stages: list[str] = field(default_factory=list)
    attempts: list[str] = field(default_factory=list)
    offered_formats: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    seconds: float = 0.0
    #: yt-dlp fetch provenance carried from the landing stage
    #: (guarded_extract / ytdlp_internal + residual …).  "" when
    #: the strategy stamped none — never invented.
    fetch_route: str = ""
    source_route: str = ""
    extraction_route: str = ""
    extraction_proxy: str = ""
    extraction_residual: str = ""
    residual_reason: str = ""
    ssrf_residual: str = ""
    provenance: str = ""       # plain one-line rendering, or ""

    @property
    def bytes(self) -> int:  # raw-seam spelling compat
        return self.size_bytes

    def to_dict(self) -> dict[str, Any]:
        from dataclasses import asdict

        return asdict(self)


# ── shared tail parser (every chat/CLI door) ─────────────────────────

_TAIL_WANTS = {"video": "video", "audio": "audio", "--audio": "audio",
               "-a": "audio", "image": "image", "photo": "image",
               "picture": "image", "gif": "gif", "file": "file"}


def parse_download_tail(tail: str, *, default_want: str | None = None
                        ) -> dict[str, Any]:
    """Parse ``<url> [want] [quality] [--swarm] [--playlist all]
    [--max-mb N] [--size-policy P] [--format SPEC]`` door-independently.

    Returns request kwargs (``url`` plus only what the tail actually
    named, so env defaults still apply to the rest). The URL is the
    first http(s) token; unknown words are left in ``rest`` for the
    caller to judge.
    """
    words = str(tail or "").split()
    out: dict[str, Any] = {"url": "", "rest": []}
    if default_want:
        out["want"] = default_want
    i = 0
    while i < len(words):
        word = words[i]
        low = word.lower()
        if low.startswith(("http://", "https://")) and not out["url"]:
            out["url"] = word.rstrip(").,")
        elif low in _TAIL_WANTS:
            out["want"] = _TAIL_WANTS[low]
        elif low in ("swarm", "--swarm"):
            out["swarm"] = True
        elif low in ("best", "1080p", "720p", "480p", "360p",
                     "1440p", "2160p") or re.fullmatch(r"\d{3,4}p", low):
            out["quality"] = low
        elif low in ("--playlist", "playlist") and i + 1 < len(words):
            out["playlist"] = words[i + 1].lower()
            i += 1
        elif low in ("--all", "all") and out.get("playlist") is None \
                and i > 0 and words[i - 1].lower() in ("playlist",):
            out["playlist"] = "all"
        elif low == "--max-mb" and i + 1 < len(words):
            try:
                mb = float(words[i + 1])
                out["max_bytes"] = (int(mb * 1024 * 1024)
                                    if mb > 0 else None)
            except ValueError:
                out["rest"].append(word)
            i += 1
        elif low == "--size-policy" and i + 1 < len(words):
            out["size_policy"] = words[i + 1].lower().replace("-", "_")
            i += 1
        elif low == "--format" and i + 1 < len(words):
            out["format_spec"] = words[i + 1]
            out["quality"] = "custom"
            i += 1
        elif low in ("--document", "document"):
            out["size_policy"] = "document"
        else:
            out["rest"].append(word)
        i += 1
    return out


def request_from_tail(tail: str, *, source_door: str = "",
                      default_want: str | None = None,
                      **overrides: Any) -> DownloadRequest:
    """Build the canonical request from a door's tail text."""
    parsed = parse_download_tail(tail, default_want=default_want)
    parsed.pop("rest", None)
    parsed.update(overrides)
    return DownloadRequest(source_door=source_door, **parsed)


# ── strategies ────────────────────────────────────────────────────────

def _kind_of(path: str, fallback: str = "") -> str:
    ext = Path(path or "").suffix.lower()
    if ext in (".mp4", ".webm", ".mkv", ".mov", ".m4v", ".avi"):
        return "video"
    if ext in (".mp3", ".m4a", ".ogg", ".opus", ".wav", ".flac", ".aac"):
        return "audio"
    if ext in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif", ".bmp"):
        return "image"
    return fallback or "file"


def _stamp_provenance(result: DownloadResult, source: Any) -> None:
    """Carry sanitized fetch provenance onto the service result."""
    from .downloader import clean_provenance, provenance_line

    for name, value in clean_provenance(source).items():
        setattr(result, name, value)
    result.provenance = provenance_line(result)


def _fill_file_facts(result: DownloadResult, path: str) -> None:
    result.path = path or ""
    if path and path not in result.paths:
        result.paths = [path] + [p for p in result.paths if p != path]
    result.format = Path(path or "").suffix.lstrip(".").lower()
    if not result.kind:
        result.kind = _kind_of(path)
    if not result.size_bytes and path:
        try:
            result.size_bytes = Path(path).stat().st_size
        except OSError:
            result.size_bytes = 0


def _run_fetch(req: DownloadRequest, result: DownloadResult,
               fetch_fn: Callable | None) -> DownloadResult:
    if fetch_fn is None:
        from .downloader import fetch_media as fetch_fn  # type: ignore
    want = "video" if req.want == "file" else req.want
    label, spec, _err = normalize_quality(req.quality, req.format_spec)
    # Only a custom spec is forced; a ladder label lets fetch_media
    # apply the descriptor quality_map for that label.
    forced = spec if label == "custom" else ""
    fetch_cap = _fetch_cap_bytes(req)
    out = fetch_fn(
        req.url, want=want, quality=label, context=req.context,
        dest_dir=req.dest_dir, timeout=req.timeout,
        gif_seconds=req.gif_seconds, gif_width=req.gif_width,
        swarm=bool(req.swarm), swarm_min_bytes=req.swarm_min_bytes,
        format_spec=forced, page_url=req.page_url,
        **({"max_bytes": fetch_cap} if fetch_cap else {}))
    result.ok = bool(getattr(out, "ok", False))
    result.service = str(getattr(out, "service", "") or "")
    result.title = str(getattr(out, "title", "") or "")
    result.kind = str(getattr(out, "kind", "") or "")
    result.duration_s = getattr(out, "duration_s", None)
    result.licence = str(getattr(out, "licence", "") or "")
    result.service_health = str(getattr(out, "service_health", "") or "")
    result.failure = str(getattr(out, "failure", "") or "")
    result.likely_cause = str(getattr(out, "likely_cause", "") or "")
    result.hint = str(getattr(out, "hint", "") or "")
    result.stages = list(getattr(out, "stages", []) or [])
    result.offered_formats = list(
        getattr(out, "offered_formats", []) or [])
    result.format_spec = str(getattr(out, "format_spec", "") or spec)
    result.size_bytes = int(getattr(out, "size_bytes", 0) or 0)
    _fill_file_facts(result, str(getattr(out, "path", "") or ""))
    if getattr(out, "gif_source", ""):
        result.metadata["gif_source"] = out.gif_source
    _stamp_provenance(result, out)
    return result


def _run_chain(req: DownloadRequest, result: DownloadResult,
               chain_fn: Callable | None) -> DownloadResult:
    label, spec, _err = normalize_quality(req.quality, req.format_spec)
    if req.want == "audio":
        spec = "bestaudio/best"
    result.format_spec = spec
    if chain_fn is not None:
        report = chain_fn(req)
    else:
        from .downloader import MediaDownloader

        fetch_cap = _fetch_cap_bytes(req)
        report = MediaDownloader(req.context).download(
            req.url, dest_dir=req.dest_dir,
            audio_only=req.want == "audio", format_spec=spec,
            page_url=req.page_url, timeout=req.timeout,
            swarm=bool(req.swarm), swarm_min_bytes=req.swarm_min_bytes,
            **({"max_bytes": fetch_cap} if fetch_cap else {}))
    result.ok = bool(getattr(report, "ok", False))
    result.title = str(getattr(report, "title", "") or "")
    result.service = str(getattr(report, "extractor", "") or "")
    result.size_bytes = int(getattr(report, "size_bytes", 0) or 0)
    failure = getattr(report, "failure", "")
    result.failure = str(getattr(failure, "value", failure) or "")
    if result.ok:
        result.failure = ""
    result.likely_cause = str(getattr(report, "likely_cause", "") or "")
    result.hint = str(getattr(report, "hint", "") or "")
    tried = getattr(report, "tried", None)
    result.stages = list(tried()) if callable(tried) else []
    # Per-leg detail rides along: the chat refusal renders attempts,
    # and a stage's note ("proxy pool unavailable …") or error is
    # the honest account of that leg — dropping it left bare stage
    # names. ANSI-stripped and capped like DownloadReport.summary.
    from ..core.text import strip_ansi

    attempts: list[str] = []
    for stage in getattr(report, "stages", []) or []:
        detail = (getattr(stage, "error", "")
                  or getattr(stage, "note", "") or "")
        if not detail:
            continue
        proxy = getattr(stage, "proxy", "") or ""
        label = str(getattr(stage, "stage", "") or "stage")
        if proxy:
            label += f" [proxy {proxy}]"
        attempts.append(
            f"{label} — {strip_ansi(str(detail))[:160]}")
    result.attempts = attempts
    _stamp_provenance(result, report)
    _fill_file_facts(result, str(getattr(report, "path", "") or ""))
    return result


def _run_platform(req: DownloadRequest, result: DownloadResult,
                  platform_fn: Callable | None) -> DownloadResult:
    from .downloader import MediaDownloader
    from .platforms import fetch_instagram, fetch_tiktok

    # Residual (named): the platform fetchers take no during-
    # transfer cap in this slice — refuse/step_down-retry caps on
    # this route stay post-download in _apply_size_policy.
    downloader = MediaDownloader(req.context)
    if platform_fn is not None:
        out = platform_fn(req, downloader)
    elif result.platform == "tiktok":
        out = fetch_tiktok(req.url, downloader=downloader,
                           dest_dir=req.dest_dir,
                           audio_only=req.want == "audio")
    else:
        out = fetch_instagram(req.url, downloader=downloader,
                              dest_dir=req.dest_dir)
    result.ok = bool(getattr(out, "ok", False))
    result.title = str(getattr(out, "title", "") or "")
    result.size_bytes = int(getattr(out, "size_bytes", 0) or 0)
    dur = float(getattr(out, "duration", 0) or 0)
    result.duration_s = dur or None
    result.watermarked = getattr(out, "watermarked", None)
    result.attempts = list(getattr(out, "attempts", []) or [])
    result.metadata["platform_route"] = str(getattr(out, "route", "") or "")
    if getattr(out, "wall", ""):
        result.metadata["wall"] = out.wall
    if not result.ok:
        result.failure = "platform_fetch_failed"
        result.likely_cause = str(getattr(out, "failure", "") or
                                  "the platform fetch failed")
    _fill_file_facts(result, str(getattr(out, "path", "") or ""))
    if req.want == "audio" and result.ok:
        result.kind = "audio"
    return result


def _run_spotify(req: DownloadRequest, result: DownloadResult,
                 spotify_fn: Callable | None) -> DownloadResult:
    """Identify-only strategy: Spotify's own audio is previews, so a
    landed file here would be a lie. The caller matches in full."""
    if spotify_fn is not None:
        return spotify_fn(req, result)
    from . import spotify_meta as sm

    ref = sm.parse_spotify_ref(req.url)
    if ref is None:
        result.failure = "spotify_unidentified"
        result.likely_cause = "that doesn't look like a Spotify link"
        return result
    kind, sid = ref
    meta = sm.fetch_spotify_meta(kind, sid)
    if meta is None:
        result.failure = "spotify_unidentified"
        result.likely_cause = ("couldn't identify that Spotify link — "
                               "it may be dead or region-locked")
        return result
    result.title = str(getattr(meta, "name", "") or "")
    result.kind = "audio"
    result.failure = "spotify_match_required"
    result.likely_cause = (
        "Spotify itself serves only previews — the full track must be "
        "matched from a downloadable source")
    result.metadata.update({
        "spotify_kind": kind, "spotify_id": sid,
        "artist": str(getattr(meta, "artist", "") or ""),
        "duration_s": float(getattr(meta, "duration_s", 0) or 0),
        "tracks": [{"title": t.title, "artist": t.artist,
                    "duration_s": t.duration_s, "query": t.query}
                   for t in (getattr(meta, "tracks", None) or [])],
    })
    return result


def _run_video_organ(req: DownloadRequest, result: DownloadResult,
                     video_fn: Callable | None) -> DownloadResult:
    from .video_download import download_video, user_video_dir

    cap = req.cap_bytes() or PLATFORM_CAP_BYTES
    dest = req.dest_dir
    if dest is None:
        dest = user_video_dir(".", "anon")
    label, _spec, _err = normalize_quality(req.quality, req.format_spec)
    if video_fn is not None:
        out = video_fn(req, dest, cap)
    else:
        out = download_video(
            req.url, dest, info=req.info,
            progress_event=req.progress_event, progress=req.progress,
            cap_bytes=cap, quality=label)
    result.ok = bool(getattr(out, "ok", False))
    result.title = str(getattr(out, "title", "") or "")
    result.size_bytes = int(getattr(out, "size_bytes", 0) or 0)
    dur = float(getattr(out, "duration_s", 0) or 0)
    result.duration_s = dur or None
    result.downscaled = bool(getattr(out, "downscaled", False))
    result.attempts = list(getattr(out, "attempts", []) or [])
    result.metadata["format_label"] = str(
        getattr(out, "format_label", "") or "")
    if not result.ok:
        errors = list(getattr(out, "errors", []) or [])
        result.failure = "video_download_failed"
        result.likely_cause = str(getattr(out, "hint", "") or
                                  (errors[-1] if errors
                                   else "the video download failed"))
        result.hint = str(getattr(out, "hint", "") or "")
    _fill_file_facts(result, str(getattr(out, "path", "") or ""))
    if result.ok:
        result.kind = "video"
    return result


def _run_raw(req: DownloadRequest, result: DownloadResult,
             raw_fn: Callable | None) -> DownloadResult:
    label, spec, _err = normalize_quality(req.quality, req.format_spec)
    if req.want == "audio":
        spec = "bestaudio/best"
    result.format_spec = spec
    dest = req.dest_dir
    if dest is None:
        dest = Path("data/downloads")
    try:
        if raw_fn is not None:
            out = raw_fn(req, dest)
        else:
            from ..tools import media as media_tools

            fetch_cap = _fetch_cap_bytes(req)
            out = media_tools.download(
                req.url, dest, format_spec=spec,
                audio_only=req.want == "audio", timeout=req.timeout,
                progress=req.progress,
                progress_event=req.progress_event,
                playlist=req.playlist, playlist_cap=req.playlist_cap,
                **({"max_bytes": fetch_cap} if fetch_cap else {}))
    except Exception as exc:  # noqa: BLE001 - named, never raised
        # The raw seam raises (MediaError); the service contract
        # never does.  Keep the cause text so _apply_size_policy
        # can name a refuse cap abort size_cap, and an SSRF
        # refusal keeps its ssrf_block name.
        result.ok = False
        result.failure = ("ssrf_block" if "ssrf_block" in str(exc)
                          else "raw_download_failed")
        result.likely_cause = str(exc)[:300]
        return result
    out = out or {}
    result.ok = bool(out.get("path"))
    result.title = str(out.get("title") or "")
    result.service = str(out.get("extractor") or "")
    result.size_bytes = int(out.get("bytes") or out.get("size_bytes") or 0)
    result.paths = [str(p) for p in (out.get("paths") or []) if p]
    if not result.ok:
        result.failure = "raw_download_failed"
        result.likely_cause = str(out.get("error") or
                                  "the download produced no file")
    _stamp_provenance(result, out)
    _fill_file_facts(result, str(out.get("path") or ""))
    return result


def _choose_route(req: DownloadRequest, platform: str) -> str:
    if req.route != "auto":
        return req.route
    if req.playlist == "all":
        return "raw"
    label, _spec, _err = normalize_quality(req.quality, req.format_spec)
    plain = label == "best" and not req.swarm
    if platform == "spotify":
        return "spotify"
    if platform == "tiktok" and plain and req.want in ("video", "audio"):
        return "tiktok"
    if platform == "instagram" and plain and req.want == "video":
        return "instagram"
    return "fetch"


# ── size policy ───────────────────────────────────────────────────────

def _apply_size_policy(req: DownloadRequest, result: DownloadResult,
                       rerun: Callable[[DownloadRequest], DownloadResult]
                       ) -> DownloadResult:
    cap = req.cap_bytes()
    result.max_bytes = cap if req.size_policy != "none" else req.max_bytes
    if not result.ok or not result.path:
        # A refuse fetch capped during transfer aborts before a
        # file lands — that IS the size_cap verdict, named as
        # such, not a generic download failure.  (When the file
        # did land oversize, the post-download refuse below
        # keeps its shipped shape, path included.)
        if req.size_policy == "refuse" and cap \
                and _looks_like_size_cap(result):
            result.failure = "size_cap"
            result.over_cap = True
            result.likely_cause = (
                f"over the {(cap or 0) / 1048576:g} MB cap "
                "(size_policy=refuse) — fetch stopped at the cap, "
                "nothing delivered")
            result.hint = ("ask for a lower quality, raise the cap, "
                           "or use size_policy=document")
        return result
    size = result.size_bytes or 0
    if not size:
        try:
            size = result.size_bytes = Path(result.path).stat().st_size
        except OSError:
            size = 0
    over = bool(cap and size > cap)
    result.over_cap = over
    if req.size_policy == "none":
        result.over_cap = bool(req.max_bytes and size > req.max_bytes)
        return result
    if not over:
        if req.size_policy == "document":
            result.delivery_hint = "document"
        return result
    mb = size / 1048576
    cap_mb = (cap or 0) / 1048576
    if req.size_policy in ("platform", "document"):
        # The file is fine; only the inline-media shape is not.
        result.delivery_hint = "document"
        result.metadata["size_note"] = (
            f"{mb:.1f} MB — over the {cap_mb:g} MB inline cap, "
            "so it goes as a document")
        return result
    if req.size_policy == "refuse":
        result.ok = False
        result.failure = "size_cap"
        result.likely_cause = (
            f"downloaded {mb:.1f} MB — over the {cap_mb:g} MB cap "
            f"(size_policy=refuse); it's saved at {result.path}")
        result.hint = ("ask for a lower quality, raise the cap, or "
                       "use size_policy=document")
        return result
    if req.size_policy == "shrink":
        from .video_download import downscale_to_fit

        shrunk, note = downscale_to_fit(result.path, cap or PLATFORM_CAP_BYTES)
        if shrunk:
            result.downscaled = True
            result.size_bytes = Path(shrunk).stat().st_size
            result.over_cap = False
            result.attempts.append(f"shrink — ok ({note})")
            _fill_file_facts(result, shrunk)
            return result
        result.ok = False
        result.failure = "size_cap"
        result.likely_cause = (
            f"downloaded {mb:.1f} MB and shrinking did not fit the "
            f"{cap_mb:g} MB cap ({note}); it's saved at {result.path}")
        result.hint = "ask for a lower quality or size_policy=document"
        return result
    if req.size_policy == "step_down":
        label, _spec, _err = normalize_quality(req.quality,
                                               req.format_spec)
        current = 10 ** 9
        m = _HEIGHT_RE.match(label)
        if m:
            current = int(m.group(1))
        best_over = result
        for rung in _STEP_DOWN_RUNGS:
            if rung >= current:
                continue
            # The retry rung fetches WITH the cap during transfer
            # (fetch_max_bytes — the one step_down fetch that is
            # capped; the first fetch stayed uncapped so the
            # oversize original remains the shrink fallback).  A
            # rung that aborts at the cap simply falls to the
            # next rung below.
            retry = rerun(replace(
                req, quality=f"{rung}p", format_spec="",
                size_policy="none", max_bytes=None,
                fetch_max_bytes=cap))
            retry.attempts = (list(result.attempts)
                              + [f"step_down {rung}p — "
                                 f"{retry.size_bytes / 1048576:.1f} MB"])
            if retry.ok and retry.size_bytes and cap \
                    and retry.size_bytes <= cap:
                retry.size_policy = req.size_policy
                retry.max_bytes = cap
                retry.over_cap = False
                # The oversize original is superseded.
                try:
                    if best_over.path and best_over.path != retry.path:
                        Path(best_over.path).unlink(missing_ok=True)
                except OSError:
                    pass
                return retry
            if retry.ok and retry.path:
                if best_over.path and best_over.path != retry.path:
                    try:
                        Path(best_over.path).unlink(missing_ok=True)
                    except OSError:
                        pass
                best_over = retry
        # Last rung: shrink the smallest oversize file we hold.
        shrunk_req = replace(req, size_policy="shrink")
        shrunk = _apply_size_policy(shrunk_req, best_over, rerun)
        if shrunk.ok:
            shrunk.size_policy = req.size_policy
            return shrunk
        best_over.ok = False
        best_over.size_policy = req.size_policy
        best_over.max_bytes = cap
        best_over.over_cap = True
        best_over.failure = "size_cap"
        best_over.likely_cause = (
            f"even stepped down it is "
            f"{best_over.size_bytes / 1048576:.1f} MB — over the "
            f"{cap_mb:g} MB cap; it's saved at {best_over.path}")
        best_over.hint = "use size_policy=document to send it anyway"
        return best_over
    return result


# ── the service ───────────────────────────────────────────────────────

def download_media(req: DownloadRequest, *,
                   fetch_fn: Callable | None = None,
                   chain_fn: Callable | None = None,
                   platform_fn: Callable | None = None,
                   spotify_fn: Callable | None = None,
                   video_fn: Callable | None = None,
                   raw_fn: Callable | None = None) -> DownloadResult:
    """Run one canonical download. Never raises.

    The ``*_fn`` seams are the injection points tests drive; production
    leaves them None and the real strategies run.
    """
    started = time.perf_counter()
    if not isinstance(req, DownloadRequest):
        req = DownloadRequest(url=str(req or ""))
    label, spec, quality_err = normalize_quality(req.quality,
                                                  req.format_spec)
    result = DownloadResult(
        url=req.url or "", want=req.want, quality=label or req.quality,
        format_spec=spec, size_policy=req.size_policy,
        max_bytes=req.max_bytes, delivery=req.delivery)

    def _refuse(failure: str, cause: str, hint: str = "") -> DownloadResult:
        result.failure = failure
        result.likely_cause = cause
        result.hint = hint
        result.seconds = round(time.perf_counter() - started, 2)
        return result

    try:
        url = (req.url or "").strip()
        if not url or not url.lower().startswith(
                ("http://", "https://", "spotify:")):
            return _refuse(
                "not_a_link",
                "not a link I can fetch — paste an http(s) link to media")
        if req.want not in WANTS:
            return _refuse(
                "unknown_want",
                f"unknown format {req.want!r} — I can fetch "
                f"{', '.join(WANTS)}")
        if quality_err:
            return _refuse("unknown_quality", quality_err)
        if req.size_policy not in SIZE_POLICIES:
            return _refuse(
                "unknown_size_policy",
                f"unknown size_policy {req.size_policy!r} — "
                f"{', '.join(SIZE_POLICIES)}")
        if req.playlist not in ("single", "all"):
            return _refuse(
                "unknown_playlist",
                f"unknown playlist {req.playlist!r} — single|all")
        if req.delivery not in DELIVERIES:
            return _refuse(
                "unknown_delivery",
                f"unknown delivery {req.delivery!r} — "
                f"{', '.join(DELIVERIES)}")
        if req.route not in ROUTES:
            return _refuse(
                "unknown_route",
                f"unknown route {req.route!r} — {', '.join(ROUTES)}")

        platform = req.platform
        if not platform:
            try:
                from .platforms import detect_platform

                platform = detect_platform(url)
            except Exception as exc:  # noqa: BLE001 - detection is garnish
                _log.debug("download_service detect failed: %s", exc)
                platform = ""
        result.platform = platform
        route = _choose_route(req, platform)
        if req.playlist == "all" and route in ("fetch", "chain"):
            route = "raw"  # only the raw seam speaks playlists
        result.route = route

        def _run_once(r: DownloadRequest) -> DownloadResult:
            sub = DownloadResult(
                url=r.url, want=r.want, quality=label,
                format_spec=spec, size_policy=r.size_policy,
                max_bytes=r.max_bytes, delivery=r.delivery,
                platform=platform, route=route)
            if route == "fetch":
                return _run_fetch(r, sub, fetch_fn)
            if route == "chain":
                return _run_chain(r, sub, chain_fn)
            if route in ("tiktok", "instagram"):
                sub.platform = route
                return _run_platform(r, sub, platform_fn)
            if route == "spotify":
                return _run_spotify(r, sub, spotify_fn)
            if route == "video":
                return _run_video_organ(r, sub, video_fn)
            return _run_raw(r, sub, raw_fn)

        result = _run_once(req)
        result.platform = platform or result.platform
        result.route = route
        result.delivery = req.delivery
        # The video organ already ladders/shrinks against its cap;
        # re-applying step_down would download twice.
        if route != "video":
            result = _apply_size_policy(req, result, _run_once)
        else:
            cap = req.cap_bytes()
            result.max_bytes = cap
            result.over_cap = bool(
                cap and result.size_bytes > cap)
        if result.ok and not result.delivery_hint:
            result.delivery_hint = (
                result.kind if result.kind in ("video", "audio", "image")
                else "save" if req.delivery == "save" else "document")
        result.seconds = round(time.perf_counter() - started, 2)
        return result
    except Exception as exc:  # noqa: BLE001 - the never-raises contract
        _log.warning("download_media failed for %s: %s",
                     (req.url or "")[:80], exc)
        return _refuse("download_failed",
                       f"the download failed: {type(exc).__name__}: {exc}")
