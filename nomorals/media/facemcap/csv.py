"""LiveLink CSV facial capture — the parse side.

The bevy-facial-mocap pattern (storytold/bevy-mocap, pattern
only): Unreal's LiveLink Face app writes one CSV row per frame
— a SMPTE timecode, a blendshape count, then one float column
per ARKit morph, in header order. This module parses that
shape, in Python, with the same semantics the Rust crate has:

* Header: ``timecode, blendshapecount, <morph>...`` — the
  second column is skipped, the rest are morph names, trimmed.
* Rows: ``HH:MM:SS:FF[.frac], <count>, <f32>...`` — a row
  whose column count differs from the header is refused by
  name (the Rust csv crate refuses ragged rows; so do we).
* FPS is deduced: the largest frame number seen + 1, since
  frame numbers reset every second.
* Timestamps are SMPTE ``HH:MM:SS:FF`` — segments reversed,
  missing segments default to 0, each segment parsed as a
  float and floored. One difference, named: a segment above
  255 is refused (the clone wraps silently on its u8 cast;
  Devon names it).

Nothing here knows about Bevy or the rig — it is the parse
half. :mod:`mapping` turns a parsed animation into rig
frames; :mod:`loader` ties a manifest to both.
"""

from __future__ import annotations

import csv
import io
import math
from dataclasses import dataclass

from .errors import FaceMocapError

__all__ = [
    "CSVAnimation",
    "CSVFrame",
    "Timestamp",
]

#: Columns skipped after the timecode before the morphs begin
#: (the blendshape-count column).
_SKIP_COLUMNS_BEFORE_MORPH = 1


@dataclass(frozen=True)
class Timestamp:
    """A SMPTE timecode: hour, minute, second, frame."""

    hour: int
    minute: int
    second: int
    frame: int

    def __post_init__(self) -> None:
        for value in (self.hour, self.minute, self.second,
                      self.frame):
            if isinstance(value, bool) \
                    or not isinstance(value, int) \
                    or not 0 <= value <= 255:
                raise FaceMocapError(
                    "timestamp segments must be integers "
                    "in 0..255", kind="bad_timecode")

    @classmethod
    def parse(cls, text: str) -> Timestamp:
        """Parse ``HH:MM:SS:FF`` — segments may be missing from
        the left (``SS:FF`` is a valid timecode) and a frame may
        carry a fraction (``04.123`` floors to 4). An empty
        string, more than four segments, a non-number, or a
        segment above 255 is refused by name."""
        if not isinstance(text, str):
            raise FaceMocapError(
                "the timestamp must be text", kind="bad_timecode")
        raw = text.strip()
        if not raw:
            raise FaceMocapError(
                "the timestamp is an empty string",
                kind="bad_timecode")
        segments = raw.split(":")
        if len(segments) > 4:
            raise FaceMocapError(
                f"timestamp {raw!r} has more than 4 segments",
                kind="bad_timecode")
        # Segments start with hours; parse from the frame end so
        # a short timecode still lands in the right slots.
        segments.reverse()

        def _segment(index: int, name: str) -> int:
            if index >= len(segments):
                return 0
            try:
                value = float(segments[index])
            except ValueError as exc:
                raise FaceMocapError(
                    f"timestamp {raw!r}: {name} "
                    f"{segments[index]!r} is not a number",
                    kind="bad_timecode") from exc
            if not math.isfinite(value):
                raise FaceMocapError(
                    f"timestamp {raw!r}: {name} "
                    f"{segments[index]!r} is not a finite number",
                    kind="bad_timecode")
            number = int(value // 1)
            if number < 0 or number > 255:
                raise FaceMocapError(
                    f"timestamp {raw!r}: {name} {number} is "
                    f"outside 0..255",
                    kind="bad_timecode")
            return number

        return cls(hour=_segment(3, "hour"),
                   minute=_segment(2, "minute"),
                   second=_segment(1, "second"),
                   frame=_segment(0, "frame"))

    def to_seconds(self, fps: float) -> float:
        """The timecode as seconds from 00:00:00:00, at ``fps``
        frames per second."""
        if isinstance(fps, bool) \
                or not isinstance(fps, (int, float)) \
                or not math.isfinite(fps) or fps <= 0:
            raise FaceMocapError(
                "fps must be a positive finite number",
                kind="bad_timecode")
        return (self.hour * 3600 + self.minute * 60
                + self.second + self.frame / fps)


@dataclass(frozen=True)
class CSVFrame:
    """One CSV row: its timestamp and its morph weights, in
    header order."""

    timestamp: Timestamp
    morphs: tuple[float, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.timestamp, Timestamp):
            raise FaceMocapError(
                "a CSV frame needs a Timestamp",
                kind="bad_timecode")
        if isinstance(self.morphs, (str, bytes)) \
                or not isinstance(self.morphs, (list, tuple)) \
                or any(isinstance(v, bool)
                       or not isinstance(v, (int, float))
                       or not math.isfinite(v)
                       for v in self.morphs):
            raise FaceMocapError(
                "CSV frame morphs must be finite numbers "
                "(a bare string is never char-split)",
                kind="bad_morph")
        object.__setattr__(
            self, "morphs",
            tuple(float(v) for v in self.morphs))


@dataclass
class CSVAnimation:
    """A parsed LiveLink CSV: frames, morph names in header
    order, and the deduced fps."""

    frames: list[CSVFrame]
    morph_names: list[str]
    fps: float

    def __post_init__(self) -> None:
        if isinstance(self.morph_names, (str, bytes)) \
                or not isinstance(self.morph_names,
                                  (list, tuple)) \
                or not self.morph_names \
                or any(not isinstance(m, str) or not m.strip()
                       for m in self.morph_names):
            raise FaceMocapError(
                "a CSV animation needs morph names",
                kind="no_morphs")
        names = [m.strip() for m in self.morph_names]
        if len(set(names)) != len(names):
            raise FaceMocapError(
                "the CSV header names a morph twice — "
                "columns would silently collapse",
                kind="invalid_csv")
        self.morph_names = names
        if isinstance(self.frames, (str, bytes)) \
                or not isinstance(self.frames, (list, tuple)) \
                or not self.frames \
                or not all(isinstance(f, CSVFrame)
                           for f in self.frames) \
                or any(len(f.morphs) != len(names)
                       for f in self.frames):
            raise FaceMocapError(
                "a CSV animation needs frames matching its "
                "morph columns", kind="no_frames")
        self.frames = list(self.frames)
        if isinstance(self.fps, bool) \
                or not isinstance(self.fps, (int, float)) \
                or not math.isfinite(self.fps) or self.fps <= 0:
            raise FaceMocapError(
                "fps must be a positive finite number",
                kind="bad_timecode")
        self.fps = float(self.fps)

    @classmethod
    def parse(cls, text: str) -> CSVAnimation:
        """Parse LiveLink CSV text. An empty file, a header with
        no morphs, a file with no frames, a bad timecode, a bad
        morph value, or a ragged row is refused by name."""
        if not isinstance(text, str):
            raise FaceMocapError(
                "CSV input must be text", kind="invalid_csv")
        if not text.strip():
            raise FaceMocapError("empty CSV file",
                                 kind="empty_csv")
        try:
            rows = list(csv.reader(io.StringIO(text),
                                   strict=True))
        except csv.Error as exc:
            raise FaceMocapError(
                f"invalid CSV: {exc}", kind="invalid_csv") from exc
        rows = [row for row in rows if row]
        if not rows:
            raise FaceMocapError("empty CSV file",
                                 kind="empty_csv")
        header = [cell.strip() for cell in rows[0]]
        morph_names = header[_SKIP_COLUMNS_BEFORE_MORPH + 1:]
        if not morph_names or any(not m for m in morph_names):
            raise FaceMocapError(
                "no morphs available in the CSV file",
                kind="no_morphs")
        if len(set(morph_names)) != len(morph_names):
            raise FaceMocapError(
                "the CSV header names a morph twice — "
                "columns would silently collapse",
                kind="invalid_csv")
        width = len(header)
        frames: list[CSVFrame] = []
        max_frame = 0
        for line_no, row in enumerate(rows[1:], start=2):
            if len(row) != width:
                raise FaceMocapError(
                    f"CSV row {line_no} has {len(row)} columns, "
                    f"the header has {width}",
                    kind="invalid_csv")
            timestamp = Timestamp.parse(row[0])
            # The blendshape-count column (index 1) is skipped;
            # morphs begin at index 2.
            morphs: list[float] = []
            for index, cell in enumerate(
                    row[_SKIP_COLUMNS_BEFORE_MORPH + 1:]):
                try:
                    value = float(cell.strip())
                except ValueError as exc:
                    raise FaceMocapError(
                        f"CSV row {line_no}: morph "
                        f"{morph_names[index]!r} value "
                        f"{cell!r} is not a number",
                        kind="bad_morph") from exc
                if not math.isfinite(value):
                    raise FaceMocapError(
                        f"CSV row {line_no}: morph "
                        f"{morph_names[index]!r} value "
                        f"{cell!r} is not a finite number",
                        kind="bad_morph")
                morphs.append(value)
            if timestamp.frame > max_frame:
                max_frame = timestamp.frame
            frames.append(CSVFrame(timestamp=timestamp,
                                   morphs=tuple(morphs)))
        if not frames:
            raise FaceMocapError("the CSV has 0 frames",
                                 kind="no_frames")
        # Frame numbers start at 0 and reset every second, so
        # the largest frame number + 1 is the fps.
        return cls(frames=frames, morph_names=morph_names,
                   fps=float(max_frame + 1))

    @property
    def duration_s(self) -> float:
        """Seconds from the first frame to the last, at the
        deduced fps."""
        if not self.frames:
            return 0.0
        return (len(self.frames) - 1) / self.fps if self.fps else 0.0
