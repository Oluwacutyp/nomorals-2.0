"""Media downloading.

Primary path is ``yt-dlp`` — the only realistic way to cover ~1800 sites, whose
extractors change weekly and are not worth reimplementing. Fallback path is a
direct HTTP download with resume, which covers direct file links and any site that
serves media without extraction.

If neither is available the tool says so clearly rather than failing obscurely,
because "yt-dlp is not installed" is a one-line fix and an agent should report it
as such.
"""

from __future__ import annotations

import contextlib
import datetime
import json
import math
import re
import shutil
import subprocess
import time
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable

from ..compat import available, load_optional, which
from ..core.errors import MediaError, ToolError
from ..core.http import validate_public_url
from ..core.logging_setup import get_logger
from ..core.policy import Capability

__all__ = ["download", "probe", "register"]

_log = get_logger(__name__)

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._ -]+")


def _positive_cap(max_bytes: int | None) -> int | None:
    """A named cap, or None (unlimited — H-22: no new default cap).

    Only a positive ``max_bytes`` is threaded to a fetcher; None/0/
    negative means the caller named no cap and every backend keeps
    its shipped unlimited behaviour."""
    try:
        cap = int(max_bytes) if max_bytes else 0
    except (TypeError, ValueError):
        return None
    return cap if cap > 0 else None


#: Bounded live capture (slice 10).  A live stream has no finite
#: file, so the guarded route captures a named window from the
#: live edge instead of handing bytes to yt-dlp's unbounded
#: internal downloader.  Default window applies when the caller
#: names none; the hard ceiling refuses garbage/absurd windows
#: by field before any egress, never echoes the value.
_LIVE_CAPTURE_DEFAULT_S = 120.0
_LIVE_CAPTURE_MAX_S = 3600.0


def _valid_live_seconds(live_seconds: float | None) -> float:
    """Live capture window seconds; None = bounded default."""
    if live_seconds is None:
        return _LIVE_CAPTURE_DEFAULT_S
    if isinstance(live_seconds, bool) \
            or not isinstance(live_seconds, (int, float)) \
            or not (0 < float(live_seconds)
                    <= _LIVE_CAPTURE_MAX_S):
        raise MediaError(
            "bad_input: live_seconds must be a positive number "
            f"of seconds up to {_LIVE_CAPTURE_MAX_S:g}")
    return float(live_seconds)


def _guard_fetch_url(url: str) -> None:
    """Refuse a URL yt-dlp must never see, before any backend runs.

    A leading ``-`` is option injection into the yt-dlp CLI argv
    (the ``--`` before the URL is the structural fix; this is
    defence in depth with a named refusal).  The initial URL then
    goes through core's SSRF validation
    (:func:`nomorals.core.http.validate_public_url` — one SSRF
    implementation, no fetch): a private/loopback/link-local
    initial URL is refused named ``ssrf_block`` and never reaches
    yt-dlp.  Residual, named not hidden: extractor-discovered /
    redirect URLs *inside* yt-dlp are not SSRF-checked (yt-dlp
    offers no hook) — only the initial URL is checked here."""
    if str(url or "").lstrip().startswith("-"):
        raise MediaError(
            "ssrf_block: invalid_url: URL must not start with '-' "
            "(yt-dlp option injection refused)")
    try:
        validate_public_url(url)
    except MediaError:
        raise
    except Exception as exc:  # noqa: BLE001 - named refusal, not a crash
        raise MediaError(f"ssrf_block: {exc}") from exc


#: Extraction-egress bounds (slice 7).  yt-dlp's own page/API
#: fetches happen inside the extractor: the initial URL is
#: SSRF-checked and an explicit proxy is threaded, but yt-dlp
#: offers no hook to SSRF-check extractor-discovered or redirect
#: URLs, and no wall-clock cap on the python API.  What IS
#: controllable is bounded here: per-socket timeout (hardened
#: opts / CLI flag), retry counts on every backend, the CLI
#: extraction wall + JSON size, and garbage refusal before any
#: egress.  The uncontrollable remainder stays named in result
#: provenance as ``extractor_internal_redirects``.
_EXTRACT_SOCKET_TIMEOUT_S = 30
_EXTRACT_RETRIES = 3
_EXTRACT_CLI_TIMEOUT_S = 120.0
_EXTRACT_JSON_LIMIT = 16 * 1024 * 1024
_URL_IN_TEXT = re.compile(r"https?://\S+")


def _redact_urls(text: str) -> str:
    """Strip URLs (signed queries, credentials) from error text."""
    return _URL_IN_TEXT.sub("[url]", text or "")


def _valid_timeout(timeout: float, field: str = "timeout") -> float:
    if isinstance(timeout, bool) \
            or not isinstance(timeout, (int, float)) \
            or not (0 < float(timeout) <= 86400):
        raise MediaError(
            f"bad_input: {field} must be a positive number")
    return float(timeout)


def _valid_extraction_inputs(url: str, *, proxy: str = "",
                             format_spec: str = "",
                             cookies_file: str = "") -> None:
    """Refuse garbage before any extraction egress, by field.

    Values are never echoed: a credentialed URL or proxy must not
    reach yt-dlp, argv, logs or errors.  Embedded URL credentials
    are refused outright (cookies_file is the credential door);
    proxy credentials are legitimate route auth and are allowed
    but never logged or returned.
    """
    if not isinstance(url, str) or not url.strip() \
            or any(c.isspace() or ord(c) < 32 for c in url):
        raise MediaError("bad_input: url must be a non-empty "
                         "string without whitespace")
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        raise MediaError("bad_input: url is unparseable") from None
    if parts.username or parts.password:
        raise MediaError(
            "bad_input: url must not embed credentials — "
            "use cookies_file")
    if not isinstance(proxy, str) or any(
            c.isspace() or ord(c) < 32 for c in proxy):
        raise MediaError("bad_input: proxy must be a string "
                         "without whitespace")
    if proxy:
        try:
            pp = urllib.parse.urlsplit(proxy)
            _ = pp.port
        except ValueError:
            raise MediaError(
                "bad_input: proxy is unparseable") from None
        if pp.scheme.lower() not in ("http", "https", "socks5",
                                     "socks5h") or not pp.hostname:
            raise MediaError(
                "bad_input: proxy scheme must be http/https/"
                "socks5/socks5h with a host")
    if format_spec and (not isinstance(format_spec, str)
                        or len(format_spec) > 200
                        or format_spec.lstrip().startswith("-")
                        or any(ord(c) < 32 for c in format_spec)):
        raise MediaError("bad_input: format_spec is invalid")
    if not isinstance(cookies_file, str) or any(
            ord(c) < 32 for c in cookies_file):
        raise MediaError("bad_input: cookies_file is invalid")


def _extract_cli_bounds() -> list[str]:
    """Socket/retry bounds for every yt-dlp CLI invocation."""
    return ["--socket-timeout", str(_EXTRACT_SOCKET_TIMEOUT_S),
            "--retries", str(_EXTRACT_RETRIES),
            "--extractor-retries", str(_EXTRACT_RETRIES),
            "--fragment-retries", str(_EXTRACT_RETRIES)]


def _stamp_extraction(result: dict[str, Any], proxy: str,
                      route: str) -> dict[str, Any]:
    """Name the extraction egress route; never the proxy value."""
    result["extraction_route"] = route
    result["extraction_proxy"] = "explicit" if proxy else "ambient"
    if route != "none_direct":
        result["extraction_residual"] = \
            "extractor_internal_redirects"
    return result


def _clean(name: str, limit: int = 120) -> str:
    cleaned = _SAFE_NAME.sub("_", name).strip(" ._")
    return cleaned[:limit] or "media"


#: yt-dlp's HTTP downloader failing to open its prepared filename
#: because the parent directory does not exist.  The prepared name
#: can carry a subdirectory the title/id introduced (on the box's
#: yt-dlp the generic-extractor id is the raw query string of a
#: signed URL), or the directory can have vanished under the
#: download — either way yt-dlp creates no directories itself.
#: Owner report 2026-11-18: a mdundo copy died on exactly this
#: ("unable to open for writing: [Errno 2] No such file or
#: directory").  The group is the file yt-dlp could not open; the
#: caller creates its parent and retries once.
_WRITE_ENOENT_RE = re.compile(
    r"unable to open for writing: \[Errno 2\] No such file or "
    r"directory: '([^']+)'")


def _missing_write_path(text: str) -> str | None:
    """The file yt-dlp could not open for writing, or None.

    Only the missing-parent shape matches: any other failure (a
    403, a timeout, a dead link) is not a directory to create.
    """
    match = _WRITE_ENOENT_RE.search(text or "")
    return match.group(1) if match else None


def _destination_from_stdout(stdout_text: str) -> str | None:
    """The file yt-dlp said it was writing to, or None.

    yt-dlp prints ``[download] Destination: <path>`` BEFORE opening
    the file, so the destination is in stdout even when the open
    failed — the CLI retry uses it to create the missing parent.
    """
    for line in (stdout_text or "").splitlines():
        if "Destination: " in line:
            candidate = line.split("Destination: ", 1)[1].strip()
            if candidate:
                return candidate
    return None


#: Error text shared by every backend when a job cancellation lands.
CANCELLED_MESSAGE = "download cancelled by request"


def _cancel_requested() -> bool:
    """True when the background job running this download was cancelled.

    Cooperative cancellation: the job registry cannot kill threads, so
    download backends poll this at every progress tick and stop
    themselves.  Outside a job context this is always False.
    """
    try:
        from ..core.jobs import current_job

        job = current_job()
        return bool(job is not None
                    and getattr(job, "cancel_requested", False))
    except Exception:  # noqa: BLE001 - cancellation is best-effort
        return False


def _snapshot_dir(target_dir: Path) -> dict[str, tuple[int, int]]:
    """name -> (size, mtime_ns) for every file in *target_dir*.

    Taken before a download starts so the result can be attributed to
    THIS download: the downloads directory is shared and accumulates
    every previous download, so "the largest file in the directory"
    is not evidence about what just landed.
    """
    snap: dict[str, tuple[int, int]] = {}
    try:
        entries = list(target_dir.iterdir())
    except OSError:
        return snap
    for entry in entries:
        try:
            if entry.is_file():
                st = entry.stat()
                snap[entry.name] = (st.st_size, st.st_mtime_ns)
        except OSError:
            continue
    return snap


def _fresh_files(target_dir: Path,
                 before: dict[str, tuple[int, int]]) -> list[Path]:
    """Non-empty files created or changed since the *before* snapshot.

    Recursive: a download whose prepared filename carries a
    subdirectory (the retry that creates a missing parent — owner
    report 2026-11-18) lands one level down, and the top-level scan
    alone would never see it.  The snapshot is name-keyed, so a
    subdir file is fresh when no top-level file of that name matches
    its size + mtime — the same attribution rule as the flat case.
    """
    out: list[Path] = []
    try:
        entries = list(target_dir.rglob("*"))
    except OSError:
        return out
    for entry in entries:
        try:
            if not entry.is_file():
                continue
            st = entry.stat()
        except OSError:
            continue
        if st.st_size <= 0:
            continue
        if before.get(entry.name) != (st.st_size, st.st_mtime_ns):
            out.append(entry)
    return out


def _looks_like_html(head: bytes) -> bool:
    """True when the first bytes are an HTML page, not media.

    The landing check for downloads: a soft-404 / interstitial page
    served with HTTP 200 must never be saved as ``.mp3``/``.mp4``.
    Real media containers (ID3/MP3 frames, ftyp, OggS, RIFF, fLaC)
    never begin with markup, so this cannot false-positive on audio
    or video bytes.
    """
    text = head[:1024].decode("utf-8", errors="replace")
    text = text.lstrip("\ufeff \t\r\n").lower()
    if text.startswith(("<!doctype html", "<html", "<head", "<title",
                        "<body", "<!--")):
        return True
    return "<html" in text[:512] and "<head" in text[:512]


def _looks_like_media(head: bytes) -> bool:
    """True when the first bytes carry a known media-container magic.

    Used to let a real media body win over a wrong ``text/html``
    Content-Type header (some CDNs mislabel everything).
    """
    if head.startswith((b"ID3", b"OggS", b"RIFF", b"fLaC", b"FLV",
                        b"\x1a\x45\xdf\xa3", b"\x30\x26\xb2\x75")):
        return True
    if len(head) >= 8 and head[4:8] == b"ftyp":  # mp4/m4a family
        return True
    # MP3 frame sync: 11 bits set at the start of a frame header.
    return len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0


def probe(url: str, *, timeout: float = 60.0,
          cookies_file: str = "",
          proxy: str = "") -> dict[str, Any]:
    """Fetch metadata without downloading.

    Extraction egress is bounded like download extraction
    (slice 7): initial URL SSRF-checked, explicit ``proxy``
    threaded to BOTH backends, socket/retry bounds, garbage
    refused by field before any egress.
    """
    _valid_extraction_inputs(url, proxy=proxy,
                             cookies_file=cookies_file)
    timeout = _valid_timeout(timeout)
    _guard_fetch_url(url)
    from ..media.cookies import (
        ytdlp_cookie_args_for,
        ytdlp_cookie_opts_for,
        ytdlp_hardened_opts,
    )
    module = load_optional("yt_dlp")
    if module is not None:
        try:
            opts = ytdlp_hardened_opts()
            opts["noplaylist"] = True
            opts.update({"cookiefile": cookies_file} if cookies_file
                        else ytdlp_cookie_opts_for(url))
            opts.update({"retries": _EXTRACT_RETRIES,
                         "extractor_retries": _EXTRACT_RETRIES,
                         "fragment_retries": _EXTRACT_RETRIES})
            if proxy:
                opts["proxy"] = proxy
            with module.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
            return _stamp_extraction(
                _summarize(info), proxy,
                "ytdlp_extract_initial_guarded")
        except MediaError:
            raise
        except Exception as exc:  # noqa: BLE001 - fall through to the CLI
            _log.debug("yt_dlp python API probe failed: %s",
                       type(exc).__name__)
    if which("yt-dlp"):
        try:
            argv = (["yt-dlp", "--dump-single-json", "--no-download",
                     "--no-playlist"] + _extract_cli_bounds()
                    + (["--cookies", cookies_file] if cookies_file
                       else ytdlp_cookie_args_for(url))
                    + (["--proxy", proxy] if proxy else [])
                    + ["--", url])
            completed = subprocess.run(
                argv,
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False,
            )
            if completed.returncode == 0:
                if len(completed.stdout) > _EXTRACT_JSON_LIMIT:
                    raise MediaError(
                        "extract_failed: extraction_response_"
                        "too_large")
                return _stamp_extraction(
                    _summarize(json.loads(completed.stdout)),
                    proxy, "ytdlp_extract_initial_guarded")
        except MediaError:
            raise
        except (subprocess.TimeoutExpired, json.JSONDecodeError, OSError) as exc:
            _log.debug("yt-dlp CLI probe failed: %s",
                       type(exc).__name__)
    raise MediaError("could not probe: install yt-dlp for "
                     "site extraction")


def _summarize(info: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": info.get("id", ""),
        "title": info.get("title", ""),
        "uploader": info.get("uploader") or info.get("channel") or "",
        "duration": float(info.get("duration") or 0),
        "extractor": info.get("extractor_key") or info.get("extractor") or "",
        "webpage_url": info.get("webpage_url", ""),
        "thumbnail": info.get("thumbnail", "") or "",
        "thumbnails": [
            {"url": t.get("url", ""), "width": t.get("width"),
             "height": t.get("height")}
            for t in (info.get("thumbnails") or [])
            if isinstance(t, dict) and t.get("url")],
        "formats": [
            {"format_id": f.get("format_id"), "ext": f.get("ext"),
             "resolution": f.get("resolution"), "filesize": f.get("filesize")}
            for f in (info.get("formats") or [])[-6:]
        ],
    }


def _requested_candidates(info: dict[str, Any]) -> list[dict[str, Any]]:
    requested = info.get("requested_formats")
    if isinstance(requested, list) and requested:
        return [f for f in requested
                if isinstance(f, dict) and f.get("url")]
    if isinstance(info.get("url"), str) and info.get("url"):
        return [info]
    return []


def _check_single_shape(info: dict[str, Any]) -> None:
    if isinstance(info.get("entries"), list):
        raise MediaError(
            "shape_playlist: that link is a playlist, not a single "
            "file — the swarm fetches one file at a time")
    if info.get("is_live"):
        raise MediaError(
            "shape_live: a live stream has no finite file — cap and "
            "resume semantics do not apply")


def _segmented_kind(protocol: str, file_url: str) -> str:
    """'hls'/'dash' when the stream is a segmented manifest, else ''."""
    proto = protocol.lower()
    path = urllib.parse.urlsplit(file_url).path.lower()
    if proto.startswith("m3u8") or path.endswith(".m3u8"):
        return "hls"
    if "dash" in proto or path.endswith(".mpd"):
        return "dash"
    return ""


def _stream_from_format(info: dict[str, Any],
                        chosen: dict[str, Any],
                        role: str = "",
                        segmented_ok: bool = False) -> dict[str, Any]:
    """One extractor-chosen stream, with everything guarded fetch needs.

    ``http_headers`` may carry Cookie/Authorization — secret: never
    logged, never in a result/error/report.  Codec fields are kept
    only to choose a merge container without transcoding.
    """
    file_url = str(chosen.get("url") or "")
    protocol = str(chosen.get("protocol")
                   or info.get("protocol") or "")
    segmented = _segmented_kind(protocol, file_url)
    if segmented and not segmented_ok:
        raise MediaError(
            "shape_segmented: a segmented playlist (HLS/DASH), not "
            "a single file — yt-dlp speaks those natively")
    headers = chosen.get("http_headers") or info.get("http_headers")
    clean_headers = ({str(k): str(v) for k, v in headers.items()
                      if k and v} if isinstance(headers, dict) else {})

    def _size(key: str) -> int | None:
        # A merged stream must not inherit the info-level total:
        # both streams inheriting it would double-count the cap.
        raw = chosen.get(key) if role else (
            chosen.get(key) or info.get(key))
        try:
            value = int(raw or 0)
        except (TypeError, ValueError):
            return None
        return value if value > 0 else None

    return {
        "url": file_url,
        "title": str(info.get("title") or ""),
        "uploader": str(info.get("uploader")
                        or info.get("channel") or ""),
        "ext": str(chosen.get("ext") or ("" if role
                                         else info.get("ext") or "")),
        "extractor": str(info.get("extractor_key")
                         or info.get("extractor") or ""),
        "http_headers": clean_headers,
        "filesize": _size("filesize"),
        "filesize_approx": _size("filesize_approx"),
        "protocol": protocol,
        "format_id": str(chosen.get("format_id") or ""),
        "vcodec": str(chosen.get("vcodec") or ""),
        "acodec": str(chosen.get("acodec") or ""),
        "role": role,
        "segmented": segmented if segmented_ok else "",
    }


def _pick_file_url(info: dict[str, Any]) -> dict[str, Any]:
    """Pick the single direct file URL out of yt-dlp info.

    Raises :class:`MediaError` naming the reason when there is no
    single file to fetch: a playlist, separate video+audio streams
    that need a merge, a segmented (HLS/DASH) playlist, or an info
    dict with no URL at all.  The swarm fetches ONE file; merged
    streams belong to :func:`_pick_download_plan`, not the swarm.
    """
    _check_single_shape(info)
    candidates = _requested_candidates(info)
    if not candidates:
        raise MediaError(
            "shape_no_url: the extractor returned no file URL")
    if len(candidates) > 1:
        raise MediaError(
            "shape_merged_streams: separate video and audio streams "
            "need merging — the swarm cannot merge them")
    return _stream_from_format(info, candidates[0])


_AUDIO_EXTS = {"aac", "aiff", "alac", "flac", "m4a", "mp3", "oga",
               "ogg", "opus", "wav", "weba"}
_VIDEO_EXTS = {"avi", "m4v", "mkv", "mov", "mp4", "webm"}


def _stream_role(chosen: dict[str, Any]) -> str:
    """Classify one requested format as video, audio, or unknown."""
    def _codec(key: str) -> str:
        value = str(chosen.get(key) or "").strip().lower()
        return "" if value in ("", "none") else value

    vcodec = _codec("vcodec")
    acodec = _codec("acodec")
    if vcodec and not acodec:
        return "video"
    if acodec and not vcodec:
        return "audio"
    if vcodec and acodec:
        return "combined"
    ext = str(chosen.get("ext") or "").strip().lower()
    if ext in _AUDIO_EXTS:
        return "audio"
    if ext in _VIDEO_EXTS:
        return "video"
    return "unknown"


def _pick_merged_streams(
        info: dict[str, Any], *, live: bool = False,
        live_seconds: float | None = None) -> dict[str, Any]:
    """Pick exactly one video + one audio stream for guarded merge.

    Slice 3 closes the common best-quality shape without letting
    yt-dlp fetch bytes: both stream URLs are resolved extract-only,
    fetched through the guarded kit, and merged locally.  Anything
    else (more than two streams, two of one role, a combined stream
    beside another, segmented streams) keeps its named shape
    residual instead of being silently downgraded.
    """
    if not live:
        _check_single_shape(info)
    requested = info.get("requested_formats")
    if isinstance(requested, list) and requested and (
            len(requested) != 2 or any(
                not isinstance(item, dict) or not item.get("url")
                for item in requested)):
        raise MediaError(
            "shape_merged_streams: guarded merge needs exactly one "
            "video and one audio stream, extractor returned "
            f"{len(requested)} requested format(s)")
    candidates = _requested_candidates(info)
    if len(candidates) != 2:
        raise MediaError(
            "shape_merged_streams: guarded merge needs exactly one "
            f"video and one audio stream, extractor returned "
            f"{len(candidates)} stream(s)")
    roles = [_stream_role(candidate) for candidate in candidates]
    if sorted(roles) != ["audio", "video"]:
        raise MediaError(
            "shape_merged_streams: guarded merge needs exactly one "
            "video and one audio stream, extractor returned roles "
            + "+".join(roles))
    streams = [
        _stream_from_format(info, candidate, role,
                            segmented_ok=live)
        for candidate, role in zip(candidates, roles)
    ]
    if live and not all(stream.get("segmented")
                        for stream in streams):
        raise MediaError(
            "shape_live_merged_direct: live merged direct streams "
            "have no segment window to bound guarded capture")
    streams.sort(key=lambda stream: 0 if stream["role"] == "video" else 1)
    plan = {
        "kind": "merged",
        "title": str(info.get("title") or ""),
        "extractor": str(info.get("extractor_key")
                         or info.get("extractor") or ""),
        "streams": streams,
        "format_id": "+".join(
            stream["format_id"] for stream in streams
            if stream["format_id"]),
    }
    if live:
        plan["live"] = True
        plan["live_seconds"] = _valid_live_seconds(live_seconds)
    return plan


def _pick_download_plan(
        info: dict[str, Any],
        live_seconds: float | None = None) -> dict[str, Any]:
    """Pick a single, merged, segmented, or live guarded plan.

    Slice 10/11: a live stream whose chosen format is one
    segmented (HLS/DASH) manifest — or exactly one video + one
    audio segmented manifest — gets a bounded live-capture plan;
    the segmented downloader takes a named window from the live
    edge and merged parts merge locally.  Live direct files keep
    the precise ``shape_live_direct`` residual: the guarded kit
    has no time-bounded streaming capture, and raw HTTP would
    bypass its SSRF/proxy guards, so they are never silently
    downgraded or fetched unbounded.
    """
    window = _valid_live_seconds(live_seconds)
    if isinstance(info.get("entries"), list):
        raise MediaError(
            "shape_playlist: that link is a playlist, not a single "
            "file — the swarm fetches one file at a time")
    candidates = _requested_candidates(info)
    if not candidates:
        raise MediaError(
            "shape_no_url: the extractor returned no file URL")
    if info.get("is_live"):
        if len(candidates) == 2:
            return _pick_merged_streams(
                info, live=True, live_seconds=window)
        if len(candidates) != 1:
            raise MediaError(
                "shape_live_merged_direct: live capture needs one "
                "segmented stream or one video + one audio "
                "segmented pair")
        plan = _stream_from_format(info, candidates[0],
                                   segmented_ok=True)
        if not plan.get("segmented"):
            raise MediaError(
                "shape_live_direct: a live direct file has no "
                "segment window to bound guarded capture")
        plan["kind"] = "segmented"
        plan["live"] = True
        plan["live_seconds"] = window
        return plan
    if len(candidates) == 1:
        plan = _stream_from_format(info, candidates[0],
                                   segmented_ok=True)
        plan["kind"] = "segmented" if plan.get("segmented") else "single"
        return plan
    return _pick_merged_streams(info)


def _guard_resolved(resolved: dict[str, Any]) -> dict[str, Any]:
    """SSRF-check extractor-discovered file URL(s) before any fetch.

    A private/loopback resolved URL refuses named
    ``ssrf_block: resolved_url`` with zero bytes fetched — the
    guarded fetcher would also refuse, earlier + named is the
    point, and the refusal is terminal (never an unguarded
    fallback).  Merged plans guard BOTH streams before either is
    fetched, so a private audio URL cannot hide behind a public
    video URL.
    """
    streams = resolved.get("streams")
    targets = streams if isinstance(streams, list) and streams \
        else [resolved]
    for target in targets:
        role = str(target.get("role") or "")
        label = f"resolved_url[{role}]" if role else "resolved_url"
        try:
            validate_public_url(str(target.get("url") or ""))
        except Exception as exc:  # noqa: BLE001 - named refusal
            raise MediaError(f"ssrf_block: {label}: {exc}") from exc
    return resolved


_SHAPE_CODES = ("shape_playlist", "shape_live_direct",
                "shape_live_merged_direct", "shape_live",
                "shape_no_url", "shape_merged_streams",
                "shape_segmented")


def _shape_code(exc: Exception) -> str:
    text = str(exc)
    for code in _SHAPE_CODES:
        if text.startswith(code + ":"):
            return code
    return ""


def _extract_info(
    url: str,
    *,
    format_spec: str,
    cookies_file: str = "",
    proxy: str = "",
    playlist: bool = False,
    playlist_cap: int | None = None,
    timeout: float = _EXTRACT_CLI_TIMEOUT_S,
) -> dict[str, Any]:
    """Extract yt-dlp info only; never download file bytes here.

    ``playlist=True`` (slice 4) lifts ``noplaylist`` so the info
    carries ``entries``; bytes still never ride yt-dlp — each entry
    is re-resolved and fetched guarded by the caller."""
    _valid_extraction_inputs(url, proxy=proxy,
                             format_spec=format_spec,
                             cookies_file=cookies_file)
    timeout = min(_valid_timeout(timeout),
                  _EXTRACT_CLI_TIMEOUT_S)
    _guard_fetch_url(url)
    from ..media.cookies import (
        ytdlp_cookie_args_for,
        ytdlp_cookie_opts_for,
        ytdlp_hardened_opts,
    )

    last_error: Exception | None = None
    module = load_optional("yt_dlp")
    if module is not None:
        try:
            opts = ytdlp_hardened_opts()
            opts.update({"format": format_spec,
                         "noplaylist": not playlist,
                         "retries": _EXTRACT_RETRIES,
                         "extractor_retries": _EXTRACT_RETRIES,
                         "fragment_retries": _EXTRACT_RETRIES})
            if playlist and playlist_cap:
                opts["playlistend"] = int(playlist_cap)
            opts.update({"cookiefile": cookies_file} if cookies_file
                        else ytdlp_cookie_opts_for(url))
            if proxy:
                opts["proxy"] = proxy
            with module.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
            return info if isinstance(info, dict) else {}
        except MediaError:
            raise
        except Exception as exc:  # noqa: BLE001 - fall through to CLI
            _log.debug("yt_dlp python API resolve failed: %s",
                       type(exc).__name__)
            last_error = exc
    if which("yt-dlp"):
        try:
            playlist_args = (
                ["--yes-playlist"]
                + (["--playlist-end", str(int(playlist_cap))]
                   if playlist_cap else [])
                if playlist else ["--no-playlist"])
            argv = (["yt-dlp", "--dump-single-json", "--no-download",
                     "--format", format_spec]
                    + _extract_cli_bounds() + playlist_args
                    + (["--cookies", cookies_file] if cookies_file
                       else ytdlp_cookie_args_for(url))
                    + (["--proxy", proxy] if proxy else [])
                    + ["--", url])
            completed = subprocess.run(
                argv,
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=timeout, check=False,
            )
            if completed.returncode == 0:
                if len(completed.stdout) > _EXTRACT_JSON_LIMIT:
                    last_error = RuntimeError(
                        "extraction_response_too_large")
                else:
                    info = json.loads(completed.stdout)
                    return info if isinstance(info, dict) else {}
            elif last_error is None:
                last_error = RuntimeError(
                    f"yt-dlp exited {completed.returncode}: "
                    f"{_redact_urls((completed.stderr or '').strip())[:200]}")
        except (subprocess.TimeoutExpired, json.JSONDecodeError,
                OSError) as exc:
            _log.debug("yt-dlp CLI resolve failed: %s",
                       type(exc).__name__)
            last_error = exc
    if last_error is not None:
        raise MediaError(
            "could not resolve a file URL: "
            f"{_redact_urls(str(last_error))[:200]}")
    raise MediaError(
        "could not resolve a file URL: install yt-dlp "
        "for site extraction")


def resolve_file_url(
    url: str,
    *,
    format_spec: str = "bestvideo*+bestaudio/best",
    audio_only: bool = False,
    cookies_file: str = "",
    proxy: str = "",
    timeout: float = _EXTRACT_CLI_TIMEOUT_S,
) -> dict[str, Any]:
    """Resolve *url* to its single direct file URL, without downloading.

    The yt-dlp extract-only seam: python API first, CLI fallback.
    Raises :class:`MediaError` naming the reason when there is no
    single file URL to fetch (playlist, merged streams, segmented
    playlist, no URL, yt-dlp missing).  Never returns a fabricated
    URL.  The swarm keeps this single-file contract unchanged.
    """
    if audio_only:
        format_spec = "bestaudio/best"
    info = _extract_info(
        url, format_spec=format_spec, cookies_file=cookies_file,
        proxy=proxy, timeout=timeout)
    return _guard_resolved(_pick_file_url(info))


def resolve_download_plan(
    url: str,
    *,
    format_spec: str = "bestvideo*+bestaudio/best",
    cookies_file: str = "",
    proxy: str = "",
    timeout: float = _EXTRACT_CLI_TIMEOUT_S,
    live_seconds: float | None = None,
) -> dict[str, Any]:
    """Resolve *url* once to a single or merged guarded plan.

    One extraction serves both shapes, so signed stream URLs come
    from the same extractor answer and a merged shape is not
    extracted twice.  Every resolved stream URL is SSRF-guarded
    before the plan returns.
    """
    info = _extract_info(
        url, format_spec=format_spec, cookies_file=cookies_file,
        proxy=proxy, timeout=timeout)
    return _guard_resolved(_pick_download_plan(
        info, live_seconds=live_seconds))


def _valid_playlist_cap(playlist_cap: int | None) -> int | None:
    """A named playlist item cap, or None; garbage refuses named."""
    if playlist_cap is None:
        return None
    if isinstance(playlist_cap, bool) \
            or not isinstance(playlist_cap, int) \
            or playlist_cap <= 0:
        raise MediaError(
            "bad_input: playlist_cap must be a positive integer "
            "or None")
    return playlist_cap


def _playlist_entries(info: dict[str, Any],
                      playlist_cap: int | None) -> list[dict[str, Any]]:
    """Entry targets from playlist info; never file bytes/URLs signed.

    Each entry keeps only its page URL (``webpage_url`` preferred
    over a possibly-direct ``url``), title and id — the caller
    re-resolves every entry through :func:`resolve_download_plan`,
    so format choice, SSRF guarding and signed-URL freshness are
    per-entry, exactly as a single download.  Unavailable (None),
    nested-playlist and URL-less entries are kept as named-failure
    rows instead of being silently dropped, so the landed/failed
    denominator stays honest.
    """
    entries = info.get("entries")
    if not isinstance(entries, list) or not entries:
        raise MediaError(
            "shape_playlist: extractor returned no playlist entries")
    if playlist_cap:
        entries = entries[:playlist_cap]
    rows: list[dict[str, Any]] = []
    for index, entry in enumerate(entries, 1):
        row: dict[str, Any] = {"index": index, "url": "",
                               "title": "", "id": "", "error": ""}
        if not isinstance(entry, dict):
            row["error"] = "entry_unavailable"
        elif isinstance(entry.get("entries"), list):
            row["error"] = "shape_playlist_nested"
        else:
            target = ""
            for key in ("webpage_url", "original_url", "url"):
                value = entry.get(key)
                if isinstance(value, str) and value.startswith(
                        ("http://", "https://")):
                    target = value
                    break
            row["url"] = target
            row["title"] = str(entry.get("title") or "")
            row["id"] = str(entry.get("id") or "")
            if not target:
                row["error"] = "shape_no_url"
        rows.append(row)
    return rows


def _resolve_playlist_entries(
    url: str, *, format_spec: str, cookies_file: str, proxy: str,
    playlist_cap: int | None,
    timeout: float = _EXTRACT_CLI_TIMEOUT_S,
) -> tuple[str, list[dict[str, Any]]]:
    """Extract playlist entry targets only; fetch nothing."""
    info = _extract_info(
        url, format_spec=format_spec, cookies_file=cookies_file,
        proxy=proxy, playlist=True, playlist_cap=playlist_cap,
        timeout=timeout)
    return (str(info.get("title") or ""),
            _playlist_entries(info, playlist_cap))


def _failure_code(exc: Exception) -> str:
    """Named failure code for a playlist entry; never URL/secret text."""
    text = str(exc)
    head = text.split(":", 1)[0].strip()
    if re.fullmatch(r"[a-z][a-z0-9_]*", head):
        return head
    return "entry_failed"


def _download_guarded_extract(
    url: str, target_dir: Path, resolved: dict[str, Any], *,
    cap: int | None, proxy: str, started: float,
    progress_event: Callable[[int, int | None], None] | None,
    reresolve: Callable[[], dict[str, Any]],
    label: str = "",
) -> dict[str, Any]:
    """Fetch the resolved single file through the guarded kit.

    Phase 2 default route: yt-dlp resolved only; file bytes ride
    ResumeDownloader (SSRF per hop, cap during transfer, extractor
    headers/proxy threaded, header values never logged or
    returned).  Guarded refusals (ssrf_block / size_cap) are
    terminal — falling back to yt-dlp's unguarded downloader after
    one would defeat the claim.  A 403/410 (expired signed URL)
    re-resolves once and retries once, never loops."""
    exact = resolved.get("filesize")
    if cap and isinstance(exact, int) and exact > cap:
        raise MediaError(
            f"size_cap: resolved file is {exact} bytes, over the "
            f"named cap {cap} — refused before fetch")
    from ..media.download_kit import ResumeDownloader
    ext = re.sub(r"[^A-Za-z0-9]", "", str(resolved.get("ext") or ""))[:8]
    stem = str(resolved.get("title") or "media")
    if label:
        stem = f"{stem} - {label}"
    dest = target_dir / (_clean(stem) + ("." + ext if ext else ""))
    current = resolved
    for attempt in (1, 2):
        report = ResumeDownloader().download(
            str(current.get("url") or ""), dest,
            headers=current.get("http_headers") or None,
            proxy=proxy, max_bytes=cap,
            progress=(lambda done, total: progress_event(
                done, total if total else None))
            if progress_event else None)
        if report.ok and dest.is_file() and dest.stat().st_size:
            return {
                "url": url, "path": str(dest), "paths": [str(dest)],
                "bytes": dest.stat().st_size,
                "title": str(current.get("title") or ""),
                "extractor": str(current.get("extractor") or "yt_dlp"),
                "seconds": round(time.perf_counter() - started, 2),
                "fetch_route": "guarded_extract",
                "format_id": str(current.get("format_id") or ""),
                "reresolved": attempt == 2,
                "restarted": bool(getattr(report, "restarted", False)),
            }
        code = str(getattr(report, "error_code", "") or "")
        error = str(getattr(report, "error", "") or "guarded fetch failed")
        if code in ("ssrf_block", "size_cap", "invalid_cap"):
            raise MediaError(f"{code}: {error}")
        if attempt == 1 and ("403" in error or "410" in error):
            current = reresolve()  # fresh signed URL, once
            exact = current.get("filesize")
            if cap and isinstance(exact, int) and exact > cap:
                raise MediaError(
                    f"size_cap: re-resolved file is {exact} bytes, "
                    f"over the named cap {cap} — refused before fetch")
            continue
        raise MediaError(
            f"guarded_extract_failed: {error} — no unguarded "
            "fallback after a guarded fetch failure")
    raise MediaError("guarded_extract_failed: unreachable")  # pragma: no cover


class _SignedUrlExpired(Exception):
    """A guarded stream fetch saw 403/410; re-resolve once."""


def _merge_container(video: dict[str, Any],
                     audio: dict[str, Any]) -> str:
    """Container for ``ffmpeg -c copy``; never transcode silently."""
    def _codec(stream: dict[str, Any], key: str) -> str:
        return str(stream.get(key) or "").strip().lower().split(".")[0]

    vcodec = _codec(video, "vcodec")
    acodec = _codec(audio, "acodec")
    vext = str(video.get("ext") or "").strip().lower()
    aext = str(audio.get("ext") or "").strip().lower()
    if vcodec in ("avc1", "h264", "hevc", "h265", "mp4v") \
            and acodec in ("mp4a", "aac", "mp3", "alac"):
        return "mp4"
    if vcodec in ("vp9", "vp09", "av01") \
            and acodec in ("opus", "vorbis"):
        return "webm"
    if not vcodec and not acodec:
        if vext in ("mp4", "m4v", "mov") and aext in ("m4a", "mp4"):
            return "mp4"
        if vext == "webm" and aext in ("webm", "opus", "weba"):
            return "webm"
    return "mkv"


def _merged_exact_sizes(plan: dict[str, Any]) -> list[int | None]:
    sizes: list[int | None] = []
    for stream in plan.get("streams") or []:
        exact = stream.get("filesize")
        sizes.append(exact if isinstance(exact, int) and exact > 0
                     else None)
    return sizes


def _check_merged_cap(plan: dict[str, Any],
                      cap: int | None) -> None:
    """Exact-size cap precheck for a merged plan.

    Approx sizes never refuse.  A known exact stream already over
    the cap refuses even when the other size is unknown, because
    the second stream can only add bytes.
    """
    if not cap:
        return
    known = sum(size for size in _merged_exact_sizes(plan) if size)
    if known > cap:
        raise MediaError(
            f"size_cap: resolved streams are {known} exact bytes, "
            f"over the named cap {cap} — refused before fetch")


def _check_merged_disk(plan: dict[str, Any],
                       target_dir: Path) -> None:
    """Refuse before fetch when exact parts + merged cannot fit."""
    sizes = _merged_exact_sizes(plan)
    if len(sizes) != 2 or not all(sizes):
        return
    needed = sum(size for size in sizes if size) * 2
    try:
        free = shutil.disk_usage(target_dir).free
    except OSError:
        return
    if free < needed:
        raise MediaError(
            f"disk_space: merged download needs about {needed} "
            f"bytes for parts plus merged file, only {free} free — "
            "refused before fetch")


def _fetch_merged_stream(
    stream: dict[str, Any], dest: Path, *, cap: int | None,
    proxy: str,
    progress: Callable[[int, int | None], None] | None,
) -> Any:
    """Fetch one merged stream through the guarded kit."""
    from ..media.download_kit import ResumeDownloader

    report = ResumeDownloader().download(
        str(stream.get("url") or ""), dest,
        headers=stream.get("http_headers") or None,
        proxy=proxy, max_bytes=cap,
        progress=(lambda done, total: progress(
            done, total if total else None)) if progress else None)
    if report.ok and dest.is_file() and dest.stat().st_size:
        return report
    code = str(getattr(report, "error_code", "") or "")
    error = str(getattr(report, "error", "") or "guarded fetch failed")
    if code in ("ssrf_block", "size_cap", "invalid_cap"):
        raise MediaError(f"{code}: {error}")
    if "403" in error or "410" in error:
        raise _SignedUrlExpired(error)
    raise MediaError(
        f"guarded_extract_failed: {stream.get('role') or 'stream'} "
        f"stream: {error} — no unguarded fallback after a guarded "
        "fetch failure")


def _run_ffmpeg_merge(
    ffmpeg: str, video_path: Path, audio_path: Path, dest: Path,
    *, timeout: float,
) -> None:
    """Merge local parts with stream copy; no network, no transcode."""
    tmp = dest.with_name(dest.stem + ".merge-part" + dest.suffix)
    argv = [ffmpeg, "-nostdin", "-y", "-v", "error",
            "-i", str(video_path), "-i", str(audio_path),
            "-map", "0:v:0", "-map", "1:a:0", "-c", "copy"]
    if dest.suffix.lower() == ".mp4":
        argv += ["-movflags", "+faststart"]
    argv.append(str(tmp))
    try:
        completed = subprocess.run(
            argv, capture_output=True, text=True, encoding="utf-8",
            errors="replace",
            timeout=timeout if timeout and timeout > 0 else 1800.0,
            check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        tmp.unlink(missing_ok=True)
        raise MediaError(
            f"merge_failed: ffmpeg did not complete ({exc}); "
            f"parts kept: {video_path}, {audio_path}") from exc
    if completed.returncode != 0 or not tmp.is_file() \
            or not tmp.stat().st_size:
        detail = " ".join(
            (completed.stderr or "").strip().splitlines())[:300]
        tmp.unlink(missing_ok=True)
        raise MediaError(
            "merge_failed: ffmpeg stream-copy merge failed"
            + (f" ({detail})" if detail else "")
            + f"; parts kept: {video_path}, {audio_path}")
    tmp.replace(dest)


def _download_guarded_merged(
    url: str, target_dir: Path, plan: dict[str, Any], *,
    cap: int | None, proxy: str, started: float, timeout: float,
    progress_event: Callable[[int, int | None], None] | None,
    reresolve: Callable[[], dict[str, Any]],
    label: str = "",
    live_seconds: float | None = None,
) -> dict[str, Any]:
    """Dual-fetch merged streams guarded, then merge locally.

    Slice 3: yt-dlp resolved only; both file-byte fetches ride
    ResumeDownloader (SSRF per hop, remaining-cap budget, extractor
    headers/proxy threaded, header values never logged or
    returned), and ffmpeg merges the local parts with ``-c copy``.
    Guarded refusals and merge failure are terminal — falling back
    to yt-dlp's unguarded downloader after either would defeat the
    claim.  ``ffmpeg_missing`` is raised before any byte is fetched
    so the caller may keep the prior internal route with that
    residual named.  A 403/410 on either stream re-resolves the
    whole plan once and retries once, never loops.
    """
    streams = plan.get("streams")
    if not isinstance(streams, list) or len(streams) != 2 \
            or [s.get("role") for s in streams] != ["video", "audio"]:
        raise MediaError(
            "shape_merged_streams: guarded merge plan must carry "
            "exactly one video and one audio stream")
    live = bool(plan.get("live"))
    window = _valid_live_seconds(
        live_seconds if live_seconds is not None
        else plan.get("live_seconds")) if live else 0.0
    if live and not all(stream.get("segmented")
                        for stream in streams):
        raise MediaError(
            "shape_live_merged_direct: live merged direct streams "
            "have no segment window to bound guarded capture")
    ffmpeg = which("ffmpeg")
    if not ffmpeg:
        raise MediaError(
            "ffmpeg_missing: separate video and audio streams need "
            "ffmpeg to merge locally — refused before guarded fetch")
    _check_merged_cap(plan, cap)
    _check_merged_disk(plan, target_dir)
    video, audio = streams
    container = _merge_container(video, audio)
    stem = str(plan.get("title") or "media")
    if label:
        stem = f"{stem} - {label}"
    base = _clean(stem)
    dest = target_dir / f"{base}.{container}"

    def _part(stream: dict[str, Any]) -> Path:
        ext = re.sub(r"[^A-Za-z0-9]", "",
                     str(stream.get("ext") or ""))[:8] or "bin"
        return target_dir / f"{base}.{stream['role']}.{ext}"

    parts = [_part(video), _part(audio)]
    current = plan
    for attempt in (1, 2):
        current_streams = current.get("streams") or []
        if len(current_streams) != 2:
            raise MediaError(
                "guarded_extract_failed: re-resolved shape changed "
                "away from merged streams — no unguarded fallback")
        exact_sizes = _merged_exact_sizes(current)
        exact_total = sum(exact_sizes) \
            if all(size is not None for size in exact_sizes) else None
        fetched = 0
        reports: list[Any] = []
        part_paths: list[Path] = []
        captured: list[float] = []
        segment_count = 0
        try:
            for stream, part in zip(current_streams, parts):
                remaining = None
                if cap:
                    remaining = cap - fetched
                    if remaining <= 0:
                        raise MediaError(
                            "size_cap: merged streams reached the "
                            f"named cap {cap} before the "
                            f"{stream.get('role')} stream — parts "
                            f"kept: {parts[0]}, {parts[1]}")
                base_fetched = fetched

                def _progress(done: int, _total: int | None,
                              _base: int = base_fetched) -> None:
                    if progress_event is not None:
                        progress_event(_base + done, exact_total)

                if live:
                    role = str(stream.get("role") or "")
                    subplan = {**stream, "kind": "segmented",
                               "title": str(
                                   current.get("title")
                                   or stream.get("title")
                                   or "media"),
                               "live": True,
                               "live_seconds": window}

                    def _stream_reresolve(
                            _role: str = role) -> dict[str, Any]:
                        fresh = reresolve()
                        for candidate in fresh.get("streams") or []:
                            if candidate.get("role") == _role:
                                return {**candidate,
                                        "kind": "segmented",
                                        "title": str(
                                            fresh.get("title")
                                            or "media"),
                                        "live": True,
                                        "live_seconds": window}
                        raise MediaError(
                            "guarded_extract_failed: re-resolved "
                            "live merged shape lost a stream — "
                            "no unguarded fallback")

                    result = _download_guarded_segmented(
                        url, target_dir, subplan, cap=remaining,
                        proxy=proxy, started=started,
                        progress_event=(
                            _progress if progress_event else None),
                        reresolve=_stream_reresolve,
                        label=(f"{label} {role}".strip()),
                        live_seconds=window)
                    part_paths.append(Path(str(result["path"])))
                    captured.append(float(
                        result.get("live_captured_seconds") or 0.0))
                    segment_count += int(
                        result.get("segments") or 0)
                    fetched += int(result.get("bytes") or 0)
                else:
                    report = _fetch_merged_stream(
                        stream, part, cap=remaining, proxy=proxy,
                        progress=_progress if progress_event else None)
                    reports.append(report)
                    part_paths.append(part)
                    fetched += part.stat().st_size
                if cap and fetched > cap:
                    raise MediaError(
                        "size_cap: merged streams exceeded the named "
                        f"cap {cap} — parts kept: {parts[0]}, "
                        f"{parts[1]}")
        except _SignedUrlExpired as exc:
            if attempt == 2:
                raise MediaError(
                    "guarded_extract_failed: signed stream URL "
                    f"expired again ({exc}) — no unguarded fallback"
                ) from exc
            current = reresolve()  # fresh signed URLs, once
            _check_merged_cap(current, cap)
            _check_merged_disk(current, target_dir)
            continue
        _run_ffmpeg_merge(
            ffmpeg, part_paths[0], part_paths[1], dest,
            timeout=timeout)
        for part in part_paths:
            part.unlink(missing_ok=True)
        return {
            "url": url, "path": str(dest), "paths": [str(dest)],
            "bytes": dest.stat().st_size,
            "title": str(current.get("title") or ""),
            "extractor": str(current.get("extractor") or "yt_dlp"),
            "seconds": round(time.perf_counter() - started, 2),
            "fetch_route": ("guarded_extract_live" if live
                            else "guarded_extract_merged"),
            **({"live": True,
                "live_window_seconds": window,
                "live_captured_seconds": (
                    min(captured) if captured else 0.0),
                "segments": segment_count} if live else {}),
            "merged": True,
            "container": container,
            "format_id": str(current.get("format_id") or ""),
            "stream_format_ids": [
                str(stream.get("format_id") or "")
                for stream in current_streams],
            "reresolved": attempt == 2,
            "restarted": any(
                bool(getattr(report, "restarted", False))
                for report in reports),
        }
    raise MediaError("guarded_extract_failed: unreachable")  # pragma: no cover


class _SegmentedUnsupported(MediaError):
    """Segmented shape we name but do not fetch guarded (yet).

    Raised only from manifest parsing, before any segment byte is
    fetched, so the caller may keep yt-dlp's internal route with
    this residual named — the same pre-fetch exception class as
    ``ffmpeg_missing``.  Guarded refusals (SSRF, cap) and guarded
    fetch failures are plain MediaError and stay terminal.
    """


_SEGMENT_LIMIT = 10000
_MANIFEST_LIMIT = 16 * 1024 * 1024


def _unsupported(code: str, detail: str) -> _SegmentedUnsupported:
    return _SegmentedUnsupported(f"{code}: {detail}")


def _hls_attrs(text: str) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for match in re.finditer(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)', text):
        attrs[match.group(1)] = match.group(2).strip('"')
    return attrs


def _live_window_tail(
        media: list[tuple[str, float]],
        window: float) -> tuple[list[str], float]:
    """Tail segments covering *window* seconds from the live edge.

    Segment granularity is the bound: at least the last segment
    always lands, and captured seconds (the real sum) are named
    in provenance rather than pretending the window was exact.
    Unknown (0) durations count as 0 — the caller refuses those
    shapes before here when every duration is unknown.
    """
    chosen: list[tuple[str, float]] = []
    total = 0.0
    for url, duration in reversed(media):
        if chosen and total + duration > window:
            break
        chosen.append((url, duration))
        total += duration
        if total >= window:
            break
    chosen.reverse()
    return [url for url, _ in chosen], total


def _parse_hls(text: str, manifest_url: str,
               live_seconds: float | None = None) -> dict[str, Any]:
    """HLS manifest -> variant URL or ordered segment URLs.

    Master playlists pick the highest-BANDWIDTH variant (first on
    a tie); separate audio renditions, encryption and byte ranges
    are named unsupported, never silently downgraded.  EXT-X-MAP
    init segment leads the list.  Slice 10: a live playlist (no
    ENDLIST) is no longer refused — the tail segments covering
    the bounded ``live_seconds`` window from the live edge are
    returned with ``live``/captured seconds named; a live
    playlist with no EXTINF durations to bound by keeps the
    named ``shape_live`` residual.
    """
    window = _valid_live_seconds(live_seconds)
    lines = [line.strip() for line in text.splitlines()
             if line.strip()]
    if not lines or lines[0] != "#EXTM3U":
        raise _unsupported(
            "shape_segmented_unsupported",
            "manifest is not an HLS playlist")
    variants: list[tuple[int, str]] = []
    init_url = ""
    target_duration = 0.0
    media: list[tuple[str, float]] = []
    pending_bandwidth: int | None = None
    pending_duration = 0.0
    ended = False
    for line in lines[1:]:
        if line.startswith("#EXT-X-STREAM-INF"):
            attrs = _hls_attrs(line.split(":", 1)[1]
                               if ":" in line else "")
            try:
                pending_bandwidth = int(attrs.get("BANDWIDTH") or 0)
            except ValueError:
                pending_bandwidth = 0
        elif line.startswith("#EXT-X-TARGETDURATION"):
            raw = line.split(":", 1)[1] if ":" in line else ""
            try:
                target_duration = max(0.0, float(raw))
            except ValueError:
                target_duration = 0.0
        elif line.startswith("#EXT-X-MEDIA"):
            attrs = _hls_attrs(line.split(":", 1)[1]
                               if ":" in line else "")
            if attrs.get("TYPE") == "AUDIO" and attrs.get("URI"):
                raise _unsupported(
                    "shape_segmented_audio_rendition",
                    "separate HLS audio rendition needs a merge "
                    "the guarded segmented route does not do")
        elif line.startswith("#EXT-X-KEY"):
            attrs = _hls_attrs(line.split(":", 1)[1]
                               if ":" in line else "")
            if attrs.get("METHOD", "NONE") != "NONE":
                raise _unsupported(
                    "shape_segmented_encrypted",
                    "encrypted HLS segments are not fetched "
                    "guarded")
        elif line.startswith("#EXT-X-BYTERANGE"):
            raise _unsupported(
                "shape_segmented_byterange",
                "byte-range HLS segments are not fetched guarded")
        elif line.startswith("#EXT-X-MAP"):
            attrs = _hls_attrs(line.split(":", 1)[1]
                               if ":" in line else "")
            if attrs.get("BYTERANGE"):
                raise _unsupported(
                    "shape_segmented_byterange",
                    "byte-range HLS init segment is not fetched "
                    "guarded")
            if attrs.get("URI") and not init_url:
                init_url = urllib.parse.urljoin(
                    manifest_url, attrs["URI"])
        elif line.startswith("#EXTINF"):
            raw = line.split(":", 1)[1].split(",", 1)[0] \
                if ":" in line else ""
            try:
                pending_duration = max(0.0, float(raw))
            except ValueError:
                pending_duration = 0.0
        elif line.startswith("#EXT-X-ENDLIST"):
            ended = True
        elif line.startswith("#"):
            continue
        elif pending_bandwidth is not None:
            variants.append((pending_bandwidth,
                             urllib.parse.urljoin(manifest_url,
                                                  line)))
            pending_bandwidth = None
        else:
            media.append((urllib.parse.urljoin(manifest_url, line),
                          pending_duration))
            pending_duration = 0.0
    if variants:
        variants.sort(key=lambda item: -item[0])
        return {"variant": variants[0][1], "segments": [],
                "live": False, "captured_seconds": 0.0,
                "live_window_seconds": window}
    if not media:
        raise _unsupported(
            "shape_segmented_unsupported",
            "HLS playlist carries no segments")
    if not ended:
        if not any(duration > 0 for _, duration in media):
            if target_duration <= 0:
                raise _unsupported(
                    "shape_live",
                    "live HLS playlist carries no EXTINF "
                    "durations or TARGETDURATION to bound a "
                    "capture window by")
            # TARGETDURATION is the spec maximum segment
            # duration: tail count bounds the window, captured
            # seconds stay an explicitly named estimate, never
            # presented as measured.
            count = min(len(media), max(
                1, math.ceil(window / target_duration)))
            tail = [url for url, _ in media[-count:]]
            segments = ([init_url] if init_url else []) + tail
            return {"variant": "", "segments": segments,
                    "live": True, "captured_seconds": 0.0,
                    "captured_seconds_estimate":
                        count * target_duration,
                    "duration_basis": "targetduration_estimate",
                    "live_window_seconds": window}
        tail, captured = _live_window_tail(media, window)
        segments = ([init_url] if init_url else []) + tail
        return {"variant": "", "segments": segments,
                "live": True, "captured_seconds": captured,
                "captured_seconds_estimate": 0.0,
                "duration_basis": "extinf",
                "live_window_seconds": window}
    segments = ([init_url] if init_url else []) + \
        [url for url, _ in media]
    if len(segments) > _SEGMENT_LIMIT:
        raise _unsupported(
            "shape_segmented_too_many",
            f"HLS playlist carries {len(segments)} segments, "
            f"over the guarded limit {_SEGMENT_LIMIT}")
    return {"variant": "", "segments": segments, "live": False,
            "captured_seconds": 0.0,
            "live_window_seconds": window}



def _dash_template(template: str, values: dict[str, Any]) -> str:
    def _sub(match: re.Match[str]) -> str:
        name, fmt = match.group(1), match.group(2) or ""
        value = values.get(name, "")
        if fmt.startswith("%") and isinstance(value, int):
            return fmt % value
        return str(value)

    return re.sub(r"\$([A-Za-z]+)(%[^$]*)?\$", _sub, template)


def _iso8601_seconds(text: str) -> float:
    match = re.fullmatch(
        r"P(?:(\d+)D)?T(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?",
        text or "")
    if not match:
        return 0.0
    days, hours, minutes, seconds = match.groups()
    return (int(days or 0) * 86400 + int(hours or 0) * 3600
            + int(minutes or 0) * 60 + float(seconds or 0))


def _dash_ast_epoch(root: Any) -> float | None:
    """availabilityStartTime epoch, or None when absent/garbage."""
    raw = str(root.get("availabilityStartTime") or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.datetime.fromisoformat(
            raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed.timestamp()


def _parse_dash(text: str, manifest_url: str,
                live_seconds: float | None = None,
                now_epoch: float | None = None) -> dict[str, Any]:
    """DASH MPD (single-rendition subset) -> segment URLs.

    SegmentTemplate (timeline or duration) and SegmentList are
    fetched guarded; separate audio/video adaptation sets,
    ContentProtection and SegmentBase are named unsupported.
    Highest-bandwidth representation wins.  Slice 10/11: a
    dynamic (live) MPD captures the bounded tail from the live
    edge.  An open-ended timeline (``r="-1"``) or duration
    template without a presentation duration is bounded only
    when ``availabilityStartTime`` anchors segment availability
    to wall clock (complete segments only, timeShiftBufferDepth
    honoured); without that anchor it keeps the precise named
    residual instead of guessing segment numbers.  SegmentList
    ``duration``/``timescale`` bounds a dynamic list the same
    way; a dynamic shape with no durations at all keeps
    ``shape_live_dash_unknown_duration``.
    """
    window = _valid_live_seconds(live_seconds)
    if now_epoch is None:
        now = time.time()
    elif isinstance(now_epoch, bool) \
            or not isinstance(now_epoch, (int, float)) \
            or not math.isfinite(float(now_epoch)):
        raise _unsupported(
            "shape_segmented_unsupported",
            "DASH live clock is not a finite epoch")
    else:
        now = float(now_epoch)
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        raise _unsupported(
            "shape_segmented_unsupported",
            "manifest is not a DASH MPD") from None

    def _local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    def _children(elem: Any, name: str) -> list[Any]:
        return [child for child in elem if _local(child.tag) == name]

    def _base(elem: Any, parent_base: str) -> str:
        bases = _children(elem, "BaseURL")
        if bases and (bases[0].text or "").strip():
            return urllib.parse.urljoin(
                parent_base, bases[0].text.strip())
        return parent_base

    dynamic = root.get("type") == "dynamic"
    periods = _children(root, "Period")
    if len(periods) != 1:
        raise _unsupported(
            "shape_segmented_unsupported",
            f"DASH manifest carries {len(periods)} periods")
    period = periods[0]
    adaptations = _children(period, "AdaptationSet")
    if len(adaptations) != 1:
        raise _unsupported(
            "shape_segmented_audio_rendition",
            "separate DASH adaptation sets need a merge the "
            "guarded segmented route does not do")
    adaptation = adaptations[0]
    for elem in root.iter():
        if _local(elem.tag) == "ContentProtection":
            raise _unsupported(
                "shape_segmented_encrypted",
                "ContentProtection DASH segments are not fetched "
                "guarded")
    representations = _children(adaptation, "Representation")
    if not representations:
        raise _unsupported(
            "shape_segmented_unsupported",
            "DASH adaptation set carries no representation")

    def _bandwidth(rep: Any) -> int:
        try:
            return int(rep.get("bandwidth") or 0)
        except ValueError:
            return 0

    rep = max(representations, key=_bandwidth)
    base = _base(rep, _base(adaptation, _base(
        period, _base(root, manifest_url))))
    values = {"RepresentationID": rep.get("id") or "",
              "Bandwidth": _bandwidth(rep)}
    segments: list[tuple[str, float]] = []
    init_url = ""
    ast = _dash_ast_epoch(root)
    period_start = _iso8601_seconds(period.get("start") or "")
    buffer_depth = _iso8601_seconds(
        root.get("timeShiftBufferDepth") or "")

    def _url(template: str, extra: dict[str, Any]) -> str:
        return urllib.parse.urljoin(
            base, _dash_template(template, {**values, **extra}))

    def _add(template: str, extra: dict[str, Any],
             duration_s: float = 0.0) -> None:
        segments.append((_url(template, extra), duration_s))

    def _live_result(tail: list[str], captured: float,
                     basis: str = "segment_durations"
                     ) -> dict[str, Any]:
        return {"variant": "",
                "segments": ([init_url] if init_url else []) + tail,
                "live": True, "captured_seconds": captured,
                "captured_seconds_estimate": 0.0,
                "duration_basis": basis,
                "live_window_seconds": window}

    def _tail_count(seg_seconds: float, available: int) -> int:
        count = max(1, math.ceil(window / seg_seconds))
        if buffer_depth > 0:
            count = min(count, max(
                1, math.ceil(buffer_depth / seg_seconds)))
        return min(available, count)

    template_elem = None
    for holder in (rep, adaptation, period):
        found = _children(holder, "SegmentTemplate")
        if found:
            template_elem = found[0]
            break
    list_elem = None
    for holder in (rep, adaptation, period):
        found = _children(holder, "SegmentList")
        if found:
            list_elem = found[0]
            break
    if template_elem is not None:
        media = template_elem.get("media") or ""
        if not media:
            raise _unsupported(
                "shape_segmented_unsupported",
                "DASH SegmentTemplate carries no media template")
        if template_elem.get("initialization"):
            init_url = _url(
                template_elem.get("initialization") or "", {})
        try:
            start = int(template_elem.get("startNumber") or 1)
            timescale = int(template_elem.get("timescale") or 1)
            duration = int(template_elem.get("duration") or 0)
        except ValueError:
            raise _unsupported(
                "shape_segmented_unsupported",
                "DASH SegmentTemplate numbers are not integers"
            ) from None
        if timescale <= 0:
            raise _unsupported(
                "shape_segmented_unsupported",
                "DASH SegmentTemplate timescale is not positive")
        timelines = _children(template_elem, "SegmentTimeline")
        if timelines:
            entries: list[tuple[int, int, int | None]] = []
            for entry in _children(timelines[0], "S"):
                try:
                    repeat = int(entry.get("r") or 0)
                    seg_duration = int(entry.get("d") or 0)
                    entry_t = (int(entry.get("t"))
                               if entry.get("t") else None)
                except ValueError:
                    raise _unsupported(
                        "shape_segmented_unsupported",
                        "DASH SegmentTimeline numbers are not "
                        "integers") from None
                entries.append((repeat, seg_duration, entry_t))
            open_ended = any(repeat < 0 for repeat, _, _ in entries)
            if open_ended:
                if not dynamic or len(entries) < 1 \
                        or entries[-1][0] >= 0 \
                        or entries[-1][1] <= 0:
                    raise _unsupported(
                        "shape_live_dash_open_timeline",
                        "open-ended DASH SegmentTimeline cannot "
                        "enumerate a bounded live window guarded")
                if ast is None:
                    raise _unsupported(
                        "shape_live_dash_open_timeline",
                        "open-ended DASH SegmentTimeline without "
                        "availabilityStartTime cannot anchor a "
                        "bounded live window guarded")
                prior_count = 0
                clock = 0
                for repeat, seg_duration, entry_t in entries[:-1]:
                    if entry_t is not None:
                        clock = entry_t
                    prior_count += repeat + 1
                    clock += (repeat + 1) * seg_duration
                repeat, seg_duration, entry_t = entries[-1]
                if entry_t is not None:
                    clock = entry_t
                elapsed = now - ast - period_start
                complete = math.floor(
                    (elapsed * timescale - clock) / seg_duration)
                if complete <= 0:
                    raise _unsupported(
                        "shape_live_dash_open_timeline",
                        "open-ended DASH live edge has no "
                        "complete segment yet")
                seg_seconds = seg_duration / timescale
                count = _tail_count(seg_seconds, complete)
                first = complete - count
                tail = [
                    _url(media, {
                        "Number": start + prior_count + offset,
                        "Time": clock + offset * seg_duration})
                    for offset in range(first, complete)]
                return _live_result(tail, count * seg_seconds)
            total_count = sum(repeat + 1
                              for repeat, _, _ in entries)
            if not dynamic and total_count > _SEGMENT_LIMIT:
                raise _unsupported(
                    "shape_segmented_too_many",
                    f"DASH manifest carries {total_count} "
                    f"segments, over the guarded limit "
                    f"{_SEGMENT_LIMIT}")
            if dynamic:
                # Generate only the bounded tail, however long
                # the finite timeline enumerates: count the tail
                # from the live edge arithmetically, then emit
                # just those segments in timeline order.
                take_total = 0
                chosen_seconds = 0.0
                for repeat, seg_duration, _ in reversed(entries):
                    seg_seconds = (seg_duration / timescale
                                   if seg_duration > 0 else 0.0)
                    take = 0
                    while take < repeat + 1:
                        if take_total and seg_seconds > 0 and \
                                chosen_seconds + seg_seconds \
                                > window:
                            break
                        take += 1
                        chosen_seconds += seg_seconds
                        if chosen_seconds >= window:
                            break
                    take_total += take
                    if chosen_seconds >= window:
                        break
                ordered: list[tuple[str, float]] = []
                skip = total_count - take_total
                seen = 0
                clock = 0
                for repeat, seg_duration, entry_t in entries:
                    if entry_t is not None:
                        clock = entry_t
                    entry_count = repeat + 1
                    first = max(0, skip - seen)
                    for offset in range(first, entry_count):
                        ordered.append((
                            _url(media, {
                                "Number": start + seen + offset,
                                "Time": clock
                                + offset * seg_duration}),
                            seg_duration / timescale
                            if seg_duration > 0 else 0.0))
                    seen += entry_count
                    clock += entry_count * seg_duration
                if not ordered or not any(
                        dur > 0 for _, dur in ordered):
                    raise _unsupported(
                        "shape_live_dash_unknown_duration",
                        "dynamic DASH manifest carries no "
                        "segment durations to bound a capture "
                        "window by")
                return _live_result(
                    [url for url, _ in ordered],
                    sum(dur for _, dur in ordered))
            number = start
            clock = 0
            for repeat, seg_duration, entry_t in entries:
                if entry_t is not None:
                    clock = entry_t
                for _ in range(repeat + 1):
                    _add(media, {"Number": number, "Time": clock},
                         seg_duration / timescale)
                    number += 1
                    clock += seg_duration
        elif duration > 0:
            seg_seconds = duration / timescale
            total = _iso8601_seconds(
                root.get("mediaPresentationDuration") or "")
            if dynamic:
                counts: list[int] = []
                if total > 0:
                    counts.append(math.ceil(
                        total * timescale / duration))
                if ast is not None:
                    elapsed = now - ast - period_start
                    counts.append(math.floor(
                        elapsed * timescale / duration))
                if not counts:
                    raise _unsupported(
                        "shape_live_dash_open_timeline",
                        "dynamic DASH duration template without "
                        "a presentation duration or "
                        "availabilityStartTime cannot enumerate "
                        "a bounded live window guarded")
                available = min(counts)
                if available <= 0:
                    raise _unsupported(
                        "shape_live_dash_open_timeline",
                        "dynamic DASH live edge has no complete "
                        "segment yet")
                count = _tail_count(seg_seconds, available)
                first = available - count
                tail = [
                    _url(media, {
                        "Number": start + offset,
                        "Time": offset * duration})
                    for offset in range(first, available)]
                return _live_result(tail, count * seg_seconds)
            if total <= 0:
                raise _unsupported(
                    "shape_segmented_unsupported",
                    "DASH duration template without a presentation "
                    "duration")
            count = int(-(-total * timescale // duration))
            if count > _SEGMENT_LIMIT:
                raise _unsupported(
                    "shape_segmented_too_many",
                    f"DASH manifest carries {count} segments, "
                    f"over the guarded limit {_SEGMENT_LIMIT}")
            for offset in range(count):
                _add(media, {"Number": start + offset,
                             "Time": offset * duration},
                     seg_seconds)
        else:
            raise _unsupported(
                "shape_segmented_unsupported",
                "DASH SegmentTemplate carries neither timeline "
                "nor duration")
    elif list_elem is not None:
        try:
            list_timescale = int(
                list_elem.get("timescale") or 1)
            list_duration = int(list_elem.get("duration") or 0)
        except ValueError:
            raise _unsupported(
                "shape_segmented_unsupported",
                "DASH SegmentList numbers are not integers"
            ) from None
        seg_seconds = (list_duration / list_timescale
                       if list_duration > 0
                       and list_timescale > 0 else 0.0)
        for init in _children(list_elem, "Initialization"):
            if init.get("sourceURL") and not init_url:
                init_url = urllib.parse.urljoin(
                    base, init.get("sourceURL") or "")
        for seg in _children(list_elem, "SegmentURL"):
            if seg.get("mediaRange"):
                raise _unsupported(
                    "shape_segmented_byterange",
                    "byte-range DASH segments are not fetched "
                    "guarded")
            if seg.get("media"):
                segments.append((urllib.parse.urljoin(
                    base, seg.get("media") or ""), seg_seconds))
    else:
        raise _unsupported(
            "shape_segmented_unsupported",
            "DASH manifest carries neither SegmentTemplate nor "
            "SegmentList")
    if not segments:
        raise _unsupported(
            "shape_segmented_unsupported",
            "DASH manifest carries no segments")
    if dynamic:
        if not any(duration > 0 for _, duration in segments):
            raise _unsupported(
                "shape_live_dash_unknown_duration",
                "dynamic DASH manifest carries no segment "
                "durations to bound a capture window by")
        tail, captured = _live_window_tail(segments, window)
        return _live_result(tail, captured)
    urls = ([init_url] if init_url else []) + \
        [url for url, _ in segments]
    if len(urls) > _SEGMENT_LIMIT:
        raise _unsupported(
            "shape_segmented_too_many",
            f"DASH manifest carries {len(urls)} segments, "
            f"over the guarded limit {_SEGMENT_LIMIT}")
    return {"variant": "", "segments": urls, "live": False,
            "captured_seconds": 0.0,
            "live_window_seconds": window}


def _fetch_guarded_bytes(
    url: str, dest: Path, *, cap: int | None, proxy: str,
    headers: dict[str, str],
) -> int:
    """One guarded-kit fetch to *dest*; named terminal refusals."""
    from ..media.download_kit import ResumeDownloader

    report = ResumeDownloader().download(
        url, dest, headers=headers or None, proxy=proxy,
        max_bytes=cap)
    if report.ok and dest.is_file() and dest.stat().st_size:
        return dest.stat().st_size
    code = str(getattr(report, "error_code", "") or "")
    error = str(getattr(report, "error", "") or "guarded fetch failed")
    if code in ("ssrf_block", "size_cap", "invalid_cap"):
        raise MediaError(f"{code}: {error}")
    if "403" in error or "410" in error:
        raise _SignedUrlExpired(error)
    raise MediaError(
        f"guarded_extract_failed: {error} — no unguarded "
        "fallback after a guarded fetch failure")


def _download_guarded_segmented(
    url: str, target_dir: Path, plan: dict[str, Any], *,
    cap: int | None, proxy: str, started: float,
    progress_event: Callable[[int, int | None], None] | None,
    progress_segments: Callable[[int, int], None] | None = None,
    reresolve: Callable[[], dict[str, Any]],
    label: str = "",
    live_seconds: float | None = None,
) -> dict[str, Any]:
    """Guarded HLS/DASH: manifest + every segment via the kit.

    Slice 5: yt-dlp resolved only the manifest URL.  The manifest
    (and HLS variant) and every segment ride ResumeDownloader
    with extractor headers/proxy threaded (values never logged or
    returned); every segment URL is SSRF-guarded before the first
    segment fetch, the named cap is a remaining-bytes budget
    across segments, and parts concatenate locally in order
    (init segment first — TS and fMP4 both concatenate).  Named
    unsupported shapes (encrypted, byte-range, separate audio
    rendition, unbounded live) raise before segment bytes so
    the caller
    may keep the internal route residual-named; SSRF/cap/fetch
    failures are terminal.  A 403/410 re-resolves once.
    """
    window = _valid_live_seconds(
        live_seconds if live_seconds is not None
        else plan.get("live_seconds"))
    kind = str(plan.get("segmented") or "")
    if kind not in ("hls", "dash"):
        raise MediaError(
            "shape_segmented: segmented plan must name hls or dash")
    exact = plan.get("filesize")
    if cap and isinstance(exact, int) and exact > cap:
        raise MediaError(
            f"size_cap: resolved file is {exact} bytes, over the "
            f"named cap {cap} — refused before fetch")
    stem = str(plan.get("title") or "media")
    if label:
        stem = f"{stem} - {label}"
    base = _clean(stem)
    current = plan
    for attempt in (1, 2):
        headers = current.get("http_headers") or {}
        manifest_url = str(current.get("url") or "")
        manifest_dest = target_dir / f"{base}.manifest-part"
        part_dest = target_dir / f"{base}.segmented-part"
        try:
            _fetch_guarded_bytes(
                manifest_url, manifest_dest,
                cap=_MANIFEST_LIMIT, proxy=proxy, headers=headers)
            text = manifest_dest.read_text(
                encoding="utf-8", errors="replace")
            parsed = (_parse_hls(text, manifest_url,
                                 live_seconds=window)
                      if kind == "hls"
                      else _parse_dash(text, manifest_url,
                                       live_seconds=window))
            if parsed["variant"]:
                variant_url = parsed["variant"]
                try:
                    validate_public_url(variant_url)
                except Exception as exc:  # noqa: BLE001
                    raise MediaError(
                        f"ssrf_block: resolved_url[variant]: {exc}"
                    ) from exc
                _fetch_guarded_bytes(
                    variant_url, manifest_dest,
                    cap=_MANIFEST_LIMIT, proxy=proxy,
                    headers=headers)
                text = manifest_dest.read_text(
                    encoding="utf-8", errors="replace")
                parsed = _parse_hls(text, variant_url,
                                    live_seconds=window)
                if parsed["variant"]:
                    raise _unsupported(
                        "shape_segmented_unsupported",
                        "nested HLS master playlists are not "
                        "fetched guarded")
            segment_urls = parsed["segments"]
            for segment_url in segment_urls:
                try:
                    validate_public_url(segment_url)
                except Exception as exc:  # noqa: BLE001
                    raise MediaError(
                        f"ssrf_block: resolved_url[segment]: {exc}"
                    ) from exc
            fetched = 0
            with part_dest.open("wb") as out:
                for index, segment_url in enumerate(
                        segment_urls, 1):
                    if _cancel_requested():
                        raise MediaError(CANCELLED_MESSAGE)
                    remaining = None
                    if cap:
                        remaining = cap - fetched
                        if remaining <= 0:
                            raise MediaError(
                                "size_cap: segmented download "
                                f"reached the named cap {cap} "
                                f"before segment {index} — part "
                                f"kept: {part_dest}")
                    seg_dest = target_dir / f"{base}.segment-part"
                    size = _fetch_guarded_bytes(
                        segment_url, seg_dest, cap=remaining,
                        proxy=proxy, headers=headers)
                    with seg_dest.open("rb") as seg:
                        shutil.copyfileobj(seg, out)
                    seg_dest.unlink(missing_ok=True)
                    fetched += size
                    if cap and fetched > cap:
                        raise MediaError(
                            "size_cap: segmented download "
                            f"exceeded the named cap {cap} — part "
                            f"kept: {part_dest}")
                    if progress_event is not None:
                        progress_event(fetched, exact
                                       if isinstance(exact, int)
                                       else None)
                    if progress_segments is not None:
                        progress_segments(index,
                                          len(segment_urls))
        except _SignedUrlExpired as exc:
            manifest_dest.unlink(missing_ok=True)
            part_dest.unlink(missing_ok=True)
            if attempt == 2:
                raise MediaError(
                    "guarded_extract_failed: signed segmented URL "
                    f"expired again ({exc}) — no unguarded "
                    "fallback") from exc
            current = reresolve()
            if current.get("kind") != "segmented":
                raise MediaError(
                    "guarded_extract_failed: re-resolved shape "
                    "changed away from segmented — no unguarded "
                    "fallback") from exc
            continue
        except BaseException:
            manifest_dest.unlink(missing_ok=True)
            raise
        manifest_dest.unlink(missing_ok=True)
        ext = re.sub(r"[^A-Za-z0-9]", "",
                     str(current.get("ext") or ""))[:8].lower()
        if ext in ("", "m3u8", "mpd"):
            first_path = urllib.parse.urlsplit(
                segment_urls[0]).path.lower()
            if first_path.endswith((".m4s", ".mp4", ".m4v")):
                ext = "mp4"
            elif first_path.endswith(".aac"):
                ext = "aac"
            else:
                ext = "ts" if kind == "hls" else "mp4"
        dest = target_dir / f"{base}.{ext}"
        part_dest.replace(dest)
        return {
            "url": url, "path": str(dest), "paths": [str(dest)],
            "bytes": dest.stat().st_size,
            "title": str(current.get("title") or ""),
            "extractor": str(current.get("extractor") or "yt_dlp"),
            "seconds": round(time.perf_counter() - started, 2),
            "fetch_route": ("guarded_extract_live"
                            if parsed.get("live")
                            else "guarded_extract_segmented"),
            "segmented": kind,
            "segments": len(segment_urls),
            **({"live": True,
                "live_window_seconds":
                    parsed.get("live_window_seconds", window),
                "live_captured_seconds":
                    parsed.get("captured_seconds", 0.0),
                "live_captured_seconds_estimate":
                    parsed.get("captured_seconds_estimate", 0.0),
                "live_duration_basis":
                    parsed.get("duration_basis", "")}
               if parsed.get("live") else {}),
            "format_id": str(current.get("format_id") or ""),
            "reresolved": attempt == 2,
            "restarted": False,
        }
    raise MediaError("guarded_extract_failed: unreachable")  # pragma: no cover


class _AudioUnsupported(MediaError):
    """Audio shape named but not fetched guarded (pre-fetch only).

    Raised before any byte is fetched, so the caller may keep
    yt-dlp's internal route with this residual named — the same
    pre-fetch exception class as ``ffmpeg_missing`` and segmented
    unsupported shapes.  Guarded refusals and conversion failures
    are plain MediaError and stay terminal.
    """


def _metadata_value(value: Any) -> str:
    """One ffmpeg metadata value: single line, bounded, no controls."""
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or ""))
    return " ".join(text.split())[:200]


def _run_ffmpeg_audio(
    ffmpeg: str, source: Path, dest: Path, *, timeout: float,
    title: str, artist: str,
) -> None:
    """Convert a local guarded file to mp3; no network involved.

    Mirrors the internal route's postprocessor (mp3, 192k, embed
    metadata) without letting yt-dlp fetch bytes: ``-vn`` drops
    any video stream from a combined ``best`` fallback, the first
    audio stream is transcoded, title/artist ride argv metadata
    (never header/cookie values).  Failure keeps the source part
    named and is terminal — no unguarded fallback.
    """
    tmp = dest.with_name(dest.stem + ".audio-part.mp3")
    argv = [ffmpeg, "-nostdin", "-y", "-v", "error",
            "-i", str(source), "-vn", "-map", "0:a:0",
            "-codec:a", "libmp3lame", "-b:a", "192k"]
    if title:
        argv += ["-metadata", f"title={title}"]
    if artist:
        argv += ["-metadata", f"artist={artist}"]
    argv += ["-id3v2_version", "3", str(tmp)]
    try:
        completed = subprocess.run(
            argv, capture_output=True, text=True, encoding="utf-8",
            errors="replace",
            timeout=timeout if timeout and timeout > 0 else 1800.0,
            check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        tmp.unlink(missing_ok=True)
        raise MediaError(
            f"audio_postprocess_failed: ffmpeg did not complete "
            f"({exc}); source kept: {source}") from exc
    if completed.returncode != 0 or not tmp.is_file() \
            or not tmp.stat().st_size:
        detail = " ".join(
            (completed.stderr or "").strip().splitlines())[:300]
        tmp.unlink(missing_ok=True)
        raise MediaError(
            "audio_postprocess_failed: ffmpeg audio conversion "
            "failed" + (f" ({detail})" if detail else "")
            + f"; source kept: {source}")
    tmp.replace(dest)


def _download_guarded_audio(
    url: str, target_dir: Path, plan: dict[str, Any], *,
    cap: int | None, proxy: str, started: float, timeout: float,
    progress_event: Callable[[int, int | None], None] | None,
    progress_segments: Callable[[int, int], None] | None = None,
    reresolve: Callable[[], dict[str, Any]],
    label: str = "",
    live_seconds: float | None = None,
) -> dict[str, Any]:
    """Guarded fetch, then local ffmpeg audio postprocess (slice 6).

    ``audio_only`` used to ride yt-dlp's internal downloader with
    residual ``audio_postprocess``.  Now the single/segmented plan
    fetches through the same guarded routes as video (SSRF-guarded
    resolved URLs, cap, extractor headers/proxy threaded, values
    never logged or returned) and ffmpeg converts the local part
    to mp3.  A merged plan (separate video+audio) dual-fetches
    both streams guarded, merges locally, then extracts mp3 the
    same way — provenance ``guarded_extract_audio`` with
    ``source_route=guarded_extract_merged``.  ``ffmpeg_missing``
    raises before any byte is fetched, so the caller may keep
    the internal route residual-named; guarded refusals, cap
    breaches (fetched or converted bytes) and conversion failure
    are terminal, never an unguarded fallback.  The source part
    is deleted only after a converted file lands within cap.
    """
    ffmpeg = which("ffmpeg")
    if not ffmpeg:
        raise MediaError(
            "ffmpeg_missing: audio postprocess needs ffmpeg to "
            "convert locally — refused before guarded fetch")
    source_label = f"{label} audio-source" if label \
        else "audio-source"
    if plan.get("kind") == "merged":
        result = _download_guarded_merged(
            url, target_dir, plan, cap=cap, proxy=proxy,
            started=started, timeout=timeout,
            progress_event=progress_event,
            reresolve=reresolve, label=source_label,
            live_seconds=live_seconds)
    elif plan.get("kind") == "segmented":
        result = _download_guarded_segmented(
            url, target_dir, plan, cap=cap, proxy=proxy,
            started=started, progress_event=progress_event,
            progress_segments=progress_segments,
            reresolve=reresolve, label=source_label,
            live_seconds=live_seconds)
    else:
        result = _download_guarded_extract(
            url, target_dir, plan, cap=cap, proxy=proxy,
            started=started, progress_event=progress_event,
            reresolve=reresolve, label=source_label)
    source = Path(str(result["path"]))
    stem = str(result.get("title") or plan.get("title")
               or "media")
    if label:
        stem = f"{stem} - {label}"
    dest = target_dir / (_clean(stem) + ".mp3")
    _run_ffmpeg_audio(
        ffmpeg, source, dest, timeout=timeout,
        title=_metadata_value(result.get("title")
                              or plan.get("title")),
        artist=_metadata_value(
            plan.get("uploader")
            or next((stream.get("uploader")
                     for stream in plan.get("streams") or []
                     if isinstance(stream, dict)
                     and stream.get("uploader")), "")))
    size = dest.stat().st_size
    if cap and size > cap:
        dest.unlink(missing_ok=True)
        raise MediaError(
            f"size_cap: converted audio is {size} bytes, over "
            f"the named cap {cap} — source kept: {source}")
    if source != dest:
        source.unlink(missing_ok=True)
    result.update({
        "path": str(dest), "paths": [str(dest)], "bytes": size,
        "source_route": str(result.get("fetch_route") or ""),
        "fetch_route": "guarded_extract_audio",
        "audio_format": "mp3",
        "seconds": round(time.perf_counter() - started, 2),
    })
    return result


def _download_guarded_playlist(
    url: str, target_dir: Path, *, format_spec: str,
    cap: int | None, proxy: str, started: float, timeout: float,
    cookies_file: str, playlist_cap: int | None,
    progress_event: Callable[[int, int | None], None] | None,
    audio_only: bool = False,
    live_seconds: float | None = None,
) -> dict[str, Any]:
    """Playlist slice 4: per-entry guarded loop, no internal bytes.

    The playlist extraction resolves entry page URLs only.  Every
    entry then rides the same guarded single/merged route as a
    lone download (extract-only resolve, SSRF-guarded stream URLs,
    guarded-kit bytes, local merge) with the caller's ``max_bytes``
    cap applied per entry — matching the internal backend's
    per-file ``max_filesize`` semantics, named here so nobody reads
    it as a playlist total.  Entry failures (private URL, nested
    playlist, segmented HLS/DASH, ffmpeg missing, cap) are named
    by index + code with no URL or header text, the remaining
    entries still land, and the result says ``partial``.  If no
    entry lands the download raises — a guarded refusal never
    falls back to yt-dlp's unguarded downloader.  Only a playlist
    extraction failure before any entry is known keeps the prior
    internal route, with the residual named by the caller.
    """
    if audio_only and not which("ffmpeg"):
        raise MediaError(
            "ffmpeg_missing: audio postprocess needs ffmpeg to "
            "convert locally — refused before guarded fetch")
    title, rows = _resolve_playlist_entries(
        url, format_spec=format_spec, cookies_file=cookies_file,
        proxy=proxy, playlist_cap=playlist_cap, timeout=timeout)
    paths: list[str] = []
    failures: list[dict[str, Any]] = []
    total_bytes = 0
    landed_bytes = 0

    def _progress(done: int, _total: int | None) -> None:
        if progress_event is not None:
            progress_event(landed_bytes + done, None)

    for row in rows:
        if _cancel_requested():
            raise MediaError(CANCELLED_MESSAGE)
        if row["error"]:
            failures.append({"index": row["index"],
                             "code": row["error"]})
            continue
        entry_url = row["url"]
        label = _clean(str(row["id"] or row["index"]), limit=40)

        def _reresolve(kind: str,
                       _url: str = entry_url) -> dict[str, Any]:
            fresh = resolve_download_plan(
                _url, format_spec=format_spec,
                cookies_file=cookies_file, proxy=proxy,
                timeout=timeout, live_seconds=live_seconds)
            if fresh.get("kind") != kind:
                raise MediaError(
                    "guarded_extract_failed: re-resolved shape "
                    f"changed from {kind} to "
                    f"{fresh.get('kind') or 'unknown'} — no "
                    "unguarded fallback")
            return fresh

        try:
            plan = resolve_download_plan(
                entry_url, format_spec=format_spec,
                cookies_file=cookies_file, proxy=proxy,
                timeout=timeout, live_seconds=live_seconds)
            if audio_only:
                result = _download_guarded_audio(
                    entry_url, target_dir, plan, cap=cap,
                    proxy=proxy, started=started, timeout=timeout,
                    progress_event=_progress if progress_event
                    else None,
                    reresolve=lambda: _reresolve(
                        str(plan.get("kind") or "single")),
                    label=label, live_seconds=live_seconds)
            elif plan.get("kind") == "segmented":
                result = _download_guarded_segmented(
                    entry_url, target_dir, plan, cap=cap, proxy=proxy,
                    started=started,
                    progress_event=_progress if progress_event else None,
                    reresolve=lambda: _reresolve("segmented"),
                    label=label, live_seconds=live_seconds)
            elif plan.get("kind") == "merged":
                result = _download_guarded_merged(
                    entry_url, target_dir, plan, cap=cap, proxy=proxy,
                    started=started, timeout=timeout,
                    progress_event=_progress if progress_event else None,
                    reresolve=lambda: _reresolve("merged"),
                    label=label, live_seconds=live_seconds)
            else:
                result = _download_guarded_extract(
                    entry_url, target_dir, plan, cap=cap, proxy=proxy,
                    started=started,
                    progress_event=_progress if progress_event else None,
                    reresolve=lambda: _reresolve("single"),
                    label=label)
        except MediaError as exc:
            if str(exc) == CANCELLED_MESSAGE:
                raise
            failures.append({"index": row["index"],
                             "code": _failure_code(exc)})
            continue
        paths.append(str(result["path"]))
        total_bytes += int(result.get("bytes") or 0)
        landed_bytes = total_bytes
    if not paths:
        codes = ", ".join(
            f"#{row['index']}:{row['code']}" for row in failures)
        raise MediaError(
            "playlist_failed: no playlist entry landed guarded "
            f"({codes}) — no unguarded fallback")
    return {
        "url": url, "path": paths[0], "paths": paths,
        "bytes": total_bytes, "title": title,
        "extractor": "yt_dlp",
        "seconds": round(time.perf_counter() - started, 2),
        "fetch_route": "guarded_extract_playlist",
        "playlist": "all",
        "entries_total": len(rows),
        "entries_landed": len(paths),
        "entries_failed": len(failures),
        "failures": failures,
        "partial": bool(failures),
        **({"audio_format": "mp3"} if audio_only else {}),
    }


def download(
    url: str,
    destination: str | Path,
    *,
    format_spec: str = "bestvideo*+bestaudio/best",
    audio_only: bool = False,
    progress: Callable[[str], None] | None = None,
    timeout: float = 1800.0,
    cookies_file: str = "",
    progress_event: Callable[[int, int | None], None] | None = None,
    progress_segments: Callable[[int, int], None] | None = None,
    proxy: str = "",
    playlist: str = "single",
    playlist_cap: int | None = None,
    max_bytes: int | None = None,
    live_seconds: float | None = None,
) -> dict[str, Any]:
    """Download media, preferring yt-dlp and falling back to direct HTTP.

    ``playlist="single"`` (default) pins ``noplaylist`` on BOTH yt-dlp
    backends — the python API used to omit it while the CLI passed
    ``--no-playlist``, so a playlist link downloaded differently
    depending on which backend the box had. ``playlist="all"`` fetches
    the whole playlist (``playlist_cap`` items, None = unlimited) and
    the result carries every landed file in ``paths``.

    ``cookies_file`` pins the Netscape cookies file yt-dlp should use;
    empty means per-URL discovery (user-provided file, then Devon's
    own browser-profile export — see :mod:`nomorals.media.cookies`).

    ``progress_event`` / ``progress_segments`` (Play & Downloads P1)
    are the STRUCTURED siblings of the string ``progress`` callback:
    ``progress_event(downloaded_bytes, total_bytes_or_None)`` fed from
    the backends' real counters — an estimate never becomes a total —
    and ``progress_segments(done, total)`` for fragmented media.  The
    CLI backend runs a subprocess and cannot stream structured
    figures; it keeps the string callback only.

    ``proxy`` (doc 17 P3) pins EVERY backend to one explicit proxy —
    the route the media downloader's proxy stage decided through the
    route authority: yt-dlp receives its own ``proxy`` option /
    ``--proxy`` flag, the direct fallback an explicit
    ``HttpClient(proxy_url=...)``.  It replaces the retired
    process-wide ``*_PROXY`` env window: no Devon code mutates
    ``os.environ`` for routing anymore.  Empty keeps each backend's
    shipped default resolution untouched (yt-dlp's ambient-env
    behaviour; the direct fallback's resolver → owner-default chain).
    """
    if not isinstance(audio_only, bool):
        raise MediaError(
            "bad_input: audio_only must be a boolean")
    if playlist not in ("single", "all"):
        raise MediaError(
            "bad_input: playlist must be 'single' or 'all'")
    _valid_playlist_cap(playlist_cap)
    _valid_live_seconds(live_seconds)
    _valid_extraction_inputs(url, proxy=proxy,
                             format_spec=format_spec,
                             cookies_file=cookies_file)
    timeout = _valid_timeout(timeout)
    _guard_fetch_url(url)
    cap = _positive_cap(max_bytes)
    target_dir = Path(destination).expanduser()
    target_dir.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()

    if audio_only:
        format_spec = "bestaudio/best"

    module = load_optional("yt_dlp")
    residual = ""
    if playlist == "all" and (module is not None
                                                  or which("yt-dlp")):
        # Slice 4: playlist entries resolve extract-only, then each
        # entry fetches guarded.  Extraction failure before any
        # entry is known keeps the internal route residual-named;
        # once entries are known, guarded failures are terminal
        # per entry (partial named, all-fail raises).
        try:
            return _stamp_extraction(_download_guarded_playlist(
                url, target_dir, format_spec=format_spec, cap=cap,
                proxy=proxy, started=started, timeout=timeout,
                cookies_file=cookies_file,
                playlist_cap=_valid_playlist_cap(playlist_cap),
                progress_event=progress_event,
                audio_only=audio_only,
                live_seconds=live_seconds), proxy,
                "ytdlp_extract_initial_guarded")
        except MediaError as exc:
            if str(exc).startswith(("bad_input", "playlist_failed",
                                     "ssrf_block")) \
                    or str(exc) == CANCELLED_MESSAGE:
                raise
            residual = ("ffmpeg_missing" if str(exc).startswith(
                "ffmpeg_missing") else _shape_code(exc)
                or "extract_failed")
            _log.info("yt-dlp playlist extract-first unavailable "
                      "(%s) — internal route, residual named",
                      residual)
    elif playlist != "all" and (module is not None
                                                  or which("yt-dlp")):
        # Phase 2/3: extract-only first, one plan per extraction.
        # Single files and exactly-one-video+audio merged streams
        # fetch guarded; other named shapes keep yt-dlp's own
        # downloader with the residual named in provenance.  A
        # guarded refusal never falls back.  The one pre-fetch
        # exception is ffmpeg_missing: no guarded byte was fetched,
        # so the prior internal route remains with that residual
        # named instead of a silent quality downgrade.
        try:
            plan = resolve_download_plan(
                url, format_spec=format_spec,
                cookies_file=cookies_file, proxy=proxy,
                timeout=timeout, live_seconds=live_seconds)
        except MediaError as exc:
            if str(exc).startswith("ssrf_block"):
                raise
            residual = _shape_code(exc) or "extract_failed"
            _log.info("yt-dlp extract-first unavailable (%s) — "
                      "internal route, residual named", residual)
        else:
            def _reresolve(kind: str) -> dict[str, Any]:
                fresh = resolve_download_plan(
                    url, format_spec=format_spec,
                    cookies_file=cookies_file, proxy=proxy,
                    timeout=timeout, live_seconds=live_seconds)
                if fresh.get("kind") != kind:
                    raise MediaError(
                        "guarded_extract_failed: re-resolved shape "
                        f"changed from {kind} to "
                        f"{fresh.get('kind') or 'unknown'} — no "
                        "unguarded fallback")
                return fresh

            if audio_only:
                try:
                    return _stamp_extraction(_download_guarded_audio(
                        url, target_dir, plan, cap=cap,
                        proxy=proxy, started=started,
                        timeout=timeout,
                        progress_event=progress_event,
                        progress_segments=progress_segments,
                        reresolve=lambda: _reresolve(
                            str(plan.get("kind") or "single")),
                        live_seconds=live_seconds),
                        proxy, "ytdlp_extract_initial_guarded")
                except (_AudioUnsupported,
                        _SegmentedUnsupported) as exc:
                    residual = _failure_code(exc)
                    _log.info("yt-dlp audio guarded route "
                              "unavailable (%s) — internal "
                              "route, residual named", residual)
                except MediaError as exc:
                    if not str(exc).startswith("ffmpeg_missing"):
                        raise
                    residual = "ffmpeg_missing"
                    _log.info("yt-dlp audio guarded route "
                              "unavailable (%s) — internal "
                              "route, residual named", residual)
            elif plan.get("kind") == "segmented":
                try:
                    return _stamp_extraction(_download_guarded_segmented(
                        url, target_dir, plan, cap=cap, proxy=proxy,
                        started=started,
                        progress_event=progress_event,
                        progress_segments=progress_segments,
                        reresolve=lambda: _reresolve("segmented"),
                        live_seconds=live_seconds),
                        proxy, "ytdlp_extract_initial_guarded")
                except _SegmentedUnsupported as exc:
                    residual = _failure_code(exc)
                    _log.info("yt-dlp segmented guarded route "
                              "unavailable (%s) — internal route, "
                              "residual named", residual)
            elif plan.get("kind") == "merged":
                try:
                    return _stamp_extraction(_download_guarded_merged(
                        url, target_dir, plan, cap=cap, proxy=proxy,
                        started=started, timeout=timeout,
                        progress_event=progress_event,
                        reresolve=lambda: _reresolve("merged"),
                        live_seconds=live_seconds),
                        proxy, "ytdlp_extract_initial_guarded")
                except MediaError as exc:
                    if not str(exc).startswith("ffmpeg_missing"):
                        raise
                    residual = "ffmpeg_missing"
                    _log.info("yt-dlp merged guarded route "
                              "unavailable (%s) — internal route, "
                              "residual named", residual)
            elif plan.get("kind") != "segmented":
                return _stamp_extraction(_download_guarded_extract(
                    url, target_dir, plan, cap=cap, proxy=proxy,
                    started=started, progress_event=progress_event,
                    reresolve=lambda: _reresolve("single")),
                    proxy, "ytdlp_extract_initial_guarded")
    elif audio_only:
        # No yt-dlp backend to extract with: the internal/direct
        # route below keeps the residual named, never silent.
        residual = "audio_postprocess"
    elif playlist == "all":
        residual = "shape_playlist"
    if module is not None:
        result = _download_python_api(module, url, target_dir, format_spec, audio_only, progress, started, cookies_file, progress_event, progress_segments, proxy=proxy, playlist=playlist, playlist_cap=playlist_cap, max_bytes=cap)
    elif which("yt-dlp"):
        result = _download_cli(url, target_dir, format_spec, audio_only, timeout, started, cookies_file, proxy=proxy, playlist=playlist, playlist_cap=playlist_cap, max_bytes=cap)
    else:
        result = _download_direct(url, target_dir, progress, started, progress_event, proxy=proxy, max_bytes=cap)
        result["fetch_route"] = "guarded_direct"
        return _stamp_extraction(result, proxy, "none_direct")
    result["fetch_route"] = "ytdlp_internal"
    _stamp_extraction(result, proxy, "ytdlp_internal_extract")
    result["ssrf_residual"] = "extractor_internal"
    if residual:
        result["residual_reason"] = residual
    return result


def _download_python_api(
    module: Any,
    url: str,
    target_dir: Path,
    format_spec: str,
    audio_only: bool,
    progress: Callable[[str], None] | None,
    started: float,
    cookies_file: str = "",
    progress_event: Callable[[int, int | None], None] | None = None,
    progress_segments: Callable[[int, int], None] | None = None,
    proxy: str = "",
    playlist: str = "single",
    playlist_cap: int | None = None,
    max_bytes: int | None = None,
) -> dict[str, Any]:
    from ..media.cookies import (
        YT_DLP_SOCKET_TIMEOUT_S,
        ensure_ytdlp_certs,
        ytdlp_cookie_opts_for,
    )
    ensure_ytdlp_certs()
    options: dict[str, Any] = {
        "outtmpl": str(target_dir / "%(title).120B [%(id)s].%(ext)s"),
        "format": format_spec,
        "quiet": True,
        "no_warnings": True,
        "noprogress": progress is None,
        "retries": _EXTRACT_RETRIES,
        "extractor_retries": _EXTRACT_RETRIES,
        "fragment_retries": _EXTRACT_RETRIES,
        "concurrent_fragment_downloads": 4,
        "continuedl": True,
        # Bounded network ops (the sweep hang, 2026-11-14): a stalled
        # socket fails fast and the retries above re-drive it, instead
        # of one hung read eating the job's whole wall.
        "socket_timeout": YT_DLP_SOCKET_TIMEOUT_S,
        # noplaylist parity with the CLI backend's --no-playlist.
        "noplaylist": playlist != "all",
    }
    if playlist == "all" and playlist_cap:
        options["playlistend"] = int(playlist_cap)
    cap = _positive_cap(max_bytes)
    if cap:
        # During-transfer cap, iff the caller named one.  Advisory
        # for some extractors (and per-file on a playlist, not a
        # playlist total) — the service's post-download size check
        # stays the backstop that names size_cap.
        options["max_filesize"] = cap
    _cookie_opts = ({"cookiefile": cookies_file} if cookies_file
                    else ytdlp_cookie_opts_for(url))
    if _cookie_opts:
        options.update(_cookie_opts)
        _log.debug("yt-dlp: using cookies from %s",
                   _cookie_opts.get("cookiefile", "?"))
    if proxy:
        # yt-dlp's own proxy option (doc 17 P3): an explicit route
        # decision, honoured by yt-dlp itself — it replaces the
        # retired *_PROXY env window and wins over the ambient env.
        options["proxy"] = proxy
    if audio_only:
        # FFmpegMetadata rides after the extraction: the downloaded
        # file carries the source's title/artist tags, so the
        # full-track verdict has tags to judge — a tagless download
        # (SoundCloud's shape before this) left the verdict with
        # nothing but duration, and a wrong-artist file of its own
        # length verified (owner report 2026-12-04).
        options["postprocessors"] = [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"},
            {"key": "FFmpegMetadata", "add_metadata": True},
        ]
    def hook(state: dict[str, Any]) -> None:
        if _cancel_requested():
            raise MediaError(CANCELLED_MESSAGE)
        if progress is not None and state.get("status") == "downloading":
            progress(f"{state.get('_percent_str', '?').strip()} of {state.get('_total_bytes_str', '?')}")
        if state.get("status") == "downloading":
            # Structured figures (P1): the hook's REAL counters, not
            # the formatted strings.  ``total_bytes`` only — an
            # estimate (``total_bytes_estimate``) is not a total and
            # never becomes one here.
            if progress_event is not None:
                done = state.get("downloaded_bytes")
                if isinstance(done, (int, float)):
                    total_b = state.get("total_bytes")
                    progress_event(
                        int(done),
                        int(total_b) if isinstance(total_b, (int, float))
                        and total_b > 0 else None)
            if progress_segments is not None:
                frag_i = state.get("fragment_index")
                frag_c = state.get("fragment_count")
                if isinstance(frag_i, int) and isinstance(frag_c, int) \
                        and frag_c > 0:
                    progress_segments(frag_i, frag_c)

    # Always installed (not only when a progress callback was given):
    # the hook is also the cancellation checkpoint for this backend.
    options["progress_hooks"] = [hook]

    def _pp_hook(state: dict[str, Any]) -> None:
        # Post-processing is real work with real duration (audio
        # extraction, merging, embedding): it enters the shared
        # progress stream as a PROCESSING stage (Play & Downloads
        # P2).  No byte counters exist for it — the stage renders
        # indeterminate, honestly.  A no-op without a bound tracker.
        if state.get("status") != "started":
            return
        with contextlib.suppress(Exception):
            from ..core.progress_events import PROCESSING, emit_stage

            emit_stage(
                PROCESSING,
                note=f"post-processing: "
                     f"{state.get('postprocessor') or 'media'}")

    options["postprocessor_hooks"] = [_pp_hook]
    if _cancel_requested():
        raise MediaError(CANCELLED_MESSAGE)
    before = _snapshot_dir(target_dir)

    def _extract(opts: dict[str, Any]) -> tuple[Any, str]:
        try:
            with module.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
                filename = ydl.prepare_filename(info) if info else ""
            return info, filename
        except MediaError:
            raise
        except Exception as exc:  # noqa: BLE001
            # yt-dlp error text can carry terminal escapes — this
            # message is what chat surfaces show, so it leaves here
            # clean.
            from ..core.text import strip_ansi
            raise MediaError(
                "download failed: "
                f"{_redact_urls(strip_ansi(str(exc)))}") from exc

    try:
        info, filename = _extract(options)
    except MediaError as exc:
        # A missing parent directory on yt-dlp's write path: create
        # it and run once more — yt-dlp never creates directories
        # itself (owner report 2026-11-18: the mdundo direct leg
        # died on "unable to open for writing: [Errno 2] No such
        # file or directory").  A second failure stands with the
        # ORIGINAL error, never the retry's — same convention as the
        # bare-cookie retry below.
        write_path = _missing_write_path(str(exc))
        if write_path is not None:
            try:
                Path(write_path).parent.mkdir(
                    parents=True, exist_ok=True)
            except OSError:
                raise exc from None
            try:
                info, filename = _extract(options)
            except MediaError:
                # from None: the original error is re-raised, never
                # the retry's.
                raise exc from None
        elif _cookie_opts and "403" in str(exc):
            # A 403 WITH cookies riding along is usually the cookies
            # themselves: a stale CloudFront ``__cf_bm``
            # bot-management cookie is a known 403 trigger (current
            # yt-dlp even clears it on a Cloudflare 403), and the
            # estate cookies the box exports are exactly what rides.
            # The same signed URL fetched bare returns 200 (live
            # probe, 2026-11-17), so one bare retry is the honest
            # next step — once, and only when cookies were actually
            # used.  A bare failure stands: the original error is
            # re-raised, never the retry's.
            _log.info("yt-dlp 403 with cookies — retrying bare")
            bare_options = {k: v for k, v in options.items()
                            if k != "cookiefile"}
            try:
                info, filename = _extract(bare_options)
            except MediaError:
                # from None: the original error is re-raised, never
                # the retry's — the retry's failure must not chain
                # onto the story.
                raise exc from None
        else:
            raise

    # Attribute the result to THIS download.  Preference order: the
    # filepath yt-dlp reports for the finished item, the prepared
    # filename when it exists, then files that are new/changed since
    # the snapshot (preferring the one carrying this item's id).
    # NEVER a pre-existing untouched file: that is some earlier
    # download, and returning it reports the wrong content as success.
    path: Path | None = None
    if info:
        for key in ("filepath", "_filename"):
            reported = info.get(key)
            if reported and Path(str(reported)).is_file():
                path = Path(str(reported))
                break
    if path is None and filename and Path(filename).is_file():
        path = Path(filename)
    if path is None:
        fresh = _fresh_files(target_dir, before)
        video_id = str((info or {}).get("id") or "")
        if video_id:
            named = [p for p in fresh if f"[{video_id}]" in p.name]
            if named:
                fresh = named
        if fresh:
            path = max(fresh, key=lambda p: p.stat().st_size)
    if path is None:
        raise MediaError("download reported success but produced no file")
    paths = [str(p) for p in _fresh_files(target_dir, before)] or [str(path)]
    return {
        "url": url, "path": str(path), "paths": paths,
        "bytes": path.stat().st_size,
        "title": (info or {}).get("title", ""), "extractor": "yt_dlp",
        "seconds": round(time.perf_counter() - started, 2),
        "playlist": playlist,
    }


def _download_cli(
    url: str,
    target_dir: Path,
    format_spec: str,
    audio_only: bool,
    timeout: float,
    started: float,
    cookies_file: str = "",
    proxy: str = "",
    playlist: str = "single",
    playlist_cap: int | None = None,
    max_bytes: int | None = None,
) -> dict[str, Any]:
    from ..media.cookies import ytdlp_cookie_args_for
    _cookie_args = (["--cookies", cookies_file] if cookies_file
                    else ytdlp_cookie_args_for(url))
    if _cookie_args:
        _log.debug("yt-dlp: using cookies from %s", _cookie_args[-1])
    playlist_args = (["--yes-playlist"]
                     + (["--playlist-end", str(int(playlist_cap))]
                        if playlist_cap else [])
                     if playlist == "all" else ["--no-playlist"])
    cap = _positive_cap(max_bytes)
    # EVERY option before ``--`` + URL: options appended after the
    # URL (the old audio/ffmpeg shape) are parsed by yt-dlp as
    # further URLs, and a URL starting with ``-`` would be parsed
    # as an option.  ``--max-filesize`` rides iff a cap was named
    # (advisory for some extractors / per-file on playlists; the
    # service post-check is the size_cap backstop).
    argv = [
        "yt-dlp", "-f", format_spec, "-o", str(target_dir / "%(title).120B [%(id)s].%(ext)s"),
        "--newline",
    ] + _extract_cli_bounds() + playlist_args + _cookie_args \
        + (["--proxy", proxy] if proxy else []) \
        + (["--max-filesize", str(cap)] if cap else [])
    if audio_only:
        # --embed-metadata: same reason as the FFmpegMetadata
        # postprocessor on the Python-API path — the file must carry
        # its title/artist tags for the verdict to judge.
        argv += ["-x", "--audio-format", "mp3", "--embed-metadata"]
    if which("ffmpeg"):
        argv += ["--ffmpeg-location", which("ffmpeg") or "ffmpeg"]
    argv += ["--", url]
    if _cancel_requested():
        raise MediaError(CANCELLED_MESSAGE)
    before = _snapshot_dir(target_dir)

    def _run_cli() -> tuple[int, str, str]:
        # Popen + communicate slices (not subprocess.run): the loop
        # is the cancellation checkpoint for this backend — a
        # cancelled job terminates the subprocess instead of letting
        # it run to timeout.
        try:
            proc = subprocess.Popen(
                argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace")
        except OSError as exc:
            raise MediaError(
                f"yt-dlp failed to start: {exc}") from exc
        deadline = time.perf_counter() + timeout
        while True:
            try:
                out, err = proc.communicate(timeout=0.25)
                return proc.returncode, out, err
            except subprocess.TimeoutExpired:
                if _cancel_requested():
                    proc.terminate()
                    try:
                        proc.communicate(timeout=5)
                    except Exception:  # noqa: BLE001 - already terminating
                        proc.kill()
                    raise MediaError(CANCELLED_MESSAGE) from None
                if time.perf_counter() > deadline:
                    proc.kill()
                    try:
                        proc.communicate(timeout=5)
                    except Exception:  # noqa: BLE001 - already killing
                        pass
                    raise MediaError(
                        f"download timed out after {timeout}s") from None

    returncode, stdout_text, stderr_text = _run_cli()
    first_stderr = stderr_text
    if returncode != 0:
        # A missing parent directory on yt-dlp's write path (same
        # failure as the python-API retry — owner report 2026-11-18):
        # yt-dlp prints its destination BEFORE opening it, so the
        # path is in stdout even when the open failed.  Create the
        # parent and run once more; a second failure stands with the
        # FIRST attempt's error, never the retry's.
        dest = _destination_from_stdout(stdout_text) \
            or _missing_write_path(stderr_text)
        if dest is not None:
            try:
                Path(dest).parent.mkdir(parents=True, exist_ok=True)
            except OSError:
                dest = None
            else:
                returncode, stdout_text, stderr_text = _run_cli()
    if returncode != 0:
        # yt-dlp colorizes stderr even when piped — strip the escapes
        # here, at the last point before the text becomes an error
        # message a chat surface will show.
        from ..core.text import strip_ansi
        raise MediaError(
            "yt-dlp failed: "
            f"{_redact_urls(strip_ansi((first_stderr or '').strip()))[-400:]}")
    # Attribute the result to THIS run: files yt-dlp named on stdout
    # (Destination / already-downloaded / merge target) inside the
    # target dir win; otherwise the largest file that is new/changed
    # since the snapshot.  A pre-existing untouched file is never the
    # result — it is an earlier download wearing this one's name.
    fresh = _fresh_files(target_dir, before)
    named: list[tuple[Path, bool]] = []  # (path, already_downloaded)
    for line in (stdout_text or "").splitlines():
        candidate = ""
        already = False
        if "Destination: " in line:
            candidate = line.split("Destination: ", 1)[1].strip()
        elif " has already been downloaded" in line:
            candidate = line.split(" has already been downloaded",
                                   1)[0].strip()
            candidate = candidate.split("] ", 1)[-1].strip()
            already = True
        elif "Merging formats into " in line:
            candidate = line.split("Merging formats into ", 1)[1] \
                .strip().strip('"')
        if candidate:
            p = Path(candidate)
            try:
                # The named file lives in the download tree — flat
                # in target_dir, or one level down when the retry
                # created a missing parent yt-dlp's prepared name
                # introduced (owner report 2026-11-18).  A path
                # outside the tree is still never attributed.
                if p.is_file() and target_dir in p.parents:
                    named.append((p, already))
            except OSError:
                continue
    path: Path | None = None
    for p, already in reversed(named):
        # A path yt-dlp names is this run's file when it is fresh —
        # or when yt-dlp says it was already downloaded (this run's
        # item, fetched by an earlier run of the same request).
        if p in fresh or already:
            path = p
            break
    if path is None and fresh:
        path = max(fresh, key=lambda p: p.stat().st_size)
    if path is None:
        raise MediaError("yt-dlp produced no file")
    paths = [str(p) for p in fresh] or [str(path)]
    return {
        "url": url, "path": str(path), "paths": paths,
        "bytes": path.stat().st_size,
        "extractor": "yt-dlp-cli", "seconds": round(time.perf_counter() - started, 2),
        "playlist": playlist,
    }


def _download_direct(
    url: str,
    target_dir: Path,
    progress: Callable[[str], None] | None,
    started: float,
    progress_event: Callable[[int, int | None], None] | None = None,
    proxy: str = "",
    max_bytes: int | None = None,
) -> dict[str, Any]:
    """Plain HTTP download with resume — no site extraction.

    ``proxy`` is the caller's explicit route decision (doc 17 P3):
    ``HttpClient``'s explicit ``proxy_url`` outranks its resolver →
    owner-default chain, so a decided route is honoured here exactly
    as on the yt-dlp backends.  Empty (``""`` is HttpClient's own
    no-explicit-proxy value) leaves that chain untouched."""
    from ..core.http import HttpClient, url_filename

    name = _clean(url_filename(url))
    target = target_dir / name

    def hook(done: int, total: int) -> None:
        if _cancel_requested():
            raise MediaError(CANCELLED_MESSAGE)
        if progress is not None and total:
            progress(f"{done * 100 // total}% ({done}/{total} bytes)")
        if progress_event is not None:
            # The client's real counters; a missing/zero total stays
            # unknown (None), never a fabricated denominator.
            progress_event(done, total if total else None)

    if _cancel_requested():
        raise MediaError(CANCELLED_MESSAGE)
    cap = _positive_cap(max_bytes)
    response = HttpClient(
        timeout=600.0, proxy_url=proxy,
        **({"max_body_bytes": cap} if cap else {})).request(
        "GET", url, stream_to=target, resume=True, progress=hook)
    if not target.exists() or target.stat().st_size == 0:
        raise MediaError("direct download produced an empty file")
    # Landing truth: an HTTP 200 HTML page (soft-404, interstitial,
    # parked domain) is not the media the URL promised.  HTTP error
    # statuses already raised inside the client; what remains is the
    # 200-with-an-error-page case.  The bytes decide — a real media
    # body served with a wrong Content-Type still passes.
    try:
        with target.open("rb") as fh:
            head = fh.read(1024)
    except OSError:
        head = b""
    ctype = str((response.headers or {}).get("content-type", "")).lower()
    if _looks_like_html(head) or (
            ctype.startswith(("text/html", "application/xhtml+xml"))
            and not _looks_like_media(head)):
        try:
            target.unlink(missing_ok=True)
        except OSError as exc:
            _log.debug("media._download_direct failed", exc_info=True)
        raise MediaError(
            f"direct download from {url} returned an HTML page, "
            "not media (soft-404 or interstitial)")
    return {
        "url": url, "path": str(target), "bytes": target.stat().st_size,
        "extractor": "direct", "seconds": round(time.perf_counter() - started, 2),
    }


def register(registry: Any) -> None:
    """Attach the media tools to a registry."""
    context = registry.context

    @registry.register(
        "media_download",
        description=("Download video or audio from a URL via the canonical "
                     "download service (full fallback chain + platform "
                     "routing). Knobs: want=video|audio|image|gif|file, "
                     "quality=best|1080p|720p|480p|360p|<height>p, "
                     "size_policy=none|platform|step_down|shrink|document|"
                     "refuse, max_mb (0=unlimited), playlist=single|all, "
                     "swarm, format_spec (custom yt-dlp selector)."),
        capability=Capability.NET_DOWNLOAD,
    )
    def media_download(
        url: str,
        *,
        audio_only: bool = False,
        format_spec: str = "",
        timeout: float = 1800.0,
        page_url: str = "",
        want: str = "",
        quality: str = "best",
        size_policy: str = "",
        max_mb: float = 0,
        playlist: str = "single",
        playlist_cap: int = 0,
        swarm: bool = False,
        dest_dir: str = "",
    ) -> dict[str, Any]:
        """Download with the full fallback chain: direct (yt-dlp, retry +
        backoff) → kit → connector streams (SoundCloud) → proxy lab →
        rendered-player capture → browser-context fetch → honest
        failure.

        ``page_url`` is the source page for the browser stage (e.g. the
        YouTube watch page or a download-blog post) when it differs from
        ``url`` itself.
        """
        from ..media.download_service import (
            DownloadRequest,
            download_media,
        )

        # Canonical service, chain strategy: any-file semantics and
        # the full fallback chain, with the unified knobs mapped.
        # A caller-named format_spec is custom quality; the old
        # default spec is just quality=best.
        custom = format_spec if format_spec and format_spec != \
            "bestvideo*+bestaudio/best" else ""
        svc = download_media(DownloadRequest(
            url=url, want=want or ("audio" if audio_only else "file"),
            quality="custom" if custom else quality,
            format_spec=custom, timeout=timeout, page_url=page_url,
            size_policy=size_policy or None,
            max_bytes=(int(max_mb * 1024 * 1024) if max_mb else None),
            playlist=playlist,
            playlist_cap=(playlist_cap or None), swarm=swarm,
            dest_dir=dest_dir or None, context=context,
            delivery="save", route="chain", source_door="media_download"))
        if not svc.ok:
            # The tool used to raise report.summary() — the stage-by-
            # stage failure plus the likely cause (see
            # test_tool_failure_raises_with_stage_summary). The
            # download_service refactor kept only the bare likely
            # cause, dropping the stage summary the tool contract
            # pins: a caller seeing the error could no longer tell
            # which stages were even tried. Rebuild it from what the
            # service preserves — the stage names tried, the likely
            # cause, the hint — in DownloadReport.summary()'s shape.
            cause = svc.likely_cause or svc.failure or "download failed"
            lines = [f"download failed: {url}"]
            for i, stage in enumerate(svc.stages, 1):
                lines.append(f"  {i}. {stage}")
            lines.append(f"  likely cause: {cause}")
            if svc.hint:
                lines.append(f"  hint: {svc.hint}")
            raise MediaError("\n".join(lines))
        result = {
            "url": url, "path": svc.path, "paths": svc.paths,
            "bytes": svc.size_bytes,
            "title": svc.title, "extractor": svc.service or svc.route,
            "seconds": svc.seconds,
            "stages": svc.stages,
            "kind": svc.kind, "quality": svc.quality,
            "format_spec": svc.format_spec, "route": svc.route,
            "platform": svc.platform, "size_policy": svc.size_policy,
            "over_cap": svc.over_cap, "delivery_hint": svc.delivery_hint,
            "fetch_route": svc.fetch_route,
            "source_route": svc.source_route,
            "extraction_route": svc.extraction_route,
            "extraction_proxy": svc.extraction_proxy,
            "extraction_residual": svc.extraction_residual,
            "residual_reason": svc.residual_reason,
            "ssrf_residual": svc.ssrf_residual,
            "provenance": svc.provenance,
        }
        db = getattr(context, "db", None) if context is not None else None
        if db is not None:
            from ..core.ids import new_id

            try:
                item = {
                    "id": new_id(), "url": url, "extractor": result.get("extractor", ""),
                    "kind": "audio" if audio_only else "video", "title": result.get("title", ""),
                    "path": result["path"], "size_bytes": result["bytes"],
                    "status": "done", "created_at": time.time(), "metadata": "{}",
                }
                from ..storage.rowstore import attached_rows
                table = attached_rows(db, "media_items")
                if table is not None:
                    table.put(item)
                else:
                    db.insert("media_items", item)
            except Exception as exc:  # noqa: BLE001 - bookkeeping must not fail the download
                _log.debug("could not record media item: %s", exc)
        return result

    @registry.register(
        "media_status",
        description=(
            "Honest standalone status of the whole media system: every "
            "sub-engine (animation, imggen, videogen, mocap, film, "
            "edit_engine, directed/Kaggle, typography…), which backends "
            "are actually present on this box (ffmpeg, Pillow, numpy, "
            "OpenCV, yt-dlp, Node, Blender, torch/diffusers) with the fix "
            "for each missing one, and effective write caps (unlimited "
            "by default). action=status|engines|backends|caps."),
        capability=Capability.FS_READ,
    )
    def media_status(action: str = "status") -> dict[str, Any]:
        from ..media.standalone import backends, engines, status
        from ..media.caps import cap_status

        act = (action or "status").strip().lower()
        if act == "engines":
            return {"engines": engines()}
        if act == "backends":
            return {"backends": backends()}
        if act == "caps":
            return {"caps": cap_status()}
        if act != "status":
            raise ToolError(f"unknown media_status action {action!r}")
        return status()

    @registry.register(
        "media_probe",
        description="Fetch media metadata (title, duration, formats) without downloading.",
        capability=Capability.NET_OUT,
    )
    def media_probe(url: str) -> dict[str, Any]:
        return probe(url)

    @registry.register(
        "download_sources",
        description=(
            "Download source registry (the one registry behind every "
            "download AND the /play music search chain AND the story "
            "reader's book sites AND the web-search engines AND the "
            "reverse image search engines AND the film search chain "
            "AND the WisdomKeeper archive backends): "
            "action=status "
            "(seed vs grown sources, health, outcome counts, candidates "
            "pending/shed, plus the music class: chain sources, grown "
            "music sources, music candidates, the book class: "
            "story sources, grown book sources, book candidates, the "
            "web-search class: scrape-chain engines, federated "
            "backends, rate-limited counts, the image class: "
            "reverse-search engines, link-only engines, the film "
            "class: film chain sources, grown film sources, film "
            "candidates, and the wisdom class: archive backends, "
            "grown archive sources, wisdom candidates) | "
            "health (run the source "
            "health loop: re-verify sources + candidates, promote "
            "verified candidates, shed dead ones)."
        ),
        capability=Capability.NET_OUT,
    )
    def download_sources(*, action: str = "status") -> dict[str, Any]:
        # Closes over ``registry.context`` (the scheduler-bound tool
        # convention): the registry it reports on is the downloader's
        # own context-bound instance, so the scheduled health loop and
        # the status surface always see the same learned state the
        # download path writes.
        from ..media.downloader import MediaDownloader

        reg = MediaDownloader(context).source_registry()
        act = (action or "status").strip().lower()
        if act == "health":
            return reg.verify_health()
        if act == "status":
            return reg.status()
        return {"error": f"unknown action {act!r} — status|health"}

    @registry.register(
        "media_capability",
        description="Report which media backends are available in this environment.",
        capability=Capability.FS_READ,
    )
    def media_capability() -> dict[str, Any]:
        return {
            "yt_dlp_python": available("yt_dlp"),
            "yt_dlp_cli": bool(which("yt-dlp")),
            "ffmpeg": bool(which("ffmpeg")),
            "ffprobe": bool(which("ffprobe")),
            "direct_http": True,
            "site_extraction": available("yt_dlp") or bool(which("yt-dlp")),
        }

    @registry.register(
        "trendops",
        description=(
            "Trend-driven video editing: list live trend formats, cut "
            "footage to a format (velocity ramps, beat-synced cuts, meme "
            "caption), capture a trending clip into a new format, propose "
            "peaking formats. action=formats|apply|capture|propose|"
            "remove|prune."
        ),
        capability=Capability.NET_DOWNLOAD,
        # Per-action narrowing (wave-23 contract): only capture
        # downloads; formats/propose/apply/remove/prune are local
        # library work (the TrendOps constructor seeds/mkdirs the
        # library, apply renders, remove/prune delete) — fs.write.
        # The scheduler's propose job therefore runs on an fs.write
        # routine grant, never net.download.
        action_capabilities={
            "formats": Capability.FS_WRITE,
            "propose": Capability.FS_WRITE,
            "apply": Capability.FS_WRITE,
            "remove": Capability.FS_WRITE,
            "prune": Capability.FS_WRITE,
        },
    )
    def trendops(*, action: str = "formats", format_name: str = "",
                 footage: str = "", music: str = "", caption: str = "",
                 beats: str = "", source: str = "", name: str = "",
                 niche: str = "", limit: int = 5) -> dict[str, Any]:
        """TrendOps through the tool spine (chat: /trendops)."""
        from ..media.trendops import TrendOps

        ops = TrendOps(context=context)
        act = (action or "formats").strip().lower()
        if act == "formats":
            return {"formats": ops.list_formats()}
        if act == "propose":
            return {"proposals": ops.propose(limit=limit)}
        if act == "remove":
            if not format_name.strip():
                raise ToolError("remove needs format_name=<slug>")
            return {"removed": ops.remove_format(format_name)}
        if act == "prune":
            return {"pruned": ops.library.prune()}
        if act == "capture":
            if not source.strip():
                raise ToolError("capture needs source=<trending clip URL>")
            return ops.capture_trend(source, name=name or None, niche=niche)
        if act == "apply":
            if not format_name.strip():
                raise ToolError("apply needs format_name=<slug>")
            if not footage.strip():
                raise ToolError("apply needs footage=<video file>")
            grid: list[float] | None = None
            if beats.strip():
                try:
                    grid = [float(b) for b in beats.split(",") if b.strip()]
                except ValueError:
                    raise ToolError(
                        "beats takes a comma list of seconds, "
                        "e.g. beats='0.5,1.0,1.5'") from None
            paths = [p.strip() for p in footage.split(",") if p.strip()]
            try:
                return ops.apply_format(
                    paths[0] if len(paths) == 1 else paths, format_name,
                    music=music or None, caption=caption or None,
                    beats=grid)
            except Exception as exc:  # noqa: BLE001 - tool surface: name it
                raise ToolError(f"trendops apply failed: {exc}") from exc
        return {"error": f"unknown action {act!r} — "
                         "formats|apply|capture|propose|remove|prune"}
