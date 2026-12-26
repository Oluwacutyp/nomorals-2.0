"""The face take — a mapped LiveLink recording, ready to play.

A :class:`FaceTake` is the clone's ``AnimationClip`` in Devon's
shape: one frame per CSV row, each frame carrying the rig
blendshape weights and the bone rotations the mapping produced.
A :class:`FaceTakePlayer` steps it one frame per tick — the
same shape as the show's :class:`TakePlayer`, over face frames
instead of skeleton frames — and its payload is the store's
``face`` channel shape, so the show's face plugin can write it
straight into the mocap store.

The take also converts both ways across the organs that
already exist: its frames become :class:`FaceInput`s (so a
rig session drives it frame by frame), and its bones become
:class:`SkeletonFrame`s (the skeleton-frame shape — the
bones are rig-named, so a take played through a
source-dialect remap needs the face overlay, not the raw
frame: :func:`drive_take` and the show's face plugin apply
it; the driven poses export through the rig's BVH export).
"""

from __future__ import annotations

import json
import math
import os
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from ..mocap.bvh import SkeletonFrame
from ..rig.driver import FaceInput
from .errors import FaceMocapError

__all__ = [
    "FaceFrame",
    "FaceTake",
    "FaceTakePlayer",
    "drive_take",
    "export_take_json",
    "render_frame",
]


def _finite(value: Any) -> bool:
    return not isinstance(value, bool) \
        and isinstance(value, (int, float)) \
        and math.isfinite(value)


@dataclass(frozen=True)
class FaceFrame:
    """One mapped frame: seconds from the take's start, rig
    blendshape weights, and bone rotations in ``(z, x, y)``
    degrees."""

    time_s: float
    blendshapes: dict[str, float]
    bones: dict[str, tuple[float, float, float]]

    def __post_init__(self) -> None:
        # Wave 213: garbage is refused at construction — a
        # bool/NaN weight or a bare-string bone ("123" would
        # char-split into three rotations) never reaches a
        # drive, a render or an export.
        if not _finite(self.time_s) or self.time_s < 0:
            raise FaceMocapError(
                "a face frame time must be a finite number "
                ">= 0 (0 is the first frame, kept real)",
                kind="bad_take")
        object.__setattr__(self, "time_s", float(self.time_s))
        if not isinstance(self.blendshapes, dict) \
                or any(not isinstance(k, str) or not k.strip()
                       or not _finite(v)
                       for k, v in self.blendshapes.items()):
            raise FaceMocapError(
                "face frame blendshapes must map names to "
                "finite weights (0.0 is a real weight)",
                kind="bad_take")
        object.__setattr__(self, "blendshapes", {
            k.strip(): float(v)
            for k, v in self.blendshapes.items()})
        if not isinstance(self.bones, dict):
            raise FaceMocapError(
                "face frame bones must map names to "
                "(z, x, y) rotations", kind="bad_take")
        bones: dict[str, tuple[float, float, float]] = {}
        for name, values in self.bones.items():
            if not isinstance(name, str) or not name.strip() \
                    or isinstance(values, (str, bytes)) \
                    or not isinstance(values, (list, tuple)) \
                    or len(values) != 3 \
                    or any(not _finite(v) for v in values):
                raise FaceMocapError(
                    "face frame bones must map names to three "
                    "finite (z, x, y) rotations",
                    kind="bad_take")
            bones[name.strip()] = (
                float(values[0]), float(values[1]),
                float(values[2]))
        object.__setattr__(self, "bones", bones)

    def to_dict(self) -> dict[str, Any]:
        """The frame as plain JSON-able data."""
        return {
            "time_s": self.time_s,
            "blendshapes": dict(self.blendshapes),
            "bones": {name: list(values)
                      for name, values in self.bones.items()},
        }


@dataclass
class FaceTake:
    """A mapped face recording: frames, fps, the morphs it
    carries, and the CSV morphs no mapping entry named."""

    name: str
    root_name: str
    fps: float
    morph_names: list[str]
    frames: list[FaceFrame]
    unmapped: tuple[str, ...] = ()
    source: str = ""

    def __post_init__(self) -> None:
        # Wave 208: garbage types are refused at construction,
        # not discovered as crashes mid-drive (bool fps is 1,
        # NaN fps passes every <= check, a dict frame has no
        # blendshapes to drive).
        if not isinstance(self.name, str) \
                or not self.name.strip():
            raise FaceMocapError(
                "a face take needs a name", kind="bad_take")
        self.name = self.name.strip()
        if not isinstance(self.root_name, str):
            raise FaceMocapError(
                "a face take root must be a name",
                kind="bad_take")
        self.root_name = self.root_name.strip()
        if not isinstance(self.source, str):
            raise FaceMocapError(
                "a face take source must be text",
                kind="bad_take")
        if not isinstance(self.frames, (list, tuple)) \
                or not self.frames \
                or not all(isinstance(f, FaceFrame)
                           for f in self.frames):
            raise FaceMocapError(
                "a face take needs at least one FaceFrame",
                kind="bad_take")
        if not _finite(self.fps) or self.fps <= 0:
            raise FaceMocapError(
                "face take fps must be a positive finite "
                "number (0 is refused, never widened)",
                kind="bad_take")
        self.fps = float(self.fps)
        if isinstance(self.morph_names, (str, bytes)) \
                or not isinstance(self.morph_names,
                                  (list, tuple)) \
                or not all(isinstance(m, str) and m.strip()
                           for m in self.morph_names):
            raise FaceMocapError(
                "a face take morph_names must be names "
                "(a bare string is never char-split)",
                kind="bad_take")
        self.morph_names = [m.strip()
                            for m in self.morph_names]
        if len(set(self.morph_names)) != len(self.morph_names):
            raise FaceMocapError(
                "a face take names a morph twice",
                kind="bad_take")
        if isinstance(self.unmapped, (str, bytes)) \
                or not isinstance(self.unmapped, (list, tuple)) \
                or not all(isinstance(u, str) and u.strip()
                           for u in self.unmapped):
            raise FaceMocapError(
                "a face take unmapped must be morph names "
                "(a bare string is never char-split)",
                kind="bad_take")
        self.unmapped = tuple(u.strip() for u in self.unmapped)
        self.frames = list(self.frames)

    @property
    def total(self) -> int:
        """Frames in the take."""
        return len(self.frames)

    @property
    def duration_s(self) -> float:
        """Seconds from the first frame to the last."""
        return (len(self.frames) - 1) / self.fps if self.fps else 0.0

    def player(self) -> FaceTakePlayer:
        """A player over this take."""
        return FaceTakePlayer(self)

    def to_face_inputs(self) -> list[FaceInput]:
        """Every frame as rig face input."""
        return [FaceInput(blendshapes=dict(frame.blendshapes))
                for frame in self.frames]

    def to_skeleton_frames(self) -> list[SkeletonFrame]:
        """Every frame's bones as a skeleton frame — the shape
        the show's take player and the rig's BVH export read.
        A frame names only the bones its mapping drove; the
        driver holds the rest at rest."""
        return [SkeletonFrame(values={
            name: tuple(values)
            for name, values in frame.bones.items()})
            for frame in self.frames]

    def to_dict(self) -> dict[str, Any]:
        """The take's summary, as data."""
        return {
            "name": self.name,
            "root": self.root_name,
            "fps": self.fps,
            "frames": len(self.frames),
            "duration_s": round(self.duration_s, 3),
            "morphs": list(self.morph_names),
            "unmapped": list(self.unmapped),
            # Summary only: the file's name, never the
            # owner's full path (wave 213 path-echo fix;
            # to_json keeps the recorded source for the
            # owner's own round-trip file).
            "source": Path(self.source).name
            if self.source else "",
        }

    def to_json(self) -> dict[str, Any]:
        """The whole take, as JSON-able data — the shape the
        loader reads back, so a take persists across restarts."""
        return {
            "format": "face-take-v1",
            "name": self.name,
            "root": self.root_name,
            "fps": self.fps,
            "morphs": list(self.morph_names),
            "unmapped": list(self.unmapped),
            "source": self.source,
            "frames": [frame.to_dict() for frame in self.frames],
        }

    @classmethod
    def from_json(cls, blob: Any, *, where: str = "take"
                  ) -> FaceTake:
        """Rebuild a take from :meth:`to_json` output. A blob
        with the wrong format, no frames, or a malformed frame
        is refused by name."""
        if not isinstance(blob, dict):
            raise FaceMocapError(
                f"{where} must be a JSON object",
                kind="bad_take")
        if blob.get("format") != "face-take-v1":
            raise FaceMocapError(
                f"{where} is not a face take "
                f"(format={blob.get('format')!r})",
                kind="bad_take")
        fps = blob.get("fps")
        if not _finite(fps) or fps <= 0:
            raise FaceMocapError(
                f"{where} needs a positive finite 'fps' "
                "(true/0/NaN are refused, never widened)",
                kind="bad_take")
        raw_frames = blob.get("frames")
        if not isinstance(raw_frames, list) or not raw_frames:
            raise FaceMocapError(
                f"{where} needs at least one frame",
                kind="bad_take")
        frames: list[FaceFrame] = []
        for index, raw in enumerate(raw_frames):
            if not isinstance(raw, dict):
                raise FaceMocapError(
                    f"{where} frame {index} must be an object",
                    kind="bad_take")
            blend = raw.get("blendshapes")
            bones = raw.get("bones")
            if not isinstance(blend, dict) or not isinstance(
                    bones, dict):
                raise FaceMocapError(
                    f"{where} frame {index} needs 'blendshapes' "
                    f"and 'bones' objects",
                    kind="bad_take")
            # FaceFrame refuses bool/NaN/string values and a
            # bare-string bone (never char-split); time_s 0
            # is the first frame, kept real.
            time_s = raw.get("time_s", index / fps)
            if not _finite(time_s):
                raise FaceMocapError(
                    f"{where} frame {index} needs a finite "
                    "'time_s'", kind="bad_take")
            try:
                frames.append(FaceFrame(
                    time_s=float(time_s),
                    blendshapes=dict(blend),
                    bones=dict(bones)))
            except FaceMocapError as exc:
                raise FaceMocapError(
                    f"{where} frame {index}: {exc}",
                    kind="bad_take") from exc
        morphs = blob.get("morphs")
        if not isinstance(morphs, list) \
                or not all(isinstance(m, str) and m.strip()
                           for m in morphs):
            raise FaceMocapError(
                f"{where} needs a 'morphs' list of names",
                kind="bad_take")
        unmapped = blob.get("unmapped", [])
        if not isinstance(unmapped, list) \
                or not all(isinstance(u, str) and u.strip()
                           for u in unmapped):
            raise FaceMocapError(
                f"{where} 'unmapped' must be a list of names "
                "(a bare string is never char-split)",
                kind="bad_take")
        name = blob.get("name", "from-json")
        root = blob.get("root", "")
        source = blob.get("source", "")
        if not isinstance(name, str) or not name.strip() \
                or not isinstance(root, str) \
                or not isinstance(source, str):
            raise FaceMocapError(
                f"{where} name/root/source must be text",
                kind="bad_take")
        return cls(
            name=name, root_name=root, fps=float(fps),
            morph_names=list(morphs), frames=frames,
            unmapped=tuple(unmapped), source=source)


class FaceTakePlayer:
    """One face take, played frame by frame."""

    def __init__(self, take: FaceTake) -> None:
        if not isinstance(take, FaceTake):
            raise FaceMocapError(
                "a face player needs a FaceTake",
                kind="bad_take")
        self.take = take
        self.name = take.name
        self._index = 0

    @property
    def index(self) -> int:
        """Frames played so far."""
        return self._index

    @property
    def total(self) -> int:
        """Frames in the take."""
        return self.take.total

    @property
    def exhausted(self) -> bool:
        """True once every frame has played."""
        return self._index >= len(self.take.frames)

    def next(self) -> FaceFrame | None:
        """The next frame, or None when the take is spent."""
        if self.exhausted:
            return None
        frame = self.take.frames[self._index]
        self._index += 1
        return frame

    def reset(self) -> None:
        """Play from the first frame again."""
        self._index = 0

    def payload(self, frame: FaceFrame) -> dict[str, Any]:
        """One frame as a ``face``-channel payload — the shape
        the rig plugin reads back: blendshapes, bone rotations,
        the frame number and its time."""
        if not isinstance(frame, FaceFrame):
            raise FaceMocapError(
                "a face payload needs a FaceFrame",
                kind="bad_take")
        return {
            "blendshapes": dict(frame.blendshapes),
            "bones": {name: list(values)
                      for name, values in frame.bones.items()},
            "frame": self._index - 1,
            "time_s": frame.time_s,
        }

    def to_dict(self) -> dict[str, Any]:
        """The player's state, as data."""
        return {
            "name": self.name,
            "index": self._index,
            "total": self.total,
            "exhausted": self.exhausted,
        }


def drive_take(session: Any, take: FaceTake) -> list[Any]:
    """Drive a whole face take through a rig session, one
    frame at a time, and return the posed frames.

    The take's bones are already rig-named — the mapping
    names the rig bone the rotation lands on — so they must
    NOT go through the driver's source-dialect remap (it
    drops rig names as unmapped: the BVH table maps
    ``Head`` → ``head`` and knows no ``head``). Each frame's
    blendshapes drive through the session (the body holds at
    rest — a face take has no body), then the frame's bones
    overlay the posed rotations, the same rule the show's
    face plugin uses: bones the rig has win, anything else
    is named on the pose's ``unmapped`` tuple, never silently
    carried or dropped. The driver's smoothing state resets
    first, so a second drive of the same take plays the same
    poses."""
    if not isinstance(take, FaceTake) or take.total == 0:
        raise FaceMocapError("drive_take needs a face take "
                             "with at least one frame",
                             kind="bad_take")
    if session is None or not hasattr(session, "drive_frame") \
            or not hasattr(session, "driver") \
            or not hasattr(session, "rig"):
        raise FaceMocapError(
            "drive_take needs a rig session", kind="bad_rig")
    session.driver.reset()
    rig_bones = {bone.name for bone in session.rig.bones}
    faces = take.to_face_inputs()
    posed: list[Any] = []
    for frame, face in zip(take.frames, faces, strict=True):
        pose = session.drive_frame(None, face)
        known = {name: values
                 for name, values in frame.bones.items()
                 if name in rig_bones}
        unknown = tuple(sorted(set(frame.bones) - rig_bones))
        if not known and not unknown:
            posed.append(pose)
            continue
        posed.append(replace(
            pose,
            rotations={**pose.rotations, **known},
            unmapped=tuple(pose.unmapped) + unknown))
    return posed


def _output_target(output: Any, *, suffix: str,
                   what: str) -> Path:
    """An output path validated before anything is written:
    a real path string with the right suffix, never a
    symlink (refused, not followed onto its victim), never
    a directory. No path is echoed in a refusal."""
    if not isinstance(output, (str, Path)) \
            or not str(output).strip() or "\x00" in str(output):
        raise FaceMocapError(
            f"{what} output must be a path string",
            kind="bad_output")
    target = Path(output).expanduser()
    if target.suffix.lower() != suffix:
        raise FaceMocapError(
            f"{what} output must end in {suffix}",
            kind="bad_output")
    if target.is_symlink():
        raise FaceMocapError(
            f"refusing to write {what} through a symlink",
            kind="symlink_output")
    if target.is_dir():
        raise FaceMocapError(
            f"{what} output is a directory",
            kind="bad_output")
    return target


def _atomic_write(target: Path, data: bytes, *,
                  what: str) -> Path:
    """Write bytes atomically beside the target, then
    replace — a failure mid-write leaves the old file (or
    no file), never a half-written take/render."""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=str(target.parent), prefix=".facemcap-",
            suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, target)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise
    except OSError as exc:
        raise FaceMocapError(
            f"cannot write {what} output",
            kind="unwritable_output") from exc
    return target.resolve()


def export_take_json(take: FaceTake,
                     output: str | Path) -> dict[str, Any]:
    """Write the take as a face-take JSON file, atomically.
    A symlinked output is refused, never followed."""
    if not isinstance(take, FaceTake):
        raise FaceMocapError(
            "export needs a face take", kind="bad_take")
    target = _output_target(output, suffix=".json",
                            what="export")
    data = json.dumps(take.to_json(), indent=1).encode(
        "utf-8")
    written = _atomic_write(target, data, what="export")
    return {"take": take.name, "path": str(written),
            "frames": take.total}


def render_frame(session: Any, take: FaceTake, index: int,
                 output: str | Path) -> dict[str, Any]:
    """Render one frame of a take as a PNG: the take is driven
    to that frame (smoothing state matters), then the pose
    renders to exactly ``output``. An out-of-range frame is
    refused by name; validation (index, output, Pillow)
    runs before the drive or any directory is created, and
    the PNG lands atomically — a symlinked output is
    refused, never followed."""
    if not isinstance(take, FaceTake):
        raise FaceMocapError(
            "render needs a face take", kind="bad_take")
    if isinstance(index, bool) or not isinstance(index, int):
        raise FaceMocapError(
            "frame index must be an integer "
            "(0 is the first frame, kept real)",
            kind="bad_frame")
    if index < 0 or index >= take.total:
        raise FaceMocapError(
            f"take {take.name!r} has frames 0..{take.total - 1}, "
            f"got {index}",
            kind="bad_frame")
    target = _output_target(output, suffix=".png",
                            what="render")
    try:
        from PIL import Image
    except ImportError as exc:
        raise FaceMocapError(
            "rendering a face frame needs Pillow — it is not "
            "installed on this machine (pip install Pillow)",
            kind="missing_pil") from exc
    posed = drive_take(session, take)
    rgb = session.render_frame(posed[index])
    import io
    buffer = io.BytesIO()
    Image.frombytes("RGB", (session.width, session.height),
                    rgb).save(buffer, format="PNG")
    written = _atomic_write(target, buffer.getvalue(),
                            what="render")
    return {"take": take.name, "frame": index,
            "path": str(written), "rig": session.rig.name,
            "width": session.width, "height": session.height}
