"""Range scans — what a robot's distance sensors report.

A scan is the one shape every depth source reduces to: a list of
beam angles (radians, 0 = straight ahead, counter-clockwise
positive) with a range per beam (metres), plus the sensor's max
range. A range of None means "no return" on that beam — open
space, not zero distance.

Sources, all plain numbers by the time they arrive here:
* explicit JSON ranges from the caller;
* cloudcam point clouds (x/y/z in mm, camera space) projected
  onto the ground plane — see :func:`Scan.from_points`;
* depth rows (one row of a depth frame) — see
  :func:`Scan.from_depth_row`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .errors import RobotError
from .state import Pose


@dataclass
class Scan:
    """One sweep of range readings."""

    angles: list[float]
    ranges: list[float | None]
    max_range: float = 5.0
    # Where the sensor sat when the scan was taken (map frame).
    origin: Pose = field(default_factory=Pose)

    def __post_init__(self) -> None:
        # A bare string is not a beam list: "12" must never
        # char-split into two beams.
        if not isinstance(self.angles, (list, tuple)) or not isinstance(
                self.ranges, (list, tuple)):
            raise RobotError(
                "bad_scan", "angles and ranges must be lists")
        self.angles = list(self.angles)
        self.ranges = list(self.ranges)
        if isinstance(self.max_range, bool) or not isinstance(
                self.max_range, (int, float)) or not math.isfinite(
                self.max_range):
            raise RobotError(
                "bad_scan", "max_range must be a finite number")
        self.max_range = float(self.max_range)
        if not isinstance(self.origin, Pose):
            raise RobotError("bad_scan", "origin must be a Pose")
        if len(self.angles) != len(self.ranges):
            raise RobotError(
                "bad_scan",
                f"{len(self.angles)} angles but {len(self.ranges)} ranges")
        if not self.angles:
            raise RobotError("bad_scan", "a scan needs at least one beam")
        if self.max_range <= 0:
            raise RobotError("bad_scan",
                             "max_range must be positive")
        for angle in self.angles:
            if not isinstance(angle, (int, float)) or isinstance(
                    angle, bool) or not math.isfinite(angle):
                raise RobotError("bad_scan", "angle not a finite number")
        for index, angle in enumerate(self.angles[1:], start=1):
            if angle <= self.angles[index - 1]:
                raise RobotError(
                    "bad_scan",
                    "scan angles must be strictly increasing")
        for value in self.ranges:
            if value is None:
                continue
            if not isinstance(value, (int, float)) or isinstance(
                    value, bool) or not math.isfinite(value):
                raise RobotError("bad_scan", "range not a finite number")
            if value < 0 or value > self.max_range:
                raise RobotError(
                    "bad_scan",
                    "range outside 0..max_range")

    @property
    def beams(self) -> int:
        """Number of beams in the scan."""
        return len(self.angles)

    @property
    def hits(self) -> int:
        """Beams that returned a range (vs open space)."""
        return sum(1 for value in self.ranges if value is not None)

    def to_points(self) -> list[tuple[float, float]]:
        """Hit endpoints as (x, y) points in the map frame."""
        points = []
        for angle, value in zip(self.angles, self.ranges, strict=True):
            if value is None:
                continue
            world = self.origin.theta + angle
            points.append((self.origin.x + value * math.cos(world),
                           self.origin.y + value * math.sin(world)))
        return points

    @classmethod
    def from_points(cls, points: list[tuple[float, float, float]],
                    *, origin: Pose | None = None,
                    max_range: float = 5.0,
                    beams: int = 72,
                    min_height: float = -0.5,
                    max_height: float = 1.5) -> Scan:
        """Build a scan from 3D points (x, y, z in metres, robot
        frame: +x ahead, +y left, z up). Points outside the height
        band are ignored (floor and ceiling are not obstacles); each
        beam keeps the NEAREST point, because the nearest surface is
        what the sensor sees. No point on a beam = no return."""
        if isinstance(beams, bool) or not isinstance(beams, int) \
                or beams < 1:
            raise RobotError("bad_scan", "beams must be an integer >= 1")
        for bound in (min_height, max_height, max_range):
            if isinstance(bound, bool) or not isinstance(
                    bound, (int, float)) or not math.isfinite(bound):
                raise RobotError(
                    "bad_scan", "height band and max_range must be "
                    "finite numbers")
        if min_height > max_height:
            raise RobotError(
                "bad_scan", "min_height must not exceed max_height")
        if not isinstance(points, (list, tuple)):
            raise RobotError("bad_scan", "points must be a list")
        nearest: dict[int, float] = {}
        for point in points:
            if not isinstance(point, (list, tuple)) or len(point) != 3:
                raise RobotError(
                    "bad_scan", "point must be an (x, y, z) list")
            if any(isinstance(v, bool) or not isinstance(
                    v, (int, float)) or not math.isfinite(v)
                    for v in point):
                raise RobotError(
                    "bad_scan", "point values must be finite numbers")
            x, y, z = (float(v) for v in point)
            if z < min_height or z > max_height:
                continue
            dist = math.hypot(x, y)
            if dist <= 0 or dist > max_range:
                continue
            angle = math.atan2(y, x)
            beam = int((angle + math.pi) / (2.0 * math.pi) * beams)
            beam = max(0, min(beams - 1, beam))
            if beam not in nearest or dist < nearest[beam]:
                nearest[beam] = dist
        angles = [-math.pi + (i + 0.5) * 2.0 * math.pi / beams
                  for i in range(beams)]
        ranges: list[float | None] = [nearest.get(i) for i in range(beams)]
        return cls(angles=angles, ranges=ranges, max_range=max_range,
                   origin=origin or Pose())

    @classmethod
    def from_depth_row(cls, depths: list[float | None], *,
                       fov_deg: float = 60.0,
                       max_range: float = 5.0,
                       origin: Pose | None = None) -> Scan:
        """Build a scan from one row of a depth frame: ``depths`` is
        one distance per column, left to right, in metres; the row
        spans ``fov_deg`` centred on straight ahead."""
        if not isinstance(depths, (list, tuple)) or not depths:
            raise RobotError(
                "bad_scan",
                "a depth row is a non-empty list of values "
                "(a bare string never char-splits into depths)")
        if isinstance(fov_deg, bool) or not isinstance(
                fov_deg, (int, float)) or not math.isfinite(fov_deg) \
                or fov_deg <= 0 or fov_deg > 360:
            raise RobotError(
                "bad_scan", "fov must be a finite 0..360 degrees")
        n = len(depths)
        fov = math.radians(fov_deg)
        angles = [-fov / 2.0 + (i + 0.5) * fov / n for i in range(n)]
        ranges: list[float | None] = []
        for value in depths:
            if value is None:
                ranges.append(None)
                continue
            if isinstance(value, bool) or not isinstance(
                    value, (int, float)) or not math.isfinite(value):
                raise RobotError(
                    "bad_scan", "depth not a finite number")
            value = float(value)
            if value < 0 or value > max_range:
                raise RobotError(
                    "bad_scan", "depth outside 0..max_range")
            ranges.append(value)
        return cls(angles=angles, ranges=ranges, max_range=max_range,
                   origin=origin or Pose())
