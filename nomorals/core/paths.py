"""One home for NM_HOME resolution.

Every subsystem that stores models/weights/state under the data home
resolves it here instead of hardcoding ``Path.home() / ".nomorals"``
(which ignores ``NM_HOME`` and strands files where detectors never
look). ``NM_HOME`` wins; the default is ``~/.nomorals`` — the same
default ``core.config.Settings.home`` carries.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

__all__ = ["nm_home", "nm_path", "disk_free_gb", "real_path"]

#: The shape ``unittest.mock.MagicMock.__fspath__`` mints for an
#: auto-vivified attribute: ``MagicMock/mock.db.path/<id>`` (and the
#: repr form ``<MagicMock name='mock.db.path' id='…'>`` when a mock
#: is stringified into a filename).  A ``MagicMock`` passes
#: ``isinstance(x, os.PathLike)`` — ``PathLike.__subclasshook__``
#: only checks for ``__fspath__``, which MagicMock configures — so
#: ``Path(ctx.db.path)`` happily succeeds on a mock context and the
#: first ``mkdir`` creates that tree in the cwd (wave 71: the
#: ``MagicMock/mock.db.path/…/<MagicMock …>.gz`` litter that the
#: Windows-filename scan then flagged in snapshot trees).  A real
#: path is a ``str`` or a ``pathlib.Path``; anything else that merely
#: *answers* ``__fspath__`` by auto-vivification is not a path the
#: owner ever named, and no store may be rooted in it.
_MOCK_ATTR_RE = re.compile(r"^mock(?:\.[\w]+)+(?:\(\))*(?:\.__getitem__\(\))?$")


def _looks_like_mock_path(path: Path) -> bool:
    parts = path.parts
    for idx, part in enumerate(parts):
        if part.startswith("<MagicMock"):
            return True
        if part == "MagicMock" and idx + 1 < len(parts) \
                and _MOCK_ATTR_RE.match(parts[idx + 1]):
            return True
    return False


def real_path(value: Any) -> Path | None:
    """``value`` as a Path when it is a real path, else None.

    Accepts a non-empty ``str`` or a ``pathlib.Path`` (subclasses
    included).  Rejects None/empty, NUL-bearing strings, and —
    crucially — auto-vivifying stand-ins (a MagicMock ``db.path`` /
    ``workspace`` attribute, or a Path already minted from one):
    those are not locations anyone chose, and rooting a store in
    them creates ``MagicMock/mock.…/<id>/`` litter in the cwd.
    Callers that fall back (report-only, skip wiring, honest
    refusal) do so on None instead of inventing a directory.
    """
    if isinstance(value, Path):
        path = value
    elif isinstance(value, str) and value.strip() and "\x00" not in value:
        path = Path(value)
    else:
        return None
    if _looks_like_mock_path(path):
        return None
    return path


def nm_home(env: dict[str, str] | None = None) -> Path:
    """The data home: ``$NM_HOME`` or ``~/.nomorals`` (expanded)."""
    environ = os.environ if env is None else env
    raw = (environ.get("NM_HOME") or "").strip() or "~/.nomorals"
    return Path(os.path.expanduser(raw))


def nm_path(*parts: str, env: dict[str, str] | None = None) -> Path:
    """``nm_home() / parts…`` — a path under the data home."""
    return nm_home(env).joinpath(*parts)


def disk_free_gb(path: str | Path | None = None) -> float:
    """Free GB on the volume that will actually hold the bytes.

    Measured at ``path`` (default: NM_HOME), walking up to the first
    existing ancestor — a not-yet-created NM_HOME still reports its
    volume. 0.0 when unmeasurable.
    """
    import shutil

    target = Path(path) if path is not None else nm_home()
    probe = target
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    try:
        return shutil.disk_usage(probe).free / 1e9
    except OSError:
        return 0.0
