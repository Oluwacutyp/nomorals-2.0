"""Cameras-wall config — the viewer's camera JSON, in Python.

The clone's config (example.json) is a ``{"cameras": [...]}`` document.
Each camera carries EITHER a ``full-url`` OR a broken-down host +
image path (``remote-host`` / ``local-host`` + ``image``), plus
``name``, ``location``, ``vendor`` and ``type``. An optional ``mjpeg``
path (or ``mjpeg-full-url``) names the MJPEG stream for the same
camera. Real IP cameras need credentials, which the clone never had
fields for — this port adds optional ``username`` / ``password`` keys,
the shape's extension, not a replacement.

The default config home is ``<NM_HOME>/camwall/cameras.json``
(explicit home > NM_HOME, blank NM_HOME unset > ``~/.nomorals``;
wave 210 NM_HOME seam). A wall loads from a dict, a JSON file, or
a path; it never guesses a camera. Config values are validated
strictly — garbage types are refused by name, never laundered —
and error messages never echo a URL or credential.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .errors import CamWallError

__all__ = [
    "DEFAULT_CONFIG_PATH",
    "CameraConfig",
    "camera_from_dict",
    "cameras_from_json",
    "default_config_path",
    "dump_config",
    "load_config",
    "redact_url",
]


#: Where a wall's cameras live when no path is given (legacy
#: constant; :func:`default_config_path` is the NM_HOME-aware seam).
DEFAULT_CONFIG_PATH = Path.home() / ".nomorals" / "camwall" / "cameras.json"


def default_config_path(home: Any = None) -> Path:
    """The default cameras config under ``home`` (explicit), else
    NM_HOME (blank is unset, never a relative folder), else
    ``~/.nomorals``. A read never creates it."""
    if home is not None:
        if not (isinstance(home, (str, os.PathLike))
                and str(home).strip()):
            raise CamWallError("camwall home must be a path string",
                               kind="bad_config")
        base = Path(os.path.expanduser(os.fspath(home)))
    else:
        raw = (os.environ.get("NM_HOME") or "").strip()
        base = Path(os.path.expanduser(raw or "~/.nomorals"))
    return base / "camwall" / "cameras.json"


def redact_url(url: Any) -> str:
    """A camera URL safe to show: userinfo (credentials a full-url
    may embed) stripped, everything else kept."""
    text = str(url or "")
    try:
        parts = urlparse(text)
    except ValueError:
        return text
    if not parts.username and not parts.password:
        return text
    host = parts.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    netloc = host + (f":{parts.port}" if parts.port else "")
    return parts._replace(netloc=netloc).geturl()


@dataclass
class CameraConfig:
    """One camera, as the viewer configures it."""

    name: str = ""
    location: str = ""
    vendor: str = ""
    model: str = ""
    full_url: str = ""
    remote_host: str = ""
    local_host: str = ""
    image_path: str = ""
    mjpeg_path: str = ""
    mjpeg_full_url: str = ""
    image_params: bool = False
    username: str = ""
    password: str = ""
    timeout_s: float = 10.0
    refresh_s: float = 0.0

    def snapshot_url(self, *, local: bool = False) -> str:
        """The snapshot URL for this camera, host picked by ``local``."""
        if self.full_url:
            return self.full_url
        host = self.local_host if local else self.remote_host
        if not host:
            host = self.remote_host or self.local_host
        return f"http://{host}{self.image_path}"

    def mjpeg_url(self, *, local: bool = False) -> str:
        """The MJPEG stream URL, or "" when the camera has none."""
        if self.mjpeg_full_url:
            return self.mjpeg_full_url
        if not self.mjpeg_path:
            return ""
        host = self.local_host if local else self.remote_host
        if not host:
            host = self.remote_host or self.local_host
        return f"http://{host}{self.mjpeg_path}"

    def as_dict(self) -> dict[str, Any]:
        """Back to the viewer JSON shape (password kept, never logged)."""
        data: dict[str, Any] = {
            "name": self.name,
            "location": self.location,
            "vendor": self.vendor,
            "type": self.model,
        }
        if self.full_url:
            data["full-url"] = self.full_url
        else:
            data["remote-host"] = self.remote_host
            data["local-host"] = self.local_host
            data["image"] = self.image_path
        if self.mjpeg_full_url:
            data["mjpeg-full-url"] = self.mjpeg_full_url
        elif self.mjpeg_path:
            data["mjpeg"] = self.mjpeg_path
        if self.image_params:
            data["image-params"] = True
        if self.username:
            data["username"] = self.username
        if self.password:
            data["password"] = self.password
        if self.timeout_s != 10.0:
            data["timeout_s"] = self.timeout_s
        if self.refresh_s != 0.0:
            data["refresh_s"] = self.refresh_s
        return data


def _str(value: Any, field: str, index: int) -> str:
    """A config string field, strictly: garbage types are refused
    by name, never laundered through ``str()`` (a password of
    ``42`` or a name of ``["x"]`` is a damaged config)."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise CamWallError(
            f"camera {index} {field} must be a string",
            kind="bad_config")
    if "\x00" in value:
        raise CamWallError(
            f"camera {index} {field} must be plain text",
            kind="bad_config")
    return value


def _num(value: Any, default: float, field: str, index: int,
         *, minimum: float, exclusive: bool) -> float:
    """A config number, strictly: a real finite int/float (never a
    bool, never a numeric string laundered, never garbage silently
    defaulted). ``refresh_s=0`` is a real value and stays 0."""
    if value is None:
        return default
    if isinstance(value, bool) \
            or not isinstance(value, (int, float)) \
            or not math.isfinite(value) \
            or (value <= minimum if exclusive else value < minimum):
        raise CamWallError(
            f"camera {index} {field} must be a finite number "
            f"{'>' if exclusive else '>='} {minimum:g}",
            kind="bad_config")
    return float(value)


def _check_url(url: str, field: str, index: int) -> None:
    """An http(s) camera URL with a host. The URL itself is never
    echoed — a full-url may embed credentials."""
    if any(ch.isspace() for ch in url):
        raise CamWallError(
            f"camera {index} {field} must not contain whitespace",
            kind="bad_url")
    try:
        parts = urlparse(url)
        _ = parts.port
    except ValueError:
        raise CamWallError(
            f"camera {index} {field} is not a valid URL",
            kind="bad_url") from None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise CamWallError(
            f"camera {index} {field} is not an http(s) URL "
            "with a host",
            kind="bad_url")


def _check_host(host: str, field: str, index: int) -> None:
    """A bare host[:port] — no scheme, path, userinfo or spaces,
    which would build a broken or credential-bearing URL."""
    if not host:
        return
    if any(ch.isspace() for ch in host) \
            or any(ch in host for ch in "/@\\?#"):
        raise CamWallError(
            f"camera {index} {field} must be a bare host "
            "with an optional port",
            kind="bad_url")
    try:
        parts = urlparse(f"http://{host}")
        _ = parts.port
    except ValueError:
        raise CamWallError(
            f"camera {index} {field} has a bad port",
            kind="bad_url") from None
    if not parts.hostname:
        raise CamWallError(
            f"camera {index} {field} must name a host",
            kind="bad_url")


def _check_path(path: str, field: str, index: int) -> None:
    if any(ch.isspace() for ch in path) or "\\" in path:
        raise CamWallError(
            f"camera {index} {field} must be a URL path "
            "without whitespace",
            kind="bad_url")


def camera_from_dict(entry: Any, *, index: int = 0) -> CameraConfig:
    """One camera entry from the viewer JSON shape, validated."""
    if isinstance(index, bool) or not isinstance(index, int) \
            or index < 0:
        raise CamWallError("camera index must be an integer >= 0",
                           kind="bad_config")
    if not isinstance(entry, dict):
        raise CamWallError(
            f"camera {index} is not an object — the cameras config "
            f"is a list of camera objects",
            kind="bad_config")
    full_url = _str(entry.get("full-url"), "full-url", index).strip()
    remote_host = _str(entry.get("remote-host"), "remote-host",
                       index).strip()
    local_host = _str(entry.get("local-host"), "local-host",
                      index).strip()
    image_path = _str(entry.get("image"), "image", index).strip()
    if full_url and (remote_host or local_host or image_path):
        raise CamWallError(
            f"camera {index} has both a full-url and a host+path "
            f"form — pick one",
            kind="bad_url")
    if not full_url and not (remote_host or local_host) \
            and not image_path:
        raise CamWallError(
            f"camera {index} has no URL — give it a full-url or a "
            f"remote-host/local-host plus an image path",
            kind="bad_url")
    if not full_url and (remote_host or local_host) \
            and not image_path:
        raise CamWallError(
            f"camera {index} has a host but no image path",
            kind="bad_url")
    if not full_url and image_path \
            and not (remote_host or local_host):
        raise CamWallError(
            f"camera {index} has an image path but no host",
            kind="bad_url")
    if full_url:
        _check_url(full_url, "full-url", index)
    _check_host(remote_host, "remote-host", index)
    _check_host(local_host, "local-host", index)
    _check_path(image_path, "image", index)
    name = _str(entry.get("name"), "name", index).strip() \
        or _str(entry.get("location"), "location", index).strip() \
        or f"camera-{index}"
    if image_path and not image_path.startswith("/"):
        image_path = "/" + image_path
    mjpeg_path = _str(entry.get("mjpeg"), "mjpeg", index).strip()
    _check_path(mjpeg_path, "mjpeg", index)
    if mjpeg_path and not mjpeg_path.startswith("/"):
        mjpeg_path = "/" + mjpeg_path
    mjpeg_full = _str(entry.get("mjpeg-full-url"),
                      "mjpeg-full-url", index).strip()
    if mjpeg_full:
        _check_url(mjpeg_full, "mjpeg-full-url", index)
    image_params = entry.get("image-params")
    if image_params is not None \
            and not isinstance(image_params, bool):
        raise CamWallError(
            f"camera {index} image-params must be true or false "
            "— the word \"false\" never enables it",
            kind="bad_config")
    return CameraConfig(
        name=name,
        location=_str(entry.get("location"), "location", index),
        vendor=_str(entry.get("vendor"), "vendor", index),
        model=_str(entry.get("type"), "type", index),
        full_url=full_url,
        remote_host=remote_host,
        local_host=local_host,
        image_path=image_path,
        mjpeg_path=mjpeg_path,
        mjpeg_full_url=mjpeg_full,
        image_params=bool(image_params),
        username=_str(entry.get("username"), "username", index),
        password=_str(entry.get("password"), "password", index),
        timeout_s=_num(entry.get("timeout_s"), 10.0, "timeout_s",
                       index, minimum=0.0, exclusive=True),
        refresh_s=_num(entry.get("refresh_s"), 0.0, "refresh_s",
                       index, minimum=0.0, exclusive=False),
    )


def cameras_from_json(data: Any) -> list[CameraConfig]:
    """The camera list out of a parsed viewer JSON document."""
    if isinstance(data, dict):
        entries = data.get("cameras")
        if entries is None:
            raise CamWallError(
                "cameras config has no 'cameras' list",
                kind="bad_config")
    elif isinstance(data, list):
        entries = data
    else:
        raise CamWallError(
            "cameras config must be an object with a 'cameras' "
            "list, or a bare list of cameras",
            kind="bad_config")
    if not isinstance(entries, list):
        raise CamWallError(
            "cameras config 'cameras' is not a list",
            kind="bad_config")
    if not entries:
        raise CamWallError(
            "cameras config names no cameras",
            kind="no_cameras")
    cameras = [camera_from_dict(entry, index=i)
               for i, entry in enumerate(entries)]
    seen: set[str] = set()
    for camera in cameras:
        key = camera.name.strip().lower()
        if key in seen:
            raise CamWallError(
                "cameras config names two cameras the same — "
                "pause/focus/snapshot would be ambiguous",
                kind="bad_config")
        seen.add(key)
    return cameras


def load_config(source: Any) -> list[CameraConfig]:
    """Load cameras from a dict, a JSON string, a file, or a path.

    ``source`` may be a parsed document (dict/list), a JSON string,
    a :class:`pathlib.Path`, or a path string. Garbage source types
    are refused by name; a missing/corrupt file is a named refusal
    that never echoes the path, never an empty wall.
    """
    if isinstance(source, (dict, list)):
        return cameras_from_json(source)
    if isinstance(source, (str, os.PathLike)):
        text_source = os.fspath(source)
        if not text_source.strip():
            raise CamWallError(
                "cameras config path must not be blank",
                kind="bad_config")
        if isinstance(source, str) \
                and text_source.strip().startswith(("{", "[")):
            try:
                return cameras_from_json(json.loads(text_source))
            except json.JSONDecodeError as exc:
                raise CamWallError(
                    "cameras config is not valid JSON",
                    kind="bad_config") from exc
        path = Path(text_source).expanduser()
    else:
        raise CamWallError(
            "cameras config must be an object, a list, a JSON "
            "string or a path",
            kind="bad_config")
    if path.is_dir():
        raise CamWallError(
            "cameras config path is a directory",
            kind="bad_config")
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise CamWallError(
            "no cameras config file there",
            kind="bad_config") from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise CamWallError(
            "cannot read cameras config file",
            kind="bad_config") from exc
    try:
        return cameras_from_json(json.loads(text))
    except json.JSONDecodeError as exc:
        raise CamWallError(
            "cameras config file is not valid JSON — the file "
            "is preserved untouched",
            kind="bad_config") from exc


def dump_config(cameras: list[CameraConfig],
                path: str | Path) -> str:
    """Write cameras back to the viewer JSON shape, atomically.

    The document carries passwords, so the file lands mode 0600;
    a symlinked target is refused (never write credentials through
    a link), and a failed write leaves the old config intact.
    """
    if not isinstance(cameras, (list, tuple)) or not cameras \
            or not all(isinstance(c, CameraConfig) for c in cameras):
        raise CamWallError(
            "dump_config needs a non-empty list of cameras",
            kind="bad_config")
    if not (isinstance(path, (str, os.PathLike))
            and str(path).strip()):
        raise CamWallError("config path must be a path string",
                           kind="bad_config")
    target = Path(os.path.expanduser(os.fspath(path)))
    if target.is_symlink() or target.is_dir():
        raise CamWallError(
            "refusing to write the cameras config through a "
            "symlink or onto a directory",
            kind="bad_config")
    document = {"cameras": [camera.as_dict() for camera in cameras]}
    payload = json.dumps(document, indent=2) + "\n"
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(target.parent), prefix=".cameras-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, target)
    except OSError as exc:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise CamWallError(
            "cannot write the cameras config file",
            kind="bad_config") from exc
    return str(target)
