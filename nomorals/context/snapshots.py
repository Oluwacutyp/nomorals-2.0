"""Named snapshots of assembled context: save, rewind, restore.

A mission that is about to try a risky plan can snapshot its context first
and rewind to it afterwards.  Snapshots are plain JSON on disk — inspectable,
diffable, portable.

:func:`snapshot_diff` compares two snapshots (or two :class:`BuiltContext`
objects) section by section: which sections appeared, vanished, flipped
truncated, and where the token deltas are.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import uuid
from urllib.parse import quote, unquote
from pathlib import Path
from typing import Any

from .engine import BuiltContext
from .scope import ContextScope
from .sections import Section

__all__ = [
    "SnapshotStore",
    "snapshot_to_dict",
    "snapshot_from_dict",
    "snapshot_diff",
    "format_snapshot_diff",
]

_SCHEMA_VERSION = 1


def _json_safe(value: Any) -> Any:
    """Best-effort JSON-safe copy: tuples->lists, exotic values->str.

    Snapshot meta is free-form (ordering, cache plan, rot report, ...);
    one non-serializable value must not make the whole snapshot unsavable,
    but it is stringified explicitly rather than silently dropped.
    """
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return str(value)


def snapshot_to_dict(built: BuiltContext, name: str) -> dict:
    return {
        "schema": _SCHEMA_VERSION,
        "name": name,
        "saved_at": time.time(),
        "text": built.text,
        "total_tokens": built.total_tokens,
        "over_budget": built.over_budget,
        "budget_total": built.budget_total,
        "dropped": list(built.dropped),
        "truncated": list(built.truncated),
        # Build metadata (ordering, tagged, cache plan, missing-keep
        # report, ...) round-trips with the snapshot; it used to be lost.
        "meta": _json_safe(dict(built.meta)),
        "missing_keep": _json_safe(dict(getattr(built, "missing_keep", {}))),
        "over_allocation": list(getattr(built, "over_allocation", [])),
        "sections": [
            {
                "name": s.name,
                "content": s.content,
                "priority": s.priority,
                "load_bearing": s.load_bearing,
                "keep": list(s.keep),
                "truncated": s.truncated,
                "dropped": s.dropped,
                "volatile": s.volatile,
                "meta": _json_safe(dict(s.meta)),
                "missing_keep": list(s.missing_keep),
                "over_allocation": s.over_allocation,
            }
            for s in built.sections
        ],
    }


def _invalid(reason: str) -> ValueError:
    return ValueError(f"invalid context snapshot: {reason}")


def snapshot_from_dict(data: dict) -> BuiltContext:
    """Restore a :class:`BuiltContext`, validating the schema first.

    Raises ``ValueError`` with a specific reason for anything malformed
    (wrong type, missing/unsupported schema version, sections that are
    not a list of named objects, ...) instead of a bare ``KeyError`` /
    ``TypeError`` from deep inside the restore.
    """
    if not isinstance(data, dict):
        raise _invalid(f"expected a JSON object, got {type(data).__name__}")
    schema = data.get("schema")
    if schema is None:
        raise _invalid("missing 'schema' version")
    if not isinstance(schema, int) or isinstance(schema, bool):
        raise _invalid(f"'schema' must be an integer, got {schema!r}")
    if schema != _SCHEMA_VERSION:
        raise _invalid(
            f"unsupported schema version {schema} "
            f"(this build reads version {_SCHEMA_VERSION})")
    for key in ("text",):
        if key in data and not isinstance(data[key], str):
            raise _invalid(f"'{key}' must be a string")
    for key in ("total_tokens", "budget_total"):
        if key in data and (isinstance(data[key], bool)
                            or not isinstance(data[key], (int, float))):
            raise _invalid(f"'{key}' must be a number")
    for key in ("dropped", "truncated", "over_allocation"):
        if key in data and not (
                isinstance(data[key], list)
                and all(isinstance(v, str) for v in data[key])):
            raise _invalid(f"'{key}' must be a list of strings")
    if "meta" in data and not isinstance(data["meta"], dict):
        raise _invalid("'meta' must be an object")
    if "missing_keep" in data and not isinstance(data["missing_keep"], dict):
        raise _invalid("'missing_keep' must be an object")
    raw_sections = data.get("sections", [])
    if not isinstance(raw_sections, list):
        raise _invalid("'sections' must be a list")
    sections: list[Section] = []
    for idx, entry in enumerate(raw_sections):
        if not isinstance(entry, dict):
            raise _invalid(f"sections[{idx}] must be an object")
        if not isinstance(entry.get("name"), str) or not entry["name"]:
            raise _invalid(f"sections[{idx}] is missing a string 'name'")
        if "content" in entry and not isinstance(entry["content"], str):
            raise _invalid(f"sections[{idx}].content must be a string")
        if "priority" in entry and (
                isinstance(entry["priority"], bool)
                or not isinstance(entry["priority"], (int, float))):
            raise _invalid(f"sections[{idx}].priority must be a number")
        if "missing_keep" in entry and not (
                isinstance(entry["missing_keep"], list)
                and all(isinstance(v, str)
                        for v in entry["missing_keep"])):
            raise _invalid(
                f"sections[{idx}].missing_keep must be a list of strings")
        if "keep" in entry and not (
                isinstance(entry["keep"], list)
                and all(isinstance(v, str) for v in entry["keep"])):
            raise _invalid(f"sections[{idx}].keep must be a list of strings")
        if "meta" in entry and not isinstance(entry["meta"], dict):
            raise _invalid(f"sections[{idx}].meta must be an object")
        sections.append(Section(
            name=entry["name"],
            content=entry.get("content", ""),
            priority=float(entry.get("priority", 50.0)),
            load_bearing=bool(entry.get("load_bearing", False)),
            keep=tuple(entry.get("keep") or ()),
            truncated=bool(entry.get("truncated", False)),
            dropped=bool(entry.get("dropped", False)),
            volatile=bool(entry.get("volatile", False)),
            meta=dict(entry.get("meta") or {}),
            missing_keep=tuple(entry.get("missing_keep") or ()),
            over_allocation=bool(entry.get("over_allocation", False)),
        ))
    return BuiltContext(
        text=data.get("text", ""),
        sections=sections,
        total_tokens=int(data.get("total_tokens", 0)),
        over_budget=bool(data.get("over_budget", False)),
        budget_total=int(data.get("budget_total", 0)),
        dropped=list(data.get("dropped", [])),
        truncated=list(data.get("truncated", [])),
        meta=dict(data.get("meta") or {}),
        missing_keep={
            str(k): list(v) if isinstance(v, list) else [str(v)]
            for k, v in (data.get("missing_keep") or {}).items()
        },
        over_allocation=list(data.get("over_allocation", [])),
    )


def snapshot_diff(
    older: BuiltContext, newer: BuiltContext
) -> dict[str, Any]:
    """Section-level diff between two built contexts.

    Returns ``token_delta`` (newer − older), plus per-section rows with
    ``status`` in ``added``/``removed``/``changed``/``same`` and flags for
    sections that flipped ``truncated`` either way.
    """
    def _aggregate(sections: list[Section]) -> dict[str, Section]:
        # Duplicate section names aggregate instead of silently
        # overwriting: the diff must account for every token.
        out: dict[str, Section] = {}
        for sec in sections:
            if sec.name in out:
                prev = out[sec.name]
                out[sec.name] = Section(
                    name=sec.name,
                    content=prev.content + "\n" + sec.content,
                    priority=sec.priority,
                    load_bearing=prev.load_bearing or sec.load_bearing,
                    truncated=prev.truncated or sec.truncated)
            else:
                out[sec.name] = sec
        return out

    old_map = _aggregate(older.sections)
    new_map = _aggregate(newer.sections)
    rows: list[dict[str, Any]] = []
    for name in dict.fromkeys(list(old_map) + list(new_map)):
        old_s = old_map.get(name)
        new_s = new_map.get(name)
        if old_s is None:
            rows.append({
                "name": name, "status": "added",
                "old_tokens": 0, "new_tokens": new_s.tokens,
                "token_delta": new_s.tokens,
                "truncated_flip": bool(new_s.truncated),
            })
        elif new_s is None:
            rows.append({
                "name": name, "status": "removed",
                "old_tokens": old_s.tokens, "new_tokens": 0,
                "token_delta": -old_s.tokens,
                "truncated_flip": False,
            })
        else:
            changed = old_s.content != new_s.content
            rows.append({
                "name": name,
                "status": "changed" if changed else "same",
                "old_tokens": old_s.tokens,
                "new_tokens": new_s.tokens,
                "token_delta": new_s.tokens - old_s.tokens,
                "truncated_flip": old_s.truncated != new_s.truncated,
            })
    rows.sort(key=lambda r: abs(r["token_delta"]), reverse=True)
    return {
        "old_tokens": older.total_tokens,
        "new_tokens": newer.total_tokens,
        "token_delta": newer.total_tokens - older.total_tokens,
        "sections": rows,
    }


def format_snapshot_diff(diff: dict[str, Any], *, style: str = "plain") -> str:
    """Render a :func:`snapshot_diff` result as readable text."""
    fancy = style == "fancy"
    delta = diff["token_delta"]
    sign = "+" if delta >= 0 else ""
    lines = [
        f"Snapshot diff: ~{diff['old_tokens']} → ~{diff['new_tokens']} "
        f"tokens ({sign}{delta})"
    ]
    for row in diff["sections"]:
        if row["status"] == "same" and not row["truncated_flip"]:
            continue
        marker = {
            "added": "+" if not fancy else "✚",
            "removed": "-" if not fancy else "✖",
            "changed": "~" if not fancy else "≈",
        }[row["status"]]
        flip = " [truncation flipped]" if row["truncated_flip"] else ""
        d = row["token_delta"]
        dsign = "+" if d >= 0 else ""
        lines.append(
            f"  {marker} {row['name']:<14} {dsign}{d} tokens{flip}"
        )
    if len(lines) == 1:
        lines.append("  (no section changes)")
    return "\n".join(lines)


class SnapshotStore:
    """Save/restore named :class:`BuiltContext` snapshots as JSON files."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=True)
        #: Serializes save/prune/delete within this store so
        #: parallel snapshot building cannot interleave a prune
        #: with a save or share one tmp file.
        self._lock = threading.Lock()

    def _file(self, name: str) -> Path:
        """Filesystem path for ``name`` — collision-free and reversible.

        Percent-encoding keeps ``a/b`` and ``a_b`` (and ``a b``) distinct;
        the old replace-with-underscore scheme silently aliased them onto
        one file.  Plain names (``rewind-point``) encode to themselves, so
        existing snapshot files keep working.  Over-long names fall back
        to a hash-suffixed stem (the true name lives inside the file).
        """
        if not name or not str(name).strip():
            raise ValueError("snapshot name required")
        encoded = quote(str(name), safe="-_.")
        if len(encoded) > 180:
            digest = hashlib.sha256(str(name).encode("utf-8")).hexdigest()[:16]
            encoded = f"{encoded[:120]}~h~{digest}"
        return self.path / f"{encoded}.json"

    def _legacy_file(self, name: str) -> Path:
        """Pre-encoding filename, for loading snapshots saved by old builds."""
        safe = "".join(c if (c.isalnum() or c in "-_.") else "_" for c in name)
        return self.path / f"{safe}.json"

    def _resolve(self, name: str) -> Path:
        target = self._file(name)
        if target.exists():
            return target
        legacy = self._legacy_file(name)
        if legacy != target and legacy.exists():
            return legacy
        return target

    def _read(self, name: str) -> dict:
        target = self._resolve(name)
        if not target.exists():
            raise FileNotFoundError(f"no context snapshot named {name!r}")
        try:
            return json.loads(target.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"invalid context snapshot {name!r}: not valid JSON "
                f"({exc})") from exc

    def save(self, name: str, built: BuiltContext) -> Path:
        """Persist a built context under ``name``.  Overwrites atomically.

        The tmp file is unique per save (pid + thread + uuid):
        parallel saves of the same name used to share one
        ``.tmp`` and could replace the target with a torn mix.
        The built context's scope (``meta["scope"]``) rides in
        the snapshot so :meth:`load` can refuse cross-room
        restore.
        """
        target = self._file(name)
        payload = json.dumps(snapshot_to_dict(built, name), indent=2)
        with self._lock:
            tmp = target.with_name(
                f".{target.name}.{os.getpid()}"
                f".{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp")
            try:
                tmp.write_text(payload, encoding="utf-8")
                tmp.replace(target)
            finally:
                if tmp.exists():
                    tmp.unlink()
        return target

    def load(self, name: str,
             scope: ContextScope | dict | None = None) -> BuiltContext:
        """Restore a snapshot.

        Raises ``FileNotFoundError`` when unknown and ``ValueError``
        (with the specific schema problem) when the file is malformed.

        With ``scope`` given, the restore is scope-gated: a
        snapshot stamped with another room (or owner-private
        scope) refuses to load into a restricted scope — a saved
        prompt is context, and context does not cross rooms.
        Snapshots with no scope stamp are unknown-room and also
        refuse a restricted scope (fail closed); an owner-room /
        owner-override scope, or no scope at all (local trusted
        caller), loads anything.
        """
        built = snapshot_from_dict(self._read(name))
        if scope is not None:
            sc = (scope if isinstance(scope, ContextScope)
                  else ContextScope.from_dict(scope))
            if not sc.allow_cross_chat:
                stamp = (built.meta or {}).get("scope")
                if not isinstance(stamp, dict):
                    raise ValueError(
                        f"context snapshot {name!r} has no scope stamp; "
                        f"refusing restore into restricted scope "
                        f"{sc.chat_key!r}")
                snap_scope = ContextScope.from_dict(stamp)
                if snap_scope.allow_owner_private and \
                        not sc.allow_owner_private:
                    raise ValueError(
                        f"context snapshot {name!r} is owner-private; "
                        f"refusing restore into restricted scope "
                        f"{sc.chat_key!r}")
                if snap_scope.chat_key != sc.chat_key:
                    raise ValueError(
                        f"context snapshot {name!r} belongs to room "
                        f"{snap_scope.chat_key!r}, not {sc.chat_key!r}; "
                        f"refusing cross-room restore")
        return built

    def list(self) -> list[str]:
        names: list[str] = []
        for path in self.path.glob("*.json"):
            if "~h~" in path.stem:
                # Hash-suffixed long name: recover the true name from file.
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    names.append(str(data.get("name") or path.stem))
                    continue
                except Exception:  # noqa: BLE001 - list must not die on one file
                    pass
            names.append(unquote(path.stem))
        return sorted(names)

    def describe(self, name: str) -> dict[str, Any]:
        """Snapshot metadata without loading the full text content."""
        data = self._read(name)
        if not isinstance(data, dict):
            raise _invalid(f"snapshot {name!r} is not a JSON object")
        sections = data.get("sections", [])
        if not isinstance(sections, list):
            sections = []
        meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
        return {
            "name": data.get("name", name),
            "saved_at": data.get("saved_at"),
            "total_tokens": data.get("total_tokens", 0),
            "over_budget": bool(data.get("over_budget", False)),
            "budget_total": data.get("budget_total", 0),
            "section_count": len(sections),
            "sections": [s.get("name") for s in sections
                         if isinstance(s, dict)],
            "dropped": [str(v) for v in data.get("dropped", [])]
            if isinstance(data.get("dropped"), list) else [],
            "truncated": [str(v) for v in data.get("truncated", [])]
            if isinstance(data.get("truncated"), list) else [],
            "scope": meta.get("scope"),
            "meta": meta,
            "ordering": meta.get("ordering"),
        }

    def prune(self, keep_n: int | None = None) -> list[str]:
        """Keep the ``keep_n`` most recently saved snapshots; delete the rest.

        ``keep_n=None`` reads ``NM_CONTEXT_SNAPSHOT_KEEP`` at call time
        (default 10); ``0`` means unlimited (nothing is pruned).  Returns
        the names that were deleted.
        """
        if keep_n is None:
            try:
                keep_n = int(os.environ.get("NM_CONTEXT_SNAPSHOT_KEEP", "10"))
            except ValueError:
                keep_n = 10
        if keep_n < 0:
            raise ValueError("keep_n must be non-negative")
        if keep_n == 0:
            return []
        with self._lock:
            files = sorted(
                self.path.glob("*.json"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            doomed = files[keep_n:]
            deleted: list[str] = []
            for path in doomed:
                # Report the true snapshot name (hash-suffixed
                # long names recover it from inside the file,
                # exactly as list() does).
                name = unquote(path.stem)
                if "~h~" in path.stem:
                    try:
                        data = json.loads(
                            path.read_text(encoding="utf-8"))
                        name = str(data.get("name") or name)
                    except Exception:  # noqa: BLE001
                        pass
                deleted.append(name)
                path.unlink()
            return deleted

    def delete(self, name: str) -> bool:
        with self._lock:
            target = self._resolve(name)
            if target.exists():
                target.unlink()
                return True
            return False
