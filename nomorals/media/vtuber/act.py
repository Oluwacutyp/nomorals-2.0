"""A VTuber act — a scripted performance, timed to a clock.

An act is data: a name, the character that performs it, the fps
its beats are timed against, and beats sorted by time. A beat is
one cue at one moment:

* ``say`` — a line of dialogue; the rig's text→viseme path speaks
  it (uniform timing, as the driver documents).
* ``expression`` — a named expression from the character, held for
  ``duration_s`` (default 2.0s).
* ``gesture`` — a named gesture from the character, held for
  ``duration_s`` (default 2.0s).
* ``camera`` — a shot name; the active shot until the next camera
  beat.
* ``take`` — a body take path (.bvh/.json) loaded into the show.
* ``face_take`` — a face take path (manifest/.morph_anim.json/.csv)
  loaded into the show.

A beat with nothing to do is refused at load — a beat that fires
and does nothing is a silent no-op, and this organ does not do
silent. Times are non-negative seconds; beats arrive sorted by
``at`` (stable) whatever order the file lists them in.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .errors import VtuberError

__all__ = [
    "Act",
    "Beat",
]

#: The fields a beat may carry. Anything else in a beat is refused
#: by name — a typo in a beat must not silently become nothing.
BEAT_FIELDS = frozenset({
    "at", "say", "expression", "gesture", "camera", "take",
    "face_take", "duration_s",
})

#: The fields that do something on a beat. A beat with none of
#: these is refused.
BEAT_ACTIONS = frozenset({
    "say", "expression", "gesture", "camera", "take", "face_take",
})

DEFAULT_HOLD_S = 2.0


@dataclass(frozen=True)
class Beat:
    """One cue at one moment of the act."""

    at: float
    say: str | None = None
    expression: str | None = None
    gesture: str | None = None
    camera: str | None = None
    take: str | None = None
    face_take: str | None = None
    duration_s: float = DEFAULT_HOLD_S

    def to_dict(self) -> dict[str, Any]:
        """The beat as plain JSON-able data (empty fields out)."""
        data: dict[str, Any] = {"at": self.at}
        if self.say is not None:
            data["say"] = self.say
        if self.expression is not None:
            data["expression"] = self.expression
        if self.gesture is not None:
            data["gesture"] = self.gesture
        if self.camera is not None:
            data["camera"] = self.camera
        if self.take is not None:
            data["take"] = self.take
        if self.face_take is not None:
            data["face_take"] = self.face_take
        if (self.expression is not None or self.gesture is not None
                or self.say is not None):
            data["duration_s"] = self.duration_s
        return data


@dataclass
class Act:
    """A scripted performance: beats on a clock."""

    name: str
    character: str
    fps: float = 15.0
    beats: list[Beat] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) \
                or not isinstance(self.character, str):
            raise VtuberError(
                "act name and character must be strings",
                kind="bad_act")
        self.name = self.name.strip()
        if not self.name:
            raise VtuberError("act name must not be empty",
                              kind="bad_act")
        self.character = self.character.strip()
        if not self.character:
            raise VtuberError(
                f"act {self.name!r} names no character",
                kind="bad_act")
        if isinstance(self.fps, bool) \
                or not isinstance(self.fps, (int, float)) \
                or not math.isfinite(self.fps) or self.fps <= 0:
            raise VtuberError(
                f"act {self.name!r} fps must be positive, got "
                f"{self.fps}",
                kind="bad_act")
        self.beats = sorted(self.beats, key=lambda b: b.at)

    # -- serialisation ----------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        """The act as plain JSON-able data."""
        return {
            "name": self.name,
            "character": self.character,
            "fps": self.fps,
            "beats": [beat.to_dict() for beat in self.beats],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Act:
        """Build an act from data, validated."""
        if not isinstance(data, dict):
            raise VtuberError(
                f"act must be a mapping, got {type(data).__name__}",
                kind="bad_act")
        raw_beats = data.get("beats")
        if not isinstance(raw_beats, list):
            raise VtuberError(
                f"act {data.get('name')!r} needs a 'beats' list",
                kind="bad_act")
        beats: list[Beat] = []
        for index, raw in enumerate(raw_beats):
            beats.append(_beat_from_dict(index, raw))
        # fps 0/False/"15" is refused, never silently 15.0 —
        # only an absent/null fps takes the default.
        raw_fps = data.get("fps")
        if raw_fps is None:
            fps = 15.0
        elif isinstance(raw_fps, bool) \
                or not isinstance(raw_fps, (int, float)) \
                or not math.isfinite(raw_fps):
            raise VtuberError(
                f"act {data.get('name')!r} fps must be a number",
                kind="bad_act")
        else:
            fps = float(raw_fps)
        raw_name = data.get("name")
        raw_character = data.get("character")
        if raw_name is not None and not isinstance(raw_name, str):
            raise VtuberError(
                "act 'name' must be a string", kind="bad_act")
        if raw_character is not None \
                and not isinstance(raw_character, str):
            raise VtuberError(
                "act 'character' must be a string",
                kind="bad_act")
        return cls(
            name=raw_name or "",
            character=raw_character or "",
            fps=fps,
            beats=beats)

    @classmethod
    def from_file(cls, path: str | Path) -> Act:
        """Load an act from a JSON file (``.vtact.json``)."""
        if not isinstance(path, (str, Path)) or not str(path).strip():
            raise VtuberError(
                "act path must be a path string", kind="bad_act")
        target = Path(path).expanduser()
        if target.is_dir():
            raise VtuberError(
                f"act path {target} is a directory",
                kind="bad_act")
        if not target.exists():
            raise VtuberError(f"no act file at {target}",
                              kind="missing_act")
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except (ValueError, OSError) as exc:
            raise VtuberError(
                f"act file at {target} is unreadable: {exc}",
                kind="bad_act") from exc
        return cls.from_dict(data)


def _beat_from_dict(index: int, raw: Any) -> Beat:
    """One beat, validated."""
    if not isinstance(raw, dict):
        raise VtuberError(
            f"beat {index} must be a mapping, got "
            f"{type(raw).__name__}",
            kind="bad_beat")
    unknown = set(raw) - BEAT_FIELDS
    if unknown:
        raise VtuberError(
            f"beat {index} has unknown fields "
            f"{', '.join(sorted(unknown))} — a beat carries "
            f"{', '.join(sorted(BEAT_FIELDS))}",
            kind="bad_beat")
    if not (set(raw) & BEAT_ACTIONS):
        raise VtuberError(
            f"beat {index} does nothing — a beat needs one of "
            f"{', '.join(sorted(BEAT_ACTIONS))}",
            kind="bad_beat")
    raw_at = raw.get("at", 0.0)
    if isinstance(raw_at, bool) \
            or not isinstance(raw_at, (int, float)) \
            or not math.isfinite(raw_at):
        raise VtuberError(
            f"beat {index} 'at' must be a finite number",
            kind="bad_beat")
    at = float(raw_at)
    if at < 0:
        raise VtuberError(
            f"beat {index} 'at' must be >= 0, got {at}",
            kind="bad_beat")
    duration = DEFAULT_HOLD_S
    if raw.get("duration_s") is not None:
        raw_duration = raw["duration_s"]
        if isinstance(raw_duration, bool) \
                or not isinstance(raw_duration, (int, float)) \
                or not math.isfinite(raw_duration):
            raise VtuberError(
                f"beat {index} 'duration_s' must be a finite "
                f"number",
                kind="bad_beat")
        duration = float(raw_duration)
        if duration <= 0:
            raise VtuberError(
                f"beat {index} 'duration_s' must be positive, "
                f"got {duration}",
                kind="bad_beat")
    # Every beat field is a non-empty string or absent — an
    # empty expression/take is a beat that does nothing, and a
    # number is never laundered into a name through str().
    beat_fields: dict[str, str | None] = {}
    for field_name in ("say", "expression", "gesture", "camera",
                       "take", "face_take"):
        raw_value = raw.get(field_name)
        if raw_value is None:
            beat_fields[field_name] = None
        elif not isinstance(raw_value, str) \
                or not raw_value.strip():
            raise VtuberError(
                f"beat {index} {field_name!r} must be a "
                f"non-empty string",
                kind="bad_beat")
        else:
            beat_fields[field_name] = raw_value.strip()
    return Beat(at=at, duration_s=duration, **beat_fields)
