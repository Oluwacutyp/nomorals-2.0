"""Self-provision — mediapipe + the face-landmarker model.

Devon installs her own runtimes: a missing mediapipe is
installed on first use, and the model file is downloaded on
first use. Either step can fail — network down, no disk, pip
refused — and then the organ refuses BY NAME with the reason
(``FaceMeshError`` kind ``missing_mediapipe`` /
``provision_failed`` / ``missing_model``), never a silent
pass and never a stub. A caller that passes
``install=False`` / ``download=False`` gets the refusal
without an install attempt.

Model: MediaPipe Face Landmarker, float16, from Google's
public model storage — free, Apache-2.0. The install is
``mediapipe>=0.10.14,<0.11``: the Tasks API (FaceLandmarker)
is the supported path; the legacy ``mp.solutions`` API is
gone from 0.10.35, so nothing here touches it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

from .errors import FaceMeshError

__all__ = [
    "MODEL_FILE_NAME",
    "MODEL_MIN_BYTES",
    "MODEL_URL",
    "ensure_mediapipe",
    "ensure_model",
    "facemesh_home",
    "mediapipe_status",
    "model_path",
]

MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/"
             "face_landmarker/face_landmarker/float16/1/"
             "face_landmarker.task")
MODEL_FILE_NAME = "face_landmarker.task"
#: The real model is 3,758,596 bytes; anything far under that
#: is a truncated download, not a model.
MODEL_MIN_BYTES = 3_000_000
MEDIAPIPE_SPEC = "mediapipe>=0.10.14,<0.11"
INSTALL_TIMEOUT_S = 600
DOWNLOAD_TIMEOUT_S = 300


def facemesh_home(home=None) -> Path:
    """``{home or NM_HOME or ~/.nomorals}/media/facemesh``.

    Wave 208: an explicit home (the context's, threaded by the
    composed query) wins over the process-global ``NM_HOME``;
    a blank ``NM_HOME`` is unset, never a relative ``media/``
    folder under whatever directory the process happens to be
    in; a garbage-typed home is refused by name."""
    if home is not None:
        if not isinstance(home, (str, os.PathLike)) \
                or not str(home).strip():
            raise FaceMeshError(
                "facemesh home must be a path string",
                kind="bad_home")
        base = os.path.expanduser(os.fspath(home))
    else:
        raw = (os.environ.get("NM_HOME") or "").strip()
        base = os.path.expanduser(raw or "~/.nomorals")
    return Path(base) / "media" / "facemesh"


def model_path(home=None) -> Path:
    """Where the face-landmarker model file lives."""
    return facemesh_home(home) / "models" / MODEL_FILE_NAME


def _strict_bool(name: str, value) -> bool:
    """A provision flag is a real bool or a refusal — the
    string ``"false"`` must never install or download."""
    if not isinstance(value, bool):
        raise FaceMeshError(
            f"{name} must be true or false",
            kind="bad_input")
    return value


def ensure_mediapipe(*, install: bool = True):
    """Return the imported mediapipe module, installing it
    first when it is missing and installs are allowed.

    Raises FaceMeshError (kind ``missing_mediapipe`` when
    installs are refused, ``provision_failed`` when the
    install itself fails)."""
    install = _strict_bool("install", install)
    try:
        import mediapipe  # noqa: PLC0415
    except ImportError:
        if not install:
            raise FaceMeshError(
                "mediapipe is not installed and installs are "
                "refused — run `nm facemesh status` to see "
                "the install command",
                kind="missing_mediapipe") from None
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "pip", "install",
                 MEDIAPIPE_SPEC],
                capture_output=True, text=True,
                timeout=INSTALL_TIMEOUT_S)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise FaceMeshError(
                f"mediapipe install failed: {exc}",
                kind="provision_failed") from exc
        if proc.returncode != 0:
            raise FaceMeshError(
                "mediapipe install failed: "
                f"{proc.stderr.strip()[-500:]}",
                kind="provision_failed") from None
        try:
            import mediapipe  # noqa: PLC0415
        except ImportError as exc:
            raise FaceMeshError(
                "mediapipe installed but still not importable: "
                f"{exc}",
                kind="provision_failed") from exc
    return mediapipe


def ensure_model(*, download: bool = True, home=None) -> Path:
    """Return the face-landmarker model path, downloading it
    first when it is missing and downloads are allowed.

    Raises FaceMeshError (kind ``missing_model`` when
    downloads are refused or the download is bad). A symlinked
    model file, models folder or download temp is refused —
    never followed, never written through."""
    download = _strict_bool("download", download)
    path = model_path(home)
    if path.is_symlink() or path.parent.is_symlink():
        raise FaceMeshError(
            "the face-landmarker model path is a symlink — "
            "refusing to load or write through it",
            kind="model_unavailable")
    if path.is_file() and path.stat().st_size >= MODEL_MIN_BYTES:
        return path
    if not download:
        raise FaceMeshError(
            f"face-landmarker model is not at {path} and "
            "downloads are refused — run `nm facemesh status`",
            kind="missing_model")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent.is_symlink():
        raise FaceMeshError(
            "the face-landmarker models folder is a symlink — "
            "refusing to write through it",
            kind="model_unavailable")
    tmp = path.with_suffix(".task.tmp")
    if tmp.is_symlink():
        raise FaceMeshError(
            "the face-landmarker download temp is a symlink — "
            "refusing to write through it",
            kind="model_unavailable")
    try:
        with urllib.request.urlopen(
                MODEL_URL, timeout=DOWNLOAD_TIMEOUT_S) as resp, \
                open(tmp, "wb") as fh:
            shutil.copyfileobj(resp, fh)
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        raise FaceMeshError(
            f"face-landmarker model download failed: {exc}",
            kind="missing_model") from exc
    size = tmp.stat().st_size
    if size < MODEL_MIN_BYTES:
        tmp.unlink(missing_ok=True)
        raise FaceMeshError(
            "face-landmarker model download is truncated "
            f"({size} bytes) — not a model",
            kind="missing_model")
    tmp.replace(path)
    return path


def mediapipe_status(home=None) -> dict[str, object]:
    """Availability, without installing or downloading
    anything: mediapipe importable + version, model present +
    size, ffmpeg present."""
    try:
        import mediapipe  # noqa: PLC0415
        mediapipe_version = getattr(mediapipe, "__version__",
                                    "unknown")
    except ImportError:
        mediapipe_version = None
    path = model_path(home)
    symlinked = path.is_symlink() or path.parent.is_symlink()
    present = path.is_file() and not symlinked
    size = path.stat().st_size if present else 0
    return {
        "mediapipe": mediapipe_version is not None,
        "mediapipe_version": mediapipe_version,
        "model": present,
        "model_path": str(path),
        "model_bytes": size,
        "model_ok": present and size >= MODEL_MIN_BYTES,
        "model_symlink": symlinked,
        "home": str(facemesh_home(home)),
        "ffmpeg": shutil.which("ffmpeg") is not None,
    }
