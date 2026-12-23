"""Archives digest department: hashing + manifest verification.

Streaming SHA-256 (never whole-file in memory), parallel
hashing lanes, manifest comparison (added/removed/changed), and
manifest-versus-files verification so a bundle or index claim
can be checked against the bytes on disk, in parallel, with
per-file verdicts.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Iterable, Optional

from .pipeline import parallel_map

__all__ = [
    "compare_manifests", "hash_files", "sha256_bytes",
    "sha256_file", "verify_manifest_files",
]

def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str:
    """Streaming SHA-256 of a file — the seam's one hash helper."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_bytes(data: bytes) -> str:
    """SHA-256 hex digest of in-memory bytes."""
    return hashlib.sha256(bytes(data)).hexdigest()


def hash_files(paths: Iterable[str | Path], *,
               workers: Optional[int] = None,
               owner: bool = False) -> list[dict[str, Any]]:
    """Hash many files on parallel lanes, order preserved.

    One unreadable file yields its own error slot and never
    sinks the batch.
    """
    seq = [Path(p) for p in paths]

    def one(path: Path) -> dict[str, Any]:
        try:
            return {"path": str(path), "ok": True,
                    "sha256": sha256_file(path),
                    "size": path.stat().st_size}
        except OSError as exc:
            return {"path": str(path), "ok": False,
                    "error": f"{type(exc).__name__}: {exc}"}

    return parallel_map(one, seq, workers=workers, owner=owner,
                        capture_errors=True)


def _manifest_map(manifest: Any) -> dict[str, dict[str, Any]]:
    """Member map from a bundle manifest dict or member list."""
    members = (manifest.get("members") if isinstance(manifest, dict)
               else manifest) or []
    return {str(m["name"]): dict(m) for m in members
            if isinstance(m, dict) and m.get("name")}


def compare_manifests(before: Any, after: Any) -> dict[str, Any]:
    """Diff two manifests: added, removed, changed members."""
    old, new = _manifest_map(before), _manifest_map(after)
    changed = []
    for name in sorted(old.keys() & new.keys()):
        if (old[name].get("sha256") != new[name].get("sha256")
                or old[name].get("size") != new[name].get("size")):
            changed.append({"name": name,
                            "before": old[name],
                            "after": new[name]})
    return {"added": sorted(new.keys() - old.keys()),
            "removed": sorted(old.keys() - new.keys()),
            "changed": changed,
            "unchanged": sum(
                1 for name in old.keys() & new.keys()
                if name not in {c["name"] for c in changed})}


def verify_manifest_files(root: str | Path, manifest: Any, *,
                          workers: Optional[int] = None,
                          ) -> dict[str, Any]:
    """Verify files under ``root`` against a manifest, in parallel.

    Every member gets a verdict (ok / missing / size / sha256);
    the summary is honest about partial verification.
    """
    base = Path(root)
    members = [m for m in _manifest_map(manifest).values()
               if not m.get("is_dir")]

    def one(member: dict[str, Any]) -> dict[str, Any]:
        target = base / str(member["name"])
        if not target.is_file():
            return {"name": member["name"], "ok": False,
                    "problem": "missing"}
        try:
            size = target.stat().st_size
            digest = sha256_file(target)
        except OSError as exc:
            return {"name": member["name"], "ok": False,
                    "problem": f"{type(exc).__name__}: {exc}"}
        if member.get("size") not in (None, size):
            return {"name": member["name"], "ok": False,
                    "problem": f"size {size} != {member['size']}"}
        if member.get("sha256") and digest != member["sha256"]:
            return {"name": member["name"], "ok": False,
                    "problem": "sha256 mismatch"}
        return {"name": member["name"], "ok": True}

    results = parallel_map(one, members, workers=workers,
                           capture_errors=True)
    failed = [r for r in results if not r.get("ok")]
    return {"ok": not failed, "checked": len(results),
            "failed": failed, "results": results}
