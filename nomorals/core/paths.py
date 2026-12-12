"""One home for NM_HOME resolution.

Every subsystem that stores models/weights/state under the data home
resolves it here instead of hardcoding ``Path.home() / ".nomorals"``
(which ignores ``NM_HOME`` and strands files where detectors never
look). ``NM_HOME`` wins; the default is ``~/.nomorals`` — the same
default ``core.config.Settings.home`` carries.
"""

from __future__ import annotations

import os
from pathlib import Path

__all__ = ["nm_home", "nm_path", "disk_free_gb"]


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
