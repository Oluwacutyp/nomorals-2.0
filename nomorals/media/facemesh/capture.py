"""Video to landmarks — decode with ffmpeg, detect with
MediaPipe Face Landmarker.

The decode is the repo's own shape (an ffmpeg rawvideo pipe,
the same as ``media_edit.cv_video._iter_raw_frames`` — stdlib
only, no cv2). The detection is the MediaPipe Tasks API
(``FaceLandmarker`` in VIDEO mode): the legacy
``mp.solutions`` API is gone from mediapipe 0.10.35, so
nothing here touches it.

A frame with no face is SKIPPED, not zero-filled — a missing
face is not a neutral face, and a take must not claim a
neutral expression for a frame nobody was in. The capture
reports how many frames were skipped; a video with no face
at all is refused (kind ``no_face``), never an empty take.

Live camera is captured through :mod:`nomorals.os.host_access`
(OpenCV when installed, else ffmpeg with the platform capture
device) — ``capture_camera`` grabs one frame from the host camera
and runs it through the same IMAGE-mode landmark pass as
``capture_image``. Where no camera backend exists the host layer
says so with the reason, and ``capture_camera`` refuses by name
(kind ``camera_unavailable``) rather than a stub that pretends.
"""

from __future__ import annotations

import contextlib
import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ..facemcap.take import FaceTake
from ..caps import max_detect_width
from .errors import FaceMeshError
from .provision import ensure_mediapipe, ensure_model
from .take import Landmarks, landmarks_to_take

__all__ = [
    "CaptureResult",
    "FrameFaceDetector",
    "VideoInfo",
    "capture_camera",
    "capture_image",
    "capture_video",
    "iter_video_frames",
    "probe_video",
]

#: Detection runs on frames scaled to at most this width —
#: 640 wide is plenty for 468 landmarks, and it keeps the
#: CPU pass fast.

_FFMPEG_INSTALL = (
    "ffmpeg is not installed. Install it — Debian/Ubuntu: "
    "`sudo apt install ffmpeg`; macOS: `brew install ffmpeg`; "
    "Windows: `winget install ffmpeg`; or "
    "https://ffmpeg.org/download.html.")


def _ffmpeg_bin() -> str | None:
    return shutil.which("ffmpeg")


def _ffprobe_bin() -> str | None:
    return shutil.which("ffprobe")


def _path_of(path, what: str) -> Path:
    """A capture source is a path string or a refusal — a
    garbage type never reaches Path()/ffmpeg as a crash."""
    if not isinstance(path, (str, Path)) or not str(path).strip() \
            or "\x00" in str(path):
        raise FaceMeshError(
            f"{what} needs a plain file path", kind="bad_input")
    return Path(path).expanduser()


def _name_of(name, fallback: str) -> str:
    if name is None:
        return fallback
    if not isinstance(name, str) or not name.strip():
        raise FaceMeshError(
            "a face take name must be a non-empty string",
            kind="bad_input")
    return name.strip()


def _count_of(name: str, value, *, minimum: int = 1):
    """Strict int-or-None: bool/float/string/zero are refused
    by name, never laundered to a default (wave 208)."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) \
            or value < minimum:
        raise FaceMeshError(
            f"{name} must be an integer >= {minimum}",
            kind="bad_input")
    return value


def _flag_of(name: str, value) -> bool:
    if not isinstance(value, bool):
        raise FaceMeshError(
            f"{name} must be true or false", kind="bad_input")
    return value


@dataclass
class VideoInfo:
    """What ffprobe says about a video."""
    path: str
    width: int
    height: int
    fps: float


def probe_video(path: str | Path) -> VideoInfo:
    """Width, height, fps for a video file."""
    target = _path_of(path, "probe_video")
    if target.is_dir():
        raise FaceMeshError(
            "that path is a directory, not a video file",
            kind="bad_video")
    if not target.is_file():
        raise FaceMeshError(f"no video file at {target}",
                            kind="missing_video")
    ffprobe = _ffprobe_bin()
    if ffprobe is None:
        raise FaceMeshError(_FFMPEG_INSTALL,
                            kind="missing_ffmpeg")
    try:
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "v:0",
             "-show_entries",
             "stream=width,height,r_frame_rate",
             "-of", "json", str(target)],
            capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise FaceMeshError(f"ffprobe failed on {target}: {exc}",
                            kind="bad_video") from exc
    try:
        blob = json.loads(proc.stdout or "{}")
        stream = blob["streams"][0]
        num, den = (int(part) for part in
                    stream["r_frame_rate"].split("/"))
        fps = num / den if den else 0.0
        return VideoInfo(path=str(target),
                         width=int(stream["width"]),
                         height=int(stream["height"]),
                         fps=fps)
    except (KeyError, IndexError, ValueError) as exc:
        raise FaceMeshError(
            f"ffprobe could not read {target} as a video",
            kind="bad_video") from exc


def iter_video_frames(path: str | Path, *, max_width: int | None = None):
    """Yield ``(index, time_s, rgb, width, height)`` — raw
    RGB frames through an ffmpeg pipe, scaled to at most
    ``max_width`` wide. The fps comes from ffprobe; the time
    is the frame index over it."""
    target = _path_of(path, "iter_video_frames")
    max_width = _count_of("max_width", max_width)
    if not target.is_file():
        raise FaceMeshError(f"no video file at {target}",
                            kind="missing_video")
    exe = _ffmpeg_bin()
    if not exe:
        raise FaceMeshError(_FFMPEG_INSTALL,
                            kind="missing_ffmpeg")
    info = probe_video(target)
    _width_cap = max_detect_width() if max_width is None else int(max_width)
    scale = (1.0 if not _width_cap or not info.width
             else min(1.0, _width_cap / info.width))
    w = max(1, round(info.width * scale))
    h = max(1, round(info.height * scale))
    size = w * h * 3
    cmd = [exe, "-hide_banner", "-loglevel", "error",
           "-i", str(target),
           "-vf", f"scale={w}:{h}",
           "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    index = 0
    try:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            time_s = index / info.fps if info.fps else 0.0
            yield index, time_s, bytes(buf), w, h
            index += 1
    finally:
        with contextlib.suppress(OSError):
            proc.stdout.close()
        proc.wait()
    if proc.returncode not in (0, None):
        raise FaceMeshError(
            f"ffmpeg failed decoding {target} "
            f"(rc={proc.returncode})",
            kind="bad_video")


@dataclass
class CaptureResult:
    """A capture run: the take plus what it cost."""
    take: FaceTake
    frames_read: int
    frames_with_face: int
    frames_skipped: int
    #: The first detected frame's raw landmarks, so a caller
    #: can inspect the geometry the take was built from.
    first_landmarks: Landmarks | None = None


def _landmarker(*, model_path: str, mode: str, install: bool = True):
    """A FaceLandmarker in IMAGE or VIDEO mode, or the reason
    it could not be built. The import failure on Linux is
    usually a missing native lib (libGLESv2/libEGL) — the
    message names it, because a bare ImportError hides it."""
    ensure_mediapipe(install=install)
    try:
        from mediapipe.tasks.python import BaseOptions  # noqa: PLC0415
        from mediapipe.tasks.python.vision import FaceLandmarker, FaceLandmarkerOptions, RunningMode  # noqa: PLC0415
    except ImportError as exc:
        raise FaceMeshError(
            "mediapipe imported but its Tasks vision API did "
            f"not: {exc} — on Linux this is usually a missing "
            "system library (libGLESv2.so.2 / libEGL.so.1); "
            "install libgles2 + libegl1",
            kind="missing_system_lib") from exc
    running = (RunningMode.VIDEO if mode == "VIDEO"
               else RunningMode.IMAGE)
    options = FaceLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=model_path),
        running_mode=running,
        num_faces=1,
        output_face_blendshapes=False,
        output_facial_transformation_matrixes=True)
    try:
        return FaceLandmarker.create_from_options(options)
    except Exception as exc:  # noqa: BLE001 - mediapipe's
        # native errors are opaque; the message carries them.
        raise FaceMeshError(
            f"FaceLandmarker would not start: {exc}",
            kind="missing_model") from exc


def _mp_image(rgb: bytes, width: int, height: int):
    """Raw RGB bytes to a MediaPipe image."""
    import numpy as np  # noqa: PLC0415
    from mediapipe import Image as MpImage  # noqa: PLC0415
    from mediapipe import ImageFormat  # noqa: PLC0415
    arr = np.frombuffer(rgb, dtype=np.uint8).reshape(
        height, width, 3)
    return MpImage(image_format=ImageFormat.SRGB, data=arr)


def _matrix_of(result, index: int = 0):
    """The head matrix for face ``index``: in mediapipe
    0.10.35 it arrives as a plain 4x4 numpy array, not an
    object with ``.matrix_rows`` — take the array when that
    is what it is, and the rows when it is an object."""
    matrices = getattr(result, "facial_transformation_matrixes",
                       None)
    if not matrices or index >= len(matrices):
        return None
    entry = matrices[index]
    rows = getattr(entry, "matrix_rows", None)
    if rows is not None:
        return [[float(v) for v in row] for row in rows]
    return entry


def _landmarks_of(result, index: int = 0) -> Landmarks | None:
    faces = getattr(result, "face_landmarks", None)
    if not faces or index >= len(faces):
        return None
    return [(float(pt.x), float(pt.y), float(pt.z))
            for pt in faces[index]]


class FrameFaceDetector:
    """One live video frame to a face observation.

    A single IMAGE-mode landmarker held across frames — the
    landmarker is the expensive part to build, so a caller that
    watches a room (the LiveKit video session) builds one of
    these and feeds it every frame instead of opening a new
    landmarker per frame. :meth:`detect` returns a plain-dict
    summary (JSON-safe, journal-safe — no raw landmark arrays),
    or ``{"face": False, ...}`` when the frame holds no face:
    a missing face is reported, never zero-filled. Raises
    ``FaceMeshError`` at construction when mediapipe or the
    model is unavailable — the caller names the reason and
    carries on without face watch instead of faking a face.
    """

    def __init__(self, *, install: bool = True,
                 download: bool = True, home=None) -> None:
        install = _flag_of("install", install)
        download = _flag_of("download", download)
        # Lazy: the blendshape math is only needed when a detector
        # actually runs, not at import.
        from .landmarks import landmarks_to_blendshapes, matrix_to_euler_zxy  # noqa: PLC0415

        self._to_blendshapes = landmarks_to_blendshapes
        self._to_euler = matrix_to_euler_zxy
        # mediapipe first: when it is absent the refusal names it,
        # instead of the model check below blaming a missing file.
        ensure_mediapipe(install=install)
        model = ensure_model(download=download, home=home)
        self._landmarker = _landmarker(
            model_path=str(model), mode="IMAGE", install=install)
        self._closed = False

    def detect(self, rgb: bytes, width: int, height: int
               ) -> dict[str, object]:
        """One RGB24 frame to its face observation.

        ``{"face": True, "landmarks": 468, "smile": 0.0..1,
        "jaw_open": 0.0..1, "blink_left": 0.0..1,
        "blink_right": 0.0..1, "head_deg": (z, x, y) | None,
        "center": (x, y), "size": w}`` — centre/size are
        normalised 0..1 face-box fractions. ``{"face": False}``
        when no face is in the frame.
        """
        if self._closed:
            raise FaceMeshError("face detector is closed",
                                kind="missing_model")
        if not isinstance(rgb, (bytes, bytearray)) \
                or isinstance(width, bool) \
                or isinstance(height, bool) \
                or not isinstance(width, int) \
                or not isinstance(height, int) \
                or width < 1 or height < 1:
            raise FaceMeshError(
                "a frame is RGB24 bytes with integer "
                "width/height >= 1", kind="bad_landmarks")
        if len(rgb) != width * height * 3:
            raise FaceMeshError(
                f"frame is {len(rgb)} bytes for a {width}x{height} "
                "RGB24 frame",
                kind="bad_landmarks")
        result = self._landmarker.detect(_mp_image(rgb, width, height))
        lm = _landmarks_of(result)
        if lm is None:
            return {"face": False}
        weights = self._to_blendshapes(lm)
        xs = [pt[0] for pt in lm]
        ys = [pt[1] for pt in lm]
        head: tuple[float, float, float] | None = None
        matrix = _matrix_of(result)
        if matrix is not None:
            try:
                head = self._to_euler(matrix)
            except FaceMeshError:
                head = None
        smile = (float(weights.get("mouthSmileLeft", 0.0))
                 + float(weights.get("mouthSmileRight", 0.0))) / 2.0
        return {
            "face": True,
            "landmarks": len(lm),
            "smile": round(min(1.0, max(0.0, smile)), 3),
            "jaw_open": round(float(weights.get("jawOpen", 0.0)), 3),
            "blink_left": round(
                float(weights.get("eyeBlinkLeft", 0.0)), 3),
            "blink_right": round(
                float(weights.get("eyeBlinkRight", 0.0)), 3),
            "head_deg": ([round(v, 1) for v in head]
                         if head is not None else None),
            "center": [round((min(xs) + max(xs)) / 2, 3),
                       round((min(ys) + max(ys)) / 2, 3)],
            "size": round(max(max(xs) - min(xs), max(ys) - min(ys)),
                          3),
        }

    def close(self) -> None:
        """Release the landmarker. Idempotent."""
        if self._closed:
            return
        self._closed = True
        with contextlib.suppress(Exception):  # noqa: BLE001 — best effort
            self._landmarker.close()

    def __enter__(self) -> FrameFaceDetector:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def capture_video(path: str | Path, *, name: str | None = None,
                  max_frames: int | None = None,
                  max_width: int | None = None,
                  install: bool = True,
                  download: bool = True,
                  home=None) -> CaptureResult:
    """A video file to a face take: decode, detect every
    frame, map the landmarks, register nothing — the caller
    names the take and keeps it. Frames with no face are
    skipped and counted; a video with no face at all is
    refused."""
    target = _path_of(path, "capture_video")
    max_frames = _count_of("max_frames", max_frames)
    max_width = _count_of("max_width", max_width)
    install = _flag_of("install", install)
    download = _flag_of("download", download)
    take_name = _name_of(name, target.stem or "take")
    info = probe_video(target)
    model = ensure_model(download=download, home=home)
    landmarker = _landmarker(model_path=str(model), mode="VIDEO",
                            install=install)
    frames: list[tuple[float, Landmarks]] = []
    matrices: list[object | None] = []
    read = 0
    skipped = 0
    try:
        for _index, time_s, rgb, w, h in iter_video_frames(
                target, max_width=max_width):
            if max_frames is not None and read >= max_frames:
                break
            read += 1
            image = _mp_image(rgb, w, h)
            result = landmarker.detect_for_video(
                image, int(time_s * 1000))
            lm = _landmarks_of(result)
            if lm is None:
                skipped += 1
                continue
            frames.append((time_s, lm))
            matrices.append(_matrix_of(result))
    finally:
        # A landmarker left unclosed dies noisily at GC time
        # (the native dispatcher is already gone) — close it.
        landmarker.close()
    if not frames:
        raise FaceMeshError(
            f"no face found in any of {read} frames of "
            f"{target} — nothing to capture",
            kind="no_face")
    take = landmarks_to_take(
        take_name, frames, matrices,
        fps=info.fps, source=str(target))
    return CaptureResult(take=take, frames_read=read,
                         frames_with_face=len(frames),
                         frames_skipped=skipped,
                         first_landmarks=frames[0][1])


def capture_image(path: str | Path, *, name: str | None = None,
                  install: bool = True,
                  download: bool = True,
                  home=None) -> CaptureResult:
    """One still image to a one-frame face take (IMAGE mode).
    The rest baseline is the population default — a single
    frame has no video to calibrate from."""
    target = _path_of(path, "capture_image")
    install = _flag_of("install", install)
    download = _flag_of("download", download)
    take_name = _name_of(name, target.stem or "take")
    if target.is_dir():
        raise FaceMeshError(
            "that path is a directory, not an image file",
            kind="bad_image")
    if not target.is_file():
        raise FaceMeshError(f"no image file at {target}",
                            kind="missing_video")
    from PIL import Image as PilImage  # noqa: PLC0415
    # Decode before provisioning: a corrupt image is refused
    # by name without an install/download attempt first.
    try:
        with PilImage.open(target) as pil:
            rgb = pil.convert("RGB")
            w, h = rgb.size
            raw = rgb.tobytes()
    except Exception as exc:  # noqa: BLE001 - named, not raised
        raise FaceMeshError(
            "that file could not be read as an image",
            kind="bad_image") from exc
    model = ensure_model(download=download, home=home)
    landmarker = _landmarker(model_path=str(model), mode="IMAGE",
                            install=install)
    try:
        result = landmarker.detect(_mp_image(raw, w, h))
    finally:
        landmarker.close()
    lm = _landmarks_of(result)
    if lm is None:
        raise FaceMeshError(f"no face found in {target}",
                            kind="no_face")
    take = landmarks_to_take(
        take_name, [(0.0, lm)],
        [_matrix_of(result)], fps=1.0, source=str(target))
    return CaptureResult(take=take, frames_read=1,
                         frames_with_face=1, frames_skipped=0,
                         first_landmarks=lm)


def capture_camera(*args, **kwargs):
    """Live camera capture — one frame from the host camera, as a take.

    Grabs a still through :mod:`nomorals.os.host_access` (OpenCV when
    installed, else ffmpeg) and runs it through the same IMAGE-mode
    landmark pass as :func:`capture_image`. ``name`` names the take;
    ``device`` picks the camera index (default 0). Where no camera
    backend exists this refuses by name (kind
    ``camera_unavailable``), with the host layer's reason.
    """
    import tempfile  # noqa: PLC0415 - only the camera path needs it

    from ...os.host_access import capture_camera_image

    if args:
        raise FaceMeshError(
            "capture_camera takes name/device/width/height/"
            "home by keyword", kind="bad_input")
    unknown = sorted(set(kwargs) - {"name", "device", "width",
                                     "height", "home",
                                     "install", "download"})
    if unknown:
        raise FaceMeshError(
            f"unknown capture_camera option(s): "
            f"{', '.join(unknown)}", kind="bad_input")
    name = _name_of(kwargs.pop("name", None), "camera")
    device = _count_of("device", kwargs.pop("device", 0),
                       minimum=0)
    width = _count_of("width", kwargs.pop("width", 1280))
    height = _count_of("height", kwargs.pop("height", 720))
    home = kwargs.pop("home", None)
    install = _flag_of("install", kwargs.pop("install", True))
    download = _flag_of("download",
                        kwargs.pop("download", True))
    grabbed = capture_camera_image(
        Path(tempfile.mkdtemp(prefix="devon-camera-")) / "frame.jpg",
        device=device, width=width, height=height)
    if not grabbed.get("ok"):
        raise FaceMeshError(
            "live camera capture unavailable — "
            f"{grabbed.get('reason') or grabbed.get('error')}",
            kind="camera_unavailable")
    try:
        return capture_image(grabbed["path"], name=name,
                             install=install,
                             download=download, home=home)
    finally:
        with contextlib.suppress(OSError):
            Path(grabbed["path"]).unlink()
            Path(grabbed["path"]).parent.rmdir()
