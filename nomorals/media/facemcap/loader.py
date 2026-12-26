"""The clip-info loader — a manifest ties a CSV to its mapping.

The bevy-facial-mocap pattern (storytold/bevy-mocap, pattern
only): a ``.morph_anim.json`` file points at the CSV, names the
animation root, optionally overrides the fps, and optionally
points at a mapping file. The loader resolves the CSV and
mapping paths relative to the manifest's own directory (the
clone resolves them through Bevy's asset paths; Devon's files
live on disk, so the manifest's directory is the base), parses
the CSV, applies the mapping, and hands back a face take.

A CSV can also load directly, without a manifest — the root
defaults to the file's stem and the fps is the deduced one.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from ..rig.rig import ARKIT_BLENDSHAPES
from .csv import CSVAnimation
from .errors import FaceMocapError
from .mapping import FaceMapping, MorphMapping, default_arkit_mapping
from .take import FaceFrame, FaceTake

__all__ = [
    "load_csv",
    "load_manifest",
    "load_take_json",
]


def _check_path(path: Any, *, what: str,
                kind: str = "bad_take") -> Path:
    """A caller path validated before any file is touched:
    a real path string, never a symlink (refused, not
    followed), and no path echoed in a refusal."""
    if not isinstance(path, (str, Path)) \
            or not str(path).strip() or "\x00" in str(path):
        raise FaceMocapError(
            f"{what} path must be a path string", kind=kind)
    target = Path(path).expanduser()
    if target.is_symlink():
        raise FaceMocapError(
            f"refusing to load {what} through a symlink",
            kind="symlink_file")
    return target


def _check_fps(fps: Any) -> float | None:
    """An fps override: None (deduce) or a positive finite
    number. 0/true/"30"/NaN are refused by name, never
    laundered into a deduced or default fps."""
    if fps is None:
        return None
    if isinstance(fps, bool) \
            or not isinstance(fps, (int, float)) \
            or not math.isfinite(fps) or fps <= 0:
        raise FaceMocapError(
            "fps must be a positive finite number "
            "(0 is refused, never widened)",
            kind="bad_manifest")
    return float(fps)


def _check_root(root_name: Any) -> str | None:
    if root_name is None:
        return None
    if not isinstance(root_name, str) or not root_name.strip():
        raise FaceMocapError(
            "root_name must be a non-empty name",
            kind="bad_manifest")
    return root_name.strip()


def _check_name(name: Any) -> str | None:
    if name is None:
        return None
    if not isinstance(name, str) or not name.strip():
        raise FaceMocapError(
            "take name must be a non-empty name",
            kind="bad_take")
    return name.strip()


def _resolve(base: Path, raw: str, *, what: str) -> Path:
    """A manifest-relative path: absolute stays absolute,
    relative resolves against the manifest's directory. A
    symlinked target is refused, never followed, and no
    path is echoed back."""
    if not isinstance(raw, str) or not raw.strip() \
            or "\x00" in raw:
        raise FaceMocapError(
            f"manifest {what} must be a path string",
            kind="bad_manifest")
    candidate = Path(raw.strip()).expanduser()
    if not candidate.is_absolute():
        candidate = base / candidate
    if candidate.is_symlink():
        raise FaceMocapError(
            f"refusing to load the manifest's {what} "
            "through a symlink", kind="symlink_file")
    if not candidate.is_file():
        raise FaceMocapError(
            f"no {what} there", kind="missing_file")
    return candidate


def _build(name: str, animation: CSVAnimation, *,
           root_name: str, fps: float | None,
           mapping: FaceMapping | None,
           source: str) -> FaceTake:
    """Parse + map + take. ``mapping=None`` means identity:
    CSV columns drive same-named rig blendshapes, and bone
    entries are impossible without a mapping file."""
    checked = _check_fps(fps)
    use_fps = checked if checked is not None else animation.fps
    if mapping is not None:
        use_mapping = mapping
    else:
        # Identity, as documented: every CSV column the rig
        # has drives the same-named rig blendshape. A column
        # the rig does not have (a bone-driving column, say)
        # is unmapped, not refused — bones need a mapping file
        # by definition, and the take reports the unmapped
        # columns. (An empty mapping would load a take with no
        # face at all — the first version of this loader did
        # exactly that.)
        use_mapping = FaceMapping(entries=[
            (MorphMapping(name), name)
            for name in animation.morph_names
            if name in ARKIT_BLENDSHAPES])
    applied = use_mapping.apply(
        animation, rig_blendshapes=ARKIT_BLENDSHAPES)
    frames = [
        FaceFrame(time_s=index / use_fps,
                  blendshapes=dict(blend),
                  bones={bone: tuple(values)
                         for bone, values in bones.items()})
        for index, (blend, bones) in enumerate(zip(
            applied["blendshapes"], applied["bones"],
            strict=True))]
    return FaceTake(name=name, root_name=root_name, fps=use_fps,
                    morph_names=list(animation.morph_names),
                    frames=frames,
                    unmapped=tuple(applied["unmapped"]),
                    source=source)


def load_csv(path: str | Path, *, name: str | None = None,
             root_name: str | None = None,
             fps: float | None = None,
             mapping: FaceMapping | str | None = None) -> FaceTake:
    """Load a LiveLink CSV directly. ``mapping`` is a mapping
    object, a path to a mapping JSON file, the literal
    ``"arkit"`` (the bundled 52-name rename table), or None
    (identity — CSV columns drive same-named blendshapes).
    Garbage fps/root/mapping types are refused before the
    file is touched; a symlinked CSV is refused, never
    followed, and no path is echoed back."""
    checked_fps = _check_fps(fps)
    checked_root = _check_root(root_name)
    checked_name = _check_name(name)
    use_mapping = _coerce_mapping(mapping)
    target = _check_path(path, what="CSV", kind="bad_csv")
    if not target.is_file():
        raise FaceMocapError(
            "no CSV file there", kind="missing_csv")
    try:
        text = target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise FaceMocapError(
            "the CSV file is unreadable", kind="bad_csv") from exc
    animation = CSVAnimation.parse(text)
    return _build(checked_name or target.stem, animation,
                  root_name=checked_root or target.stem,
                  fps=checked_fps,
                  mapping=use_mapping, source=str(target))


def load_manifest(path: str | Path, *,
                  name: str | None = None) -> FaceTake:
    """Load a ``.morph_anim.json`` manifest: ``{csv,
    root_name, fps?, mapping?}``. A missing file, a malformed
    manifest, a missing key, or an unreadable CSV/mapping is
    refused by name; symlinks are refused, never followed,
    and no path is echoed back."""
    checked_name = _check_name(name)
    target = _check_path(path, what="manifest",
                         kind="bad_manifest")
    if not target.is_file():
        raise FaceMocapError(
            "no manifest there", kind="missing_manifest")
    try:
        blob = json.loads(target.read_text(encoding="utf-8"))
    except (ValueError, OSError, UnicodeDecodeError) as exc:
        raise FaceMocapError(
            "the manifest is unreadable or damaged",
            kind="bad_manifest") from exc
    if not isinstance(blob, dict):
        raise FaceMocapError(
            "the manifest must be a JSON object",
            kind="bad_manifest")
    csv_raw = blob.get("csv")
    root_name = blob.get("root_name")
    if not isinstance(csv_raw, str) or not csv_raw.strip():
        raise FaceMocapError(
            "the manifest needs a 'csv' path",
            kind="bad_manifest")
    if not isinstance(root_name, str) or not root_name.strip():
        raise FaceMocapError(
            "the manifest needs a 'root_name'",
            kind="bad_manifest")
    # fps true/0/NaN in a manifest is refused, never
    # laundered into 1fps or the deduced fps.
    checked_fps = _check_fps(blob.get("fps"))
    base = target.parent
    csv_path = _resolve(base, csv_raw, what="CSV file")
    mapping: FaceMapping | None = None
    mapping_raw = blob.get("mapping")
    if mapping_raw is not None:
        if not isinstance(mapping_raw, str) \
                or not mapping_raw.strip():
            raise FaceMocapError(
                "the manifest 'mapping' must be a path string",
                kind="bad_manifest")
        if mapping_raw.strip() == "arkit":
            mapping = default_arkit_mapping()
        else:
            mapping = FaceMapping.from_file(
                _resolve(base, mapping_raw, what="mapping file"))
    try:
        text = csv_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise FaceMocapError(
            "the manifest's CSV file is unreadable",
            kind="bad_csv") from exc
    animation = CSVAnimation.parse(text)
    return _build(checked_name or target.stem, animation,
                  root_name=root_name.strip(),
                  fps=checked_fps,
                  mapping=mapping, source=str(target))


def _coerce_mapping(
        mapping: FaceMapping | str | None) -> FaceMapping | None:
    """A mapping argument into a mapping object (or None for
    identity). ``False``/``0``/``"false"`` are refused by
    name, never laundered into the identity mapping."""
    if mapping is None or isinstance(mapping, FaceMapping):
        return mapping
    if isinstance(mapping, str) and mapping.strip() == "arkit":
        return default_arkit_mapping()
    if isinstance(mapping, (str, Path)) \
            and str(mapping).strip() \
            and str(mapping).strip().lower() != "false":
        return FaceMapping.from_file(mapping)
    raise FaceMocapError(
        "mapping must be 'arkit', a mapping file path, or "
        "omitted for identity", kind="bad_mapping")


def load_take_json(path: str | Path, *,
                   name: str | None = None) -> FaceTake:
    """Load a face take from its own JSON shape (what
    :meth:`FaceTake.to_json` writes). A missing or malformed
    file is refused by name; a symlinked take is refused,
    never followed, and no path is echoed back."""
    checked_name = _check_name(name)
    target = _check_path(path, what="face take")
    if not target.is_file():
        raise FaceMocapError(
            "no face take there", kind="missing_take")
    try:
        blob = json.loads(target.read_text(encoding="utf-8"))
    except (ValueError, OSError, UnicodeDecodeError) as exc:
        raise FaceMocapError(
            "the face take file is unreadable or damaged",
            kind="bad_take") from exc
    take = FaceTake.from_json(blob, where="the face take file")
    if checked_name is not None:
        take.name = checked_name
    return take
