"""Durable soundscape state — named mixes, hearing, last render.

One atomic JSON file, ``<home>/data/soundscapes.json``. Mix names
are case-insensitive ("Rainy Night" loads as "rainy night"); the
hearing profile is keyed by band centre in Hz as floats.

Wave 205 root-fixes: a corrupt or wrong-typed store file is
*refused* (:class:`SoundscapeStoreError`) and left byte-for-byte
alone — it is never silently read as empty and then overwritten,
which used to destroy the owner's mixes on the next save. A
symlinked store file is refused rather than written through, a
failed save raises instead of returning a ``False`` every caller
ignored, ``~`` in the home is expanded, and garbage-typed values
(bare-string sliders char-split into floats, ``animate="false"``
truthiness, NaN/inf, a falsy-zero duration silently becoming 60s)
refuse by name instead of coercing.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import tempfile
from pathlib import Path
from typing import Any

__all__ = ["SoundscapeStore", "SoundscapeStoreError", "default_home",
           "open_store"]

_FILE_NAME = "soundscapes.json"
_DEFAULT_DURATION_S = 60.0


class SoundscapeStoreError(RuntimeError):
    """The soundscape store is corrupt, refused or unwritable.

    Raised instead of silently emptying/overwriting the file, so
    the owner's mixes survive for repair and every surface can
    report the failure honestly.
    """


def default_home() -> str:
    """The soundscape home when no context names one: ``NM_HOME``
    when set, else ``~/.nomorals`` — always expanded, never a
    literal ``~`` directory under the working directory."""
    return os.path.expanduser(
        os.environ.get("NM_HOME") or "~/.nomorals")


def _finite(value: Any) -> bool:
    return (isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(float(value)))


def _check_number(value: Any, field: str) -> float:
    if not _finite(value):
        raise ValueError(f"{field} must be a finite number")
    return float(value)


def _check_sliders(sliders: Any) -> list[float]:
    # A bare string used to char-split ("123" -> [1.0, 2.0, 3.0]).
    if isinstance(sliders, (str, bytes)) or not isinstance(
            sliders, (list, tuple)):
        raise ValueError("sliders must be a list of dB numbers")
    return [_check_number(v, "slider") for v in sliders]


def _check_mix(mix: Any) -> None:
    if not isinstance(mix, dict):
        raise SoundscapeStoreError("a saved mix is not an object")
    if not isinstance(mix.get("name"), str) \
            or not mix["name"].strip():
        raise SoundscapeStoreError("a saved mix has no name")
    if not isinstance(mix.get("generator"), str) \
            or not mix["generator"].strip():
        raise SoundscapeStoreError(
            f"saved mix {mix['name']!r} has no generator")
    try:
        _check_sliders(mix.get("sliders"))
    except ValueError as exc:
        raise SoundscapeStoreError(
            f"saved mix {mix['name']!r}: {exc}") from exc
    if "animate" in mix and not isinstance(mix["animate"], bool):
        raise SoundscapeStoreError(
            f"saved mix {mix['name']!r}: animate must be true/false")
    if "duration_s" in mix:
        if not _finite(mix["duration_s"]) \
                or float(mix["duration_s"]) <= 0:
            raise SoundscapeStoreError(
                f"saved mix {mix['name']!r}: duration_s must be "
                "a positive number")


def open_store(home: str | os.PathLike[str]) -> SoundscapeStore:
    """Open the soundscape store for a home (reads only; a missing
    file is an empty store and nothing is created until a save)."""
    return SoundscapeStore(home)


class SoundscapeStore:
    """Atomic JSON store for mixes, hearing profile and last render."""

    def __init__(self, home: str | os.PathLike[str]) -> None:
        if isinstance(home, (str, os.PathLike)):
            home = os.fspath(home)
        if not isinstance(home, str) or not home.strip():
            raise ValueError("soundscape home must be a path string")
        self.home = Path(home).expanduser()
        self.path = self.home / "data" / _FILE_NAME
        self._data: dict[str, Any] = self._load()

    def _load(self) -> dict[str, Any]:
        if self.path.is_symlink():
            raise SoundscapeStoreError(
                "soundscape store is a symlink — refusing to read "
                "or write through it")
        if not self.path.exists():
            return {"mixes": {}, "hearing": {}, "last_render": None}
        if not self.path.is_file():
            raise SoundscapeStoreError(
                "soundscape store path is not a file")
        try:
            with open(self.path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError) as exc:
            raise SoundscapeStoreError(
                "soundscape store is corrupt or unreadable — "
                "refusing to empty or overwrite it; repair or "
                f"remove {self.path} to start again") from exc
        if not isinstance(data, dict):
            raise SoundscapeStoreError(
                "soundscape store is corrupt (not an object) — "
                "refusing to empty or overwrite it")
        mixes = data.setdefault("mixes", {})
        hearing = data.setdefault("hearing", {})
        data.setdefault("last_render", None)
        if not isinstance(mixes, dict):
            raise SoundscapeStoreError(
                "soundscape store mixes are corrupt (not an object)")
        for mix in mixes.values():
            _check_mix(mix)
        if not isinstance(hearing, dict):
            raise SoundscapeStoreError(
                "soundscape store hearing profile is corrupt")
        for key, value in hearing.items():
            try:
                band = float(key)
            except (TypeError, ValueError):
                raise SoundscapeStoreError(
                    "soundscape store hearing band is corrupt"
                ) from None
            if not math.isfinite(band) or not _finite(value):
                raise SoundscapeStoreError(
                    "soundscape store hearing profile is corrupt")
        if data["last_render"] is not None and not isinstance(
                data["last_render"], dict):
            raise SoundscapeStoreError(
                "soundscape store last render is corrupt")
        return data

    def _save(self) -> bool:
        if self.path.is_symlink():
            raise SoundscapeStoreError(
                "soundscape store is a symlink — refusing to "
                "write through it")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=str(self.path.parent),
                                       prefix=".soundscapes-",
                                       suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(self._data, fh, indent=2,
                              sort_keys=True, allow_nan=False)
                    fh.write("\n")
                os.replace(tmp, self.path)
            except Exception:  # noqa: BLE001
                with contextlib.suppress(OSError):
                    os.unlink(tmp)
                raise
            return True
        except SoundscapeStoreError:
            raise
        except Exception as exc:  # noqa: BLE001 — honest, not False
            raise SoundscapeStoreError(
                f"soundscape store could not be written: {exc}"
            ) from exc

    @staticmethod
    def _key(name: Any) -> str:
        if not isinstance(name, str):
            raise ValueError("mix name must be a string")
        return name.strip().lower()

    # -- mixes ---------------------------------------------------------

    def save_mix(self, name: str, generator: str,
                 sliders: Any, *, animate: bool = False,
                 duration_s: float = _DEFAULT_DURATION_S) -> bool:
        """Save (or overwrite) a named mix. Garbage types refuse
        (ValueError); a failed write raises SoundscapeStoreError —
        never a silent False. Returns False only on a blank name,
        the long-standing shape."""
        key = self._key(name)
        if not key:
            return False
        if not isinstance(generator, str) or not generator.strip():
            raise ValueError("mix generator must be a string")
        if not isinstance(animate, bool):
            raise ValueError("animate must be true or false")
        duration = _check_number(duration_s, "duration_s")
        if duration <= 0:
            raise ValueError("duration_s must be positive")
        self._data.setdefault("mixes", {})[key] = {
            "name": name.strip(),
            "generator": generator.strip(),
            "sliders": _check_sliders(sliders),
            "animate": animate,
            "duration_s": duration,
        }
        return self._save()

    def load_mix(self, name: str) -> dict[str, Any] | None:
        """Load a named mix (case-insensitive) or None."""
        mix = self._data.get("mixes", {}).get(self._key(name))
        return dict(mix) if isinstance(mix, dict) else None

    def delete_mix(self, name: str) -> bool:
        mixes = self._data.get("mixes", {})
        if self._key(name) not in mixes:
            return False
        del mixes[self._key(name)]
        return self._save()

    def list_mixes(self) -> list[str]:
        return sorted(m["name"] for m in
                      self._data.get("mixes", {}).values()
                      if isinstance(m, dict) and m.get("name"))

    # -- hearing profile ------------------------------------------------

    def set_hearing(self, profile: dict[float, float]) -> bool:
        """Store the hearing profile, keyed by band centre in Hz."""
        if not isinstance(profile, dict):
            raise ValueError("hearing profile must be an object")
        hearing: dict[str, float] = {}
        for key, value in profile.items():
            band = _check_number(key, "hearing band")
            hearing[str(band)] = _check_number(value, "hearing gain")
        self._data["hearing"] = hearing
        return self._save()

    def hearing(self) -> dict[float, float]:
        """The hearing profile, keyed by band centre in Hz."""
        hearing = self._data.get("hearing", {})
        return {float(k): float(v) for k, v in hearing.items()}

    def set_hearing_band(self, band: float, gain_db: float) -> bool:
        profile = self.hearing()
        profile[_check_number(band, "hearing band")] = _check_number(
            gain_db, "hearing gain")
        return self.set_hearing(profile)

    # -- last render ----------------------------------------------------

    def set_last(self, receipt: dict[str, Any]) -> bool:
        if not isinstance(receipt, dict):
            raise ValueError("last render receipt must be an object")
        self._data["last_render"] = dict(receipt)
        return self._save()

    def last(self) -> dict[str, Any] | None:
        render = self._data.get("last_render")
        return dict(render) if isinstance(render, dict) else None
