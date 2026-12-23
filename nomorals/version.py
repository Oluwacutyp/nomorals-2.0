"""Version metadata — the smallest entry corporation.

Stdlib-only, no I/O, importable in microseconds from any layer
(it sits below L1).  ``parse_version`` is the one parser every
surface shares, so ``0.1.0``, ``1.2``, ``2.0.0-rc.3`` and
``3.1.4+build.9`` all mean the same thing everywhere; malformed
input raises ``ValueError`` naming the bad component instead of
crashing package import with a bare ``int()`` traceback.
"""

from __future__ import annotations

import re
from typing import NamedTuple

__version__ = "0.1.0"

__all__ = ["__version__", "version_info", "version_tuple",
           "parse_version", "VersionInfo"]


class VersionInfo(NamedTuple):
    """sys.version_info-shaped tuple: comparable, sliceable."""

    major: int
    minor: int
    patch: int
    releaselevel: str = "final"
    serial: int = 0

    def __str__(self) -> str:
        base = f"{self.major}.{self.minor}.{self.patch}"
        # Bare alpha (the pre-1.0 label) is not spelled in the
        # canonical string, so str(version_info) == __version__.
        if self.releaselevel not in ("final", "alpha") \
                or self.serial:
            base += f"-{self.releaselevel}"
            if self.serial:
                base += f".{self.serial}"
        return base


# Back-compat private alias (older imports).
_VersionInfo = VersionInfo

_LEVELS = {
    "a": "alpha", "alpha": "alpha",
    "b": "beta", "beta": "beta",
    "rc": "candidate", "candidate": "candidate",
    "dev": "dev", "final": "final", "": "final",
}
_RE = re.compile(
    r"^\s*v?(?P<major>\d+)(?:\.(?P<minor>\d+))?"
    r"(?:\.(?P<patch>\d+))?"
    r"(?:[-.]?(?P<level>alpha|beta|candidate|rc|dev|a|b)"
    r"\.?(?P<serial>\d+)?)?"
    r"(?:\+[0-9A-Za-z.-]+)?\s*$")


def parse_version(text: str) -> VersionInfo:
    """Parse a version string; ``ValueError`` on malformed input."""
    match = _RE.match(str(text or ""))
    if match is None:
        raise ValueError(f"unparseable version: {text!r}")
    parts = match.groupdict()
    return VersionInfo(
        major=int(parts["major"]),
        minor=int(parts["minor"] or 0),
        patch=int(parts["patch"] or 0),
        releaselevel=_LEVELS[(parts["level"] or "").lower()],
        serial=int(parts["serial"] or 0),
    )


version_info = parse_version(__version__)
# Pre-1.0 substrate: honest alpha label, as before wave 13.
if version_info.major == 0 and version_info.releaselevel == "final":
    version_info = version_info._replace(releaselevel="alpha")

#: Plain comparable tuple for ``version_tuple >= (0, 1, 0)`` checks.
version_tuple: tuple[int, int, int] = (
    version_info.major, version_info.minor, version_info.patch)
