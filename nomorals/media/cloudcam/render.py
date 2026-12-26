"""Render + export — what a staged point cloud becomes on disk.

Two real deliverables, no GPU needed:

* :func:`write_ply` — the frame as an ASCII PLY file (``x y z``
  plus ``red green blue alpha``), the format every 3D tool
  reads. The absolute path is returned, recorded at write time.
* :func:`render_projection` — the frame as a PNG scatter
  projection (top view by default, front on request), points
  depth-shaded by the dropped axis. Pillow is required and
  refused by name when it is not installed.

Wave 212: writes are atomic (a sibling temp file replaced over
the target, so a failed render never truncates the owner's
previous export), a symlinked output is refused by name rather
than followed out of the folder the caller named, and garbage
types (bool/float/string dimensions, a bare-string frame) are
refused instead of laundered.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

from .errors import CloudCamError
from .protocol import CloudCamPoint

__all__ = ["render_projection", "write_ply"]


def _strict_points(points: Any) -> list[CloudCamPoint]:
    if isinstance(points, (str, bytes)) or not isinstance(
            points, (list, tuple)) or any(
            not isinstance(pt, CloudCamPoint) for pt in points):
        raise CloudCamError(
            "export/render takes a list of CloudCamPoint values",
            kind="bad_frame")
    return list(points)


def _output_target(path: Any) -> Path:
    if not isinstance(path, (str, os.PathLike)) \
            or not str(path).strip() or "\x00" in str(path):
        raise CloudCamError(
            "output must be a path string", kind="bad_output")
    raw = Path(os.path.expanduser(os.fspath(path)))
    if raw.is_symlink():
        raise CloudCamError(
            "output is a symlink — refusing to write through it",
            kind="symlink_output")
    if raw.is_dir():
        raise CloudCamError(
            "output is a directory", kind="bad_output")
    target = raw.absolute()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise CloudCamError(
            f"output folder is unwritable: {exc.strerror or exc}",
            kind="unwritable_output") from exc
    return target


def _atomic_write(target: Path, write) -> None:
    """Write via a sibling temp file + replace: the previous
    export survives any failure mid-write (wave 212)."""
    fd, tmp_name = tempfile.mkstemp(
        dir=str(target.parent), prefix=".cloudcam-", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            write(handle)
        os.replace(tmp, target)
    except CloudCamError:
        tmp.unlink(missing_ok=True)
        raise
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        raise CloudCamError(
            f"output is unwritable: {exc.strerror or exc}",
            kind="unwritable_output") from exc
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def write_ply(points: list[CloudCamPoint], path: str | Path
              ) -> dict[str, Any]:
    """Write points as ASCII PLY 1.0. Returns the absolute path
    and the point count."""
    points = _strict_points(points)
    target = _output_target(path)
    lines = [
        "ply",
        "format ascii 1.0",
        f"element vertex {len(points)}",
        "property float x",
        "property float y",
        "property float z",
        "property uchar red",
        "property uchar green",
        "property uchar blue",
        "property uchar alpha",
        "end_header",
    ]
    for p in points:
        lines.append(f"{p.x} {p.y} {p.z} {p.r} {p.g} {p.b} {p.a}")
    payload = ("\n".join(lines) + "\n").encode("utf-8")
    _atomic_write(target, lambda handle: handle.write(payload))
    return {"path": str(target), "points": len(points)}


def render_projection(points: list[CloudCamPoint], path: str | Path,
                      *, width: int = 640, height: int = 360,
                      view: str = "top") -> dict[str, Any]:
    """Scatter-project the frame to a PNG. ``top`` plots x→right,
    y→down, shading by z; ``front`` plots x→right, z→up, shading
    by y. An empty frame renders the axes and says so — a blank
    image is never passed off as a render."""
    points = _strict_points(points)
    if not isinstance(view, str) or view not in ("top", "front"):
        raise CloudCamError(
            "projection view must be 'top' or 'front'",
            kind="bad_view")
    for value in (width, height):
        if isinstance(value, bool) or not isinstance(value, int) \
                or value < 1:
            raise CloudCamError(
                "render width/height must be integers >= 1",
                kind="bad_grid")
    try:
        from PIL import Image, ImageDraw
    except ImportError as exc:
        raise CloudCamError(
            "point-cloud rendering needs Pillow — it is not "
            "installed on this machine (pip install Pillow)",
            kind="missing_pil") from exc
    target = _output_target(path)
    image = Image.new("RGB", (width, height), (12, 12, 16))
    draw = ImageDraw.Draw(image)
    draw.line([(0, height // 2), (width, height // 2)],
              fill=(48, 48, 64))
    draw.line([(width // 2, 0), (width // 2, height)],
              fill=(48, 48, 64))
    plotted = 0
    if points:
        if view == "top":
            us = [p.x for p in points]
            vs = [p.y for p in points]
            ds = [p.z for p in points]
        else:
            us = [p.x for p in points]
            vs = [-p.z for p in points]
            ds = [p.y for p in points]
        u0, u1 = min(us), max(us)
        v0, v1 = min(vs), max(vs)
        d0, d1 = min(ds), max(ds)
        uspan = (u1 - u0) or 1.0
        vspan = (v1 - v0) or 1.0
        dspan = (d1 - d0) or 1.0
        pad = 16
        for _point, u, v, d in zip(points, us, vs, ds, strict=True):
            px = pad + (u - u0) / uspan * (width - 2 * pad)
            py = pad + (v - v0) / vspan * (height - 2 * pad)
            t = (d - d0) / dspan
            colour = (int(round(t * 255)), 64,
                      int(round((1.0 - t) * 255)))
            r = 2 if len(points) < 20000 else 1
            draw.ellipse([px - r, py - r, px + r, py + r],
                         fill=colour)
            plotted += 1
    _atomic_write(
        target, lambda handle: image.save(handle, format="PNG"))
    return {"path": str(target), "view": view,
            "width": width, "height": height,
            "plotted": plotted, "points": len(points),
            "empty": len(points) == 0}
