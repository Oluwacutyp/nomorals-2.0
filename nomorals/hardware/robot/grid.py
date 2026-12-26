"""Occupancy grid — the map a robot builds from its scans.

The echelon/robot TODO wanted "multiple sensors to help
localization"; the clone never built it. Devon builds the map
itself: a log-odds grid, updated from range scans by carving
free space along each beam and marking the hit cell occupied.
Log-odds is the honest representation — a cell that was seen
empty ten times and full once is probably empty, and the grid
says so in numbers instead of flipping a bit.

    p = 1 - 1 / (1 + exp(l))     l = log(p / (1 - p))

Updates: L_OCC = +0.85 per hit, L_FREE = -0.12 per pass, clamped
to ±4.0 (p in 0.018..0.982). Unknown cells sit at l = 0 (p = 0.5).
"""

from __future__ import annotations

import base64
import json
import math
import os
from array import array
from pathlib import Path

from .errors import RobotError
from .sensors import Scan
from .state import Pose

L_OCC = 0.85
L_FREE = -0.12
L_MIN = -4.0
L_MAX = 4.0



def _grid_workers(workers: int | None, items: int) -> int:
    """Grid fan-out width: arg > NM_HARDWARE_GRID_WORKERS > 1.

    Ray-casting/scoring is CPU-bound pure Python: threads do not
    beat the GIL here (measured), so the honest default is serial
    within one grid and parallelism lives one level up — across
    robots/scans/frames on the department lanes. The owner can
    still force any width (unlimited override); results are
    identical at every width.
    """
    if workers is not None and (isinstance(workers, bool)
                                 or not isinstance(workers, int)
                                 or workers < 1):
        raise RobotError(
            "bad_scan", "workers must be a positive integer")
    width = workers
    if width is None:
        raw = (os.environ.get("NM_HARDWARE_GRID_WORKERS") or "").strip()
        try:
            width = int(raw) if raw else 1
        except ValueError:
            width = 1
    return max(1, min(int(width), max(1, items)))


class OccupancyGrid:
    """A 2D log-odds occupancy grid over a fixed world rectangle."""

    def __init__(self, width_m: float = 20.0, height_m: float = 20.0,
                 cell_m: float = 0.05,
                 origin_x: float = -10.0, origin_y: float = -10.0) -> None:
        for value in (width_m, height_m, cell_m, origin_x, origin_y):
            if isinstance(value, bool) or not isinstance(
                    value, (int, float)) or not math.isfinite(value):
                raise RobotError(
                    "bad_scan", "grid dims must be finite numbers")
        if width_m <= 0 or height_m <= 0 or cell_m <= 0:
            raise RobotError(
                "bad_scan", "grid dims must be positive")
        if (width_m / cell_m) * (height_m / cell_m) > 64_000_000:
            raise RobotError(
                "bad_scan", "grid would exceed 64M cells")
        self.width_m = float(width_m)
        self.height_m = float(height_m)
        self.cell_m = float(cell_m)
        self.origin_x = float(origin_x)
        self.origin_y = float(origin_y)
        self.width = max(1, int(self.width_m / self.cell_m))
        self.height = max(1, int(self.height_m / self.cell_m))
        # Log-odds per cell, row-major (iy * width + ix), 0 = unknown.
        self._cells = array("f", bytes(4 * self.width * self.height))
        self.observations = 0
        # Incremental tallies for counts(): status() is called on
        # every daemon tick, and rescanning 160k cells per tick
        # was the fleet's real CPU bottleneck (GIL-bound, so lane
        # parallelism could not hide it). _add maintains these on
        # every cell transition; counts() is O(1).
        self._tally = [0, 0, 0]  # observed, occupied, free

    # ── coordinates ────────────────────────────────────────────────
    def to_cell(self, x: float, y: float) -> tuple[int, int]:
        """World (x, y) -> cell (ix, iy)."""
        return (int(math.floor((x - self.origin_x) / self.cell_m)),
                int(math.floor((y - self.origin_y) / self.cell_m)))

    def to_world(self, ix: int, iy: int) -> tuple[float, float]:
        """Cell (ix, iy) -> world coords of the cell centre."""
        return (self.origin_x + (ix + 0.5) * self.cell_m,
                self.origin_y + (iy + 0.5) * self.cell_m)

    def in_bounds(self, ix: int, iy: int) -> bool:
        return 0 <= ix < self.width and 0 <= iy < self.height

    def _index(self, ix: int, iy: int) -> int:
        return iy * self.width + ix

    def log_odds(self, ix: int, iy: int) -> float:
        """Log-odds at a cell; out of bounds reads as unknown (0)."""
        if not self.in_bounds(ix, iy):
            return 0.0
        return float(self._cells[self._index(ix, iy)])

    def probability(self, ix: int, iy: int) -> float:
        """Occupancy probability at a cell (0.5 = unknown)."""
        log_odds = self.log_odds(ix, iy)
        return 1.0 - 1.0 / (1.0 + math.exp(log_odds))

    def probability_at(self, x: float, y: float) -> float:
        """Occupancy probability at world coords."""
        ix, iy = self.to_cell(x, y)
        return self.probability(ix, iy)

    # ── updates ────────────────────────────────────────────────────
    # Probability thresholds in log-odds space (see counts()).
    _OCC_L = math.log(0.65 / 0.35)
    _FREE_L = math.log(0.35 / 0.65)

    @classmethod
    def _classify(cls, value: float) -> tuple[int, int, int]:
        """(observed, occupied, free) flags for one cell value."""
        if abs(value) <= 0.05:
            return (0, 0, 0)
        if value > cls._OCC_L:
            return (1, 1, 0)
        if value < cls._FREE_L:
            return (1, 0, 1)
        return (1, 0, 0)

    def _add(self, ix: int, iy: int, delta: float) -> None:
        if not self.in_bounds(ix, iy):
            return
        index = self._index(ix, iy)
        old = self._cells[index]
        new = max(L_MIN, min(L_MAX, old + delta))
        if new == old:
            return
        self._cells[index] = new
        before = self._classify(old)
        after = self._classify(new)
        for i in range(3):
            self._tally[i] += after[i] - before[i]

    @staticmethod
    def _ray_cells(x0: int, y0: int, x1: int, y1: int) -> list[tuple[int, int]]:
        """Bresenham cells from (x0, y0) to (x1, y1), inclusive of
        both ends, in order."""
        cells = []
        dx = abs(x1 - x0)
        dy = -abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx + dy
        x, y = x0, y0
        while True:
            cells.append((x, y))
            if x == x1 and y == y1:
                return cells
            err2 = 2 * err
            if err2 >= dy:
                err += dy
                x += sx
            if err2 <= dx:
                err += dx
                y += sy

    def _beam_deltas(self, pose: Pose, scan: Scan,
                     origin: tuple[int, int],
                     beam: tuple[float, float | None]
                     ) -> tuple[dict[tuple[int, int], float], int, int]:
        """One beam's cell deltas (pure; safe to run in parallel)."""
        angle, value = beam
        world = pose.theta + angle
        dist = scan.max_range if value is None else float(value)
        end_ix, end_iy = self.to_cell(pose.x + dist * math.cos(world),
                                      pose.y + dist * math.sin(world))
        ray = self._ray_cells(origin[0], origin[1], end_ix, end_iy)
        deltas: dict[tuple[int, int], float] = {}
        free = 0
        for cell in ray[:-1]:
            deltas[cell] = deltas.get(cell, 0.0) + L_FREE
            free += 1
        hit = 0
        if value is not None and self.in_bounds(end_ix, end_iy):
            deltas[(end_ix, end_iy)] = (
                deltas.get((end_ix, end_iy), 0.0) + L_OCC)
            hit = 1
        return deltas, free, hit

    def update(self, pose: Pose, scan: Scan, *,
               workers: int | None = None) -> dict[str, int]:
        """Fold one scan into the grid from the given pose. Beams
        with a return carve free space to the hit and mark the hit
        occupied; no-return beams carve free to max range. Returns
        counts of cells touched.

        Wave 7: beam ray-casting is independent per beam, so wide
        scans fan out (``workers`` / ``NM_HARDWARE_GRID_WORKERS``,
        owner override unlimited, 1 = serial); deltas merge in beam
        order, so the resulting grid is identical to the serial
        fold (clamping applied once per cell on the merged delta —
        note this differs from per-beam clamping only when a cell
        would saturate mid-scan, where merged-then-clamped is the
        more honest evidence sum)."""
        if not isinstance(pose, Pose) or not isinstance(scan, Scan):
            raise RobotError(
                "bad_scan", "update needs a Pose and a Scan")
        origin = self.to_cell(pose.x, pose.y)
        beams = list(zip(scan.angles, scan.ranges, strict=True))
        width = _grid_workers(workers, len(beams))
        if width > 1 and len(beams) > 8:
            from ...core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

            with ThreadPoolExecutor(
                    max_workers=width,
                    thread_name_prefix="nm-grid", work_kind="unknown") as pool:
                parts = list(pool.map(
                    lambda b: self._beam_deltas(pose, scan, origin, b),
                    beams))
        else:
            parts = [self._beam_deltas(pose, scan, origin, b)
                     for b in beams]
        free = hit = 0
        merged: dict[tuple[int, int], float] = {}
        for deltas, beam_free, beam_hit in parts:
            free += beam_free
            hit += beam_hit
            for cell, delta in deltas.items():
                merged[cell] = merged.get(cell, 0.0) + delta
        for (ix, iy), delta in merged.items():
            self._add(ix, iy, delta)
        self.observations += 1
        return {"free": free, "hit": hit, "scans": self.observations}

    # ── localization ───────────────────────────────────────────────
    def _score(self, pose: Pose, scan: Scan) -> float:
        """How well a scan fits the grid from a pose: the sum of
        log-odds at the hit endpoints. A pose whose hits land on
        occupied cells scores high; one whose hits land in known
        free space scores low."""
        total = 0.0
        for angle, value in zip(scan.angles, scan.ranges, strict=True):
            if value is None:
                continue
            world = pose.theta + angle
            x = pose.x + float(value) * math.cos(world)
            y = pose.y + float(value) * math.sin(world)
            ix, iy = self.to_cell(x, y)
            total += self.log_odds(ix, iy)
        return total

    def localize(self, pose: Pose, scan: Scan, *,
                 workers: int | None = None) -> dict:
        """Re-find the robot in its own map: a coarse-to-fine search
        over (dx, dy, dθ) around the given pose, maximizing the
        scan's log-odds score. Refuses when the grid has too little
        in it to match against (a match on an empty map is a fake)."""
        if not isinstance(pose, Pose) or not isinstance(scan, Scan):
            raise RobotError(
                "bad_scan", "localize needs a Pose and a Scan")
        known = self._tally[0]
        if known < 20:
            raise RobotError(
                "pose_unknown",
                f"only {known} observed cells in the map — drive and "
                "scan first so there is something to match against")
        if scan.hits < 3:
            raise RobotError(
                "pose_unknown",
                f"only {scan.hits} scan hits — need at least 3 to localize")
        best = (self._score(pose, scan), pose.x, pose.y, pose.theta)
        # Coarse pass, then a fine pass around the coarse winner.
        # Wave 7: candidate scoring is independent per trial pose,
        # so each pass fans out; the winner selection stays in
        # candidate order (first strict maximum wins), identical
        # to the serial search.
        width = _grid_workers(workers, 27)
        for step_m, step_deg in ((0.10, 5.0), (0.02, 1.0)):
            _, bx, by, bt = best
            trials = [Pose(bx + dx, by + dy, bt + dt)
                      for dx in (-step_m, 0.0, step_m)
                      for dy in (-step_m, 0.0, step_m)
                      for dt in (-math.radians(step_deg), 0.0,
                                 math.radians(step_deg))]
            if width > 1:
                from ...core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

                with ThreadPoolExecutor(
                        max_workers=width,
                        thread_name_prefix="nm-localize", work_kind="unknown") as pool:
                    scores = list(pool.map(
                        lambda t: self._score(t, scan), trials))
            else:
                scores = [self._score(t, scan) for t in trials]
            for trial, score in zip(trials, scores, strict=True):
                if score > best[0]:
                    best = (score, trial.x, trial.y, trial.theta)
        _, x, y, theta = best
        return {"pose": Pose(x, y, theta).as_dict(),
                "score": best[0], "hits": scan.hits}

    # ── views ──────────────────────────────────────────────────────
    def counts(self) -> dict[str, int]:
        """Cell tallies: observed, occupied (p > 0.65), free (p < 0.35).

        O(1): tallies are maintained incrementally by _add (and
        rebuilt once by load()). Thresholds are probabilities,
        compared in log-odds space so counts() agrees with
        occupied_cells()/to_pgm() — before wave 7 raw log-odds
        were compared against 0.65/-0.35, quietly using
        p>0.657/p<0.413, and every call rescanned the whole grid.
        """
        return {"cells": self.width * self.height,
                "observed": self._tally[0],
                "occupied": self._tally[1], "free": self._tally[2],
                "scans": self.observations}

    def occupied_cells(self, threshold: float = 0.65) -> list[tuple[float, float]]:
        """World coords of cells with p >= threshold.

        Compares in log-odds space: no exp() per cell over a
        160k-cell grid."""
        if isinstance(threshold, bool) or not isinstance(
                threshold, (int, float)) \
                or not math.isfinite(threshold) \
                or not 0.0 < threshold < 1.0:
            raise RobotError(
                "bad_scan", "occupancy threshold must be in (0, 1)")
        limit = math.log(threshold / (1.0 - threshold))
        out = []
        cells = self._cells
        width = self.width
        for iy in range(self.height):
            base = iy * width
            for ix in range(width):
                if cells[base + ix] >= limit:
                    out.append(self.to_world(ix, iy))
        return out

    def render_ascii(self, width: int = 80) -> str:
        """The map as text: '#' occupied, '.' free, ' ' unknown.
        Downsampled to ``width`` columns; the robot's pose is not
        drawn here (the caller knows it)."""
        if isinstance(width, bool) or not isinstance(width, int) \
                or not 1 <= width <= 10000:
            raise RobotError(
                "bad_scan", "ascii width must be an integer 1..10000")
        step_x = max(1, self.width // width)
        # Text cells are ~twice as tall as wide, so step twice as
        # far vertically to keep the map's aspect honest.
        step_y = max(1, step_x * 2)
        lines = []
        for iy in range(self.height - 1, -1, -step_y):
            row = []
            for ix in range(0, self.width, step_x):
                # Aggregate the whole sampled block: a one-cell-wide
                # ray would vanish under point sampling, so the block
                # shows occupied if ANY cell in it is occupied, else
                # free if ANY cell in it has free evidence.
                block_max = -99.0
                block_min = 99.0
                for by in range(iy - step_y + 1, iy + 1):
                    for bx in range(ix, min(ix + step_x, self.width)):
                        value = self.log_odds(bx, by)
                        block_max = max(block_max, value)
                        block_min = min(block_min, value)
                if block_max >= 0.65:
                    row.append("#")
                elif block_min <= -0.05:
                    row.append(".")
                else:
                    row.append(" ")
            lines.append("".join(row))
        return "\n".join(lines)

    def to_pgm(self) -> bytes:
        """The map as a P5 PGM image (stdlib only, no PIL): 0 =
        occupied, 127 = unknown, 255 = free. Top row is +y."""
        header = f"P5\n{self.width} {self.height}\n255\n".encode("ascii")
        body = bytearray()
        for iy in range(self.height - 1, -1, -1):
            for ix in range(self.width):
                p = self.probability(ix, iy)
                if p >= 0.65:
                    body.append(0)
                elif p <= 0.35:
                    body.append(255)
                else:
                    body.append(127)
        return header + bytes(body)

    # ── persistence ────────────────────────────────────────────────
    def save(self, path: str | Path) -> dict:
        """Save the grid as JSON (log-odds packed as base64 floats)."""
        if not isinstance(path, (str, os.PathLike)) \
                or not str(path).strip():
            raise RobotError("bad_scan", "grid path must be non-blank")
        path = Path(path)
        if path.is_symlink() or path.parent.is_symlink():
            raise RobotError(
                "bad_scan", "refusing to write through a symlink")
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "width_m": self.width_m, "height_m": self.height_m,
            "cell_m": self.cell_m,
            "origin_x": self.origin_x, "origin_y": self.origin_y,
            "observations": self.observations,
            "cells_b64": base64.b64encode(self._cells.tobytes()).decode("ascii"),
        }
        tmp = path.with_name(path.name + ".tmp")
        if tmp.is_symlink():
            raise RobotError(
                "bad_scan", "refusing to write through a symlink")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(tmp, path)
        return {"path": str(path), "cells": self.width * self.height,
                "observations": self.observations}

    @classmethod
    def load(cls, path: str | Path) -> OccupancyGrid:
        """Load a grid saved by :meth:`save`.

        A damaged record refuses by name (``bad_scan``) with its
        bytes preserved — never silently emptied, never echoed."""
        if not isinstance(path, (str, os.PathLike)) \
                or not str(path).strip():
            raise RobotError("bad_scan", "grid path must be non-blank")
        path = Path(path)
        if path.is_symlink():
            raise RobotError(
                "bad_scan", "refusing to read through a symlink")
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise
        except (OSError, ValueError) as exc:
            raise RobotError(
                "bad_scan", "saved grid is damaged") from exc
        if not isinstance(raw, dict):
            raise RobotError("bad_scan", "saved grid is damaged")
        try:
            grid = cls(width_m=raw["width_m"],
                       height_m=raw["height_m"],
                       cell_m=raw["cell_m"],
                       origin_x=raw["origin_x"],
                       origin_y=raw["origin_y"])
            blob = base64.b64decode(raw["cells_b64"], validate=True)
        except (KeyError, TypeError, ValueError) as exc:
            raise RobotError(
                "bad_scan", "saved grid is damaged") from exc
        cells = array("f")
        try:
            cells.frombytes(blob)
        except ValueError as exc:
            raise RobotError(
                "bad_scan", "saved grid is damaged") from exc
        if len(cells) != grid.width * grid.height:
            raise RobotError(
                "bad_scan",
                "saved grid cell count does not match its dims")
        if any(not math.isfinite(v) or v < L_MIN or v > L_MAX
               for v in cells):
            raise RobotError(
                "bad_scan", "saved grid cells are damaged")
        observations = raw.get("observations", 0)
        if isinstance(observations, bool) or not isinstance(
                observations, int) or observations < 0:
            raise RobotError(
                "bad_scan", "saved grid observations are damaged")
        grid._cells = cells
        grid.observations = observations
        tally = [0, 0, 0]
        for value in cells:
            flags = cls._classify(value)
            for i in range(3):
                tally[i] += flags[i]
        grid._tally = tally
        return grid
