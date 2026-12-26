"""Fetching camera frames — snapshots and MJPEG, over stdlib urllib.

The URLs come ONLY from the owner's cameras config — never from
chat text — so the fetch is the owner's own endpoints, LAN/private
included, by design. Three hard rules the fetch never breaks:

- NO redirects: a 3xx is ``bad_status``. A camera that redirects
  has its final URL put in the config; the wall never chases one.
- Byte cap: a frame past ``NM_MEDIA_CAMWALL_MAX_FRAME_BYTES`` is ``frame_too_large``.
  A camera serving an endless stream cannot grow the process.
- A frame must be a real JPEG (SOI + EOI markers) or it is
  ``bad_image`` — garbage is never stored as a frame.

Basic auth comes from the camera config (username/password).
Timeouts are per request, from the camera config.
"""

from __future__ import annotations

import base64
import math
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlparse

from ..caps import max_frame_bytes, max_mjpeg_read_bytes
from .errors import CamWallError

__all__ = [
    "MAX_FRAME_BYTES",
    "MJPEGReader",
    "fetch_mjpeg_frame",
    "fetch_snapshot",
    "is_jpeg",
]

#: Largest single frame the wall accepts — 8 MiB. An IP camera
#: snapshot is tens to hundreds of KiB; past this something is
#: wrong with the endpoint, not the frame.
MAX_FRAME_BYTES = 8 * 1024 * 1024  # legacy default; NM_MEDIA_CAMWALL_MAX_FRAME_BYTES

#: Largest MJPEG read budget for one frame attempt — 16 MiB of
#: stream before giving up on that camera for this tick.
MAX_MJPEG_READ_BYTES = 16 * 1024 * 1024  # legacy default; NM_MEDIA_CAMWALL_MAX_MJPEG_READ_BYTES

#: Read chunk for MJPEG streams.
_CHUNK = 64 * 1024

_JPEG_SOI = b"\xff\xd8"
_JPEG_EOI = b"\xff\xd9"


def is_jpeg(data: bytes) -> bool:
    """True when ``data`` is a complete JPEG: SOI first, EOI last.

    The EOI check searches the tail (some cameras append a
    trailing CRLF after the marker); the SOI check is exact.
    """
    if not isinstance(data, (bytes, bytearray)):
        return False
    if len(data) < 4 or not bytes(data).startswith(_JPEG_SOI):
        return False
    tail = data[-16:]
    return _JPEG_EOI in tail


class _CamWallNoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects outright — a 3xx is a wall error, not a hop.

    Slice 14 rename: the old ``_NoRedirect`` name collided with the
    silent redirect-refuser in :mod:`nomorals.tools.network`, but this
    one RAISES a :class:`CamWallError` instead of returning ``None`` —
    a different job, so it gets its own name.
    """

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str,
                         headers: Any, newurl: str) -> None:
        raise CamWallError(
            f"camera redirected (HTTP {code}) — the wall never "
            "follows redirects; put the final URL in the cameras "
            "config",
            kind="bad_status")


def _validate_fetch(url: Any, timeout_s: Any, username: Any,
                    password: Any) -> None:
    """Validation before any network touch; the URL and the
    credentials are never echoed in a refusal."""
    if not isinstance(url, str) or not url.strip() \
            or any(ch.isspace() for ch in url):
        raise CamWallError("camera URL must be an http(s) string",
                           kind="bad_url")
    try:
        parts = urlparse(url)
        _ = parts.port
    except ValueError:
        raise CamWallError("camera URL is not valid",
                           kind="bad_url") from None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise CamWallError(
            "camera URL is not an http(s) URL with a host",
            kind="bad_url")
    if isinstance(timeout_s, bool) \
            or not isinstance(timeout_s, (int, float)) \
            or not math.isfinite(timeout_s) or timeout_s <= 0:
        raise CamWallError(
            "camera timeout_s must be a positive number of "
            "seconds (0 is refused, never a silent default)",
            kind="bad_run")
    if not isinstance(username, str) \
            or not isinstance(password, str):
        raise CamWallError(
            "camera username/password must be strings",
            kind="bad_config")


def _auth_headers(username: str, password: str) -> dict[str, str]:
    if not username:
        return {}
    token = base64.b64encode(
        f"{username}:{password}".encode()).decode("ascii")
    return {"Authorization": f"Basic {token}"}


def _opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_CamWallNoRedirect())


def fetch_snapshot(url: str, *, timeout_s: float = 10.0,
                   username: str = "", password: str = "") -> bytes:
    """Fetch one snapshot JPEG. Returns the validated frame bytes.

    Refusals, by name: ``camera_unreachable`` (nothing listening),
    ``fetch_timeout``, ``bad_status`` (non-200 or a redirect),
    ``frame_too_large``, ``bad_image`` (not a JPEG).
    """
    _validate_fetch(url, timeout_s, username, password)
    request = urllib.request.Request(
        url, headers={"User-Agent": "Devon-camwall/1.0",
                      **_auth_headers(username, password)},
        method="GET")
    try:
        with _opener().open(request, timeout=timeout_s) as raw:
            if raw.status != 200:
                raise CamWallError(
                    f"camera answered HTTP {raw.status}",
                    kind="bad_status")
            _frame_cap = max_frame_bytes()
            data = (raw.read(_frame_cap + 1) if _frame_cap
                    else raw.read())
    except CamWallError:
        raise
    except urllib.error.HTTPError as exc:
        raise CamWallError(
            f"camera answered HTTP {exc.code}",
            kind="bad_status") from exc
    except urllib.error.URLError as exc:
        reason = str(getattr(exc, "reason", exc))
        if "timed out" in reason.lower() or "timeout" in reason.lower():
            raise CamWallError(
                "camera timed out",
                kind="fetch_timeout") from exc
        raise CamWallError(
            "camera unreachable",
            kind="camera_unreachable") from exc
    except TimeoutError as exc:
        raise CamWallError(
            "camera timed out",
            kind="fetch_timeout") from exc
    except OSError as exc:
        raise CamWallError(
            "camera unreachable",
            kind="camera_unreachable") from exc
    if _frame_cap and len(data) > _frame_cap:
        raise CamWallError(
            f"camera frame past the {_frame_cap}-byte cap "
            "(NM_MEDIA_CAMWALL_MAX_FRAME_BYTES; 0 = unlimited)",
            kind="frame_too_large")
    if not is_jpeg(data):
        raise CamWallError(
            f"camera did not return a JPEG "
            f"({len(data)} bytes, no SOI/EOI markers)",
            kind="bad_image")
    return data


class MJPEGReader:
    """Incremental MJPEG frame extractor.

    Feed the raw multipart stream in; complete JPEG frames come
    out. A frame is SOI..EOI in the byte stream — the boundary
    markers are framing, the JPEG markers are the truth, so a
    camera with sloppy boundaries still yields frames and a
    camera with garbage between frames never yields garbage.
    The buffer is bounded: past ``MAX_MJPEG_READ_BYTES`` of
    unparsed stream the oldest bytes are dropped, so a stream
    that never yields a frame cannot grow the process.
    """

    def __init__(self) -> None:
        self._buf = bytearray()

    def feed(self, data: bytes) -> list[bytes]:
        """Append stream bytes; return every complete frame found."""
        if not isinstance(data, (bytes, bytearray)):
            raise CamWallError("MJPEG feed must be bytes",
                               kind="bad_image")
        self._buf += bytes(data)
        _mjpeg_cap = max_mjpeg_read_bytes()
        if _mjpeg_cap and len(self._buf) > _mjpeg_cap:
            del self._buf[:len(self._buf) - _mjpeg_cap]
        frames: list[bytes] = []
        while True:
            start = self._buf.find(_JPEG_SOI)
            if start < 0:
                self._buf.clear()
                break
            if start > 0:
                del self._buf[:start]
            end = self._buf.find(_JPEG_EOI, 2)
            if end < 0:
                break
            frame = bytes(self._buf[:end + 2])
            del self._buf[:end + 2]
            if is_jpeg(frame):
                frames.append(frame)
        return frames


def fetch_mjpeg_frame(url: str, *, timeout_s: float = 10.0,
                      username: str = "", password: str = "",
                      max_read_bytes: int = MAX_MJPEG_READ_BYTES
                      ) -> bytes:
    """First complete JPEG frame off an MJPEG stream.

    Opens the stream and reads chunks until one frame completes
    or the read budget runs out (``fetch_timeout``). Same refusal
    names as :func:`fetch_snapshot`.
    """
    _validate_fetch(url, timeout_s, username, password)
    if isinstance(max_read_bytes, bool) \
            or not isinstance(max_read_bytes, int) \
            or max_read_bytes < 1:
        raise CamWallError(
            "max_read_bytes must be an integer >= 1",
            kind="bad_run")
    request = urllib.request.Request(
        url, headers={"User-Agent": "Devon-camwall/1.0",
                      **_auth_headers(username, password)},
        method="GET")
    reader = MJPEGReader()
    try:
        with _opener().open(request, timeout=timeout_s) as raw:
            if raw.status != 200:
                raise CamWallError(
                    f"MJPEG stream answered HTTP {raw.status}",
                    kind="bad_status")
            read = 0
            while read < max_read_bytes:
                try:
                    chunk = raw.read(_CHUNK)
                except TimeoutError as exc:
                    raise CamWallError(
                        "MJPEG stream timed out",
                        kind="fetch_timeout") from exc
                if not chunk:
                    break
                read += len(chunk)
                frames = reader.feed(chunk)
                if frames:
                    return frames[0]
    except CamWallError:
        raise
    except urllib.error.HTTPError as exc:
        raise CamWallError(
            f"camera answered HTTP {exc.code}",
            kind="bad_status") from exc
    except urllib.error.URLError as exc:
        reason = str(getattr(exc, "reason", exc))
        if "timed out" in reason.lower() or "timeout" in reason.lower():
            raise CamWallError(
                "MJPEG stream timed out",
                kind="fetch_timeout") from exc
        raise CamWallError(
            "MJPEG stream unreachable",
            kind="camera_unreachable") from exc
    except TimeoutError as exc:
        raise CamWallError(
            "MJPEG stream timed out",
            kind="fetch_timeout") from exc
    except OSError as exc:
        raise CamWallError(
            "MJPEG stream unreachable",
            kind="camera_unreachable") from exc
    raise CamWallError(
        f"MJPEG stream yielded no complete frame within "
        f"{max_read_bytes} bytes",
        kind="fetch_timeout")
