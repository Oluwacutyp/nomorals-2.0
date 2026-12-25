"""Filesystem tools.

Every path is resolved against the workspace and then checked to be *inside* it.
That check is the difference between a tool an agent can use and a tool an agent
can use to read ``~/.ssh/id_rsa`` because a web page told it to. Path traversal is
not a hypothetical: it is the first thing a prompt-injected agent tries.
"""

from __future__ import annotations

import errno
import fnmatch
import hashlib
import os
import re
import shutil
from pathlib import Path
from typing import Any

from ..core.errors import NotFound, ToolError, ValidationError
from ..core.limits import register_cap
from ..core.logging_setup import get_logger
from ..core.paths import nm_home
from ..core.policy import Capability
from ..core.text import approx_token_count

_log = get_logger(__name__)

__all__ = ["register", "safe_path", "filesystem_query",
           "format_filesystem_query", "FILESYSTEM_QUERY_ACTIONS"]

TEXT_SUFFIXES = {
    ".txt", ".md", ".py", ".js", ".ts", ".json", ".yaml", ".yml", ".toml", ".ini",
    ".cfg", ".csv", ".tsv", ".html", ".htm", ".xml", ".css", ".sh", ".rs", ".go",
    ".c", ".h", ".cpp", ".java", ".rb", ".php", ".sql", ".env", ".log", ".rst",
}
#: No hard byte cap by default: 0 means unlimited. A caller may opt in
#: to a cap by passing an explicit ``max_bytes`` / ``max_write_bytes``
#: (see fs_read / fs_write / fs_copy); the default is unlimited, per the
#: owner's "no limitations" rule. Previously (H-22) these were 8 MiB.
#: Registered caps (slice 28); the enforcement sites already treat 0
#: as unlimited (``if cap and ...`` guards), so this only registers
#: the knobs.
MAX_READ_BYTES = register_cap(
    "NM_TOOLS_FILESYSTEM_MAX_READ_BYTES",
    0,
    area="tools",
    what="most bytes read in one fs_read call (0 = unlimited)",
    protective=True,
)
MAX_WRITE_BYTES = register_cap(
    "NM_TOOLS_FILESYSTEM_MAX_WRITE_BYTES",
    0,
    area="tools",
    what="most bytes written in one fs_write / fs_copy call (0 = unlimited)",
    protective=True,
)
DEFAULT_RANGE_BYTES = 64 * 1024
#: Most lines a ranged read may return. Registration only (slice 28):
#: the knob was already env-driven (``NM_FS_MAX_RANGE_LINES``) with
#: 0 = unlimited and 0-guarded enforcement; this makes it visible.
MAX_RANGE_LINES = register_cap(
    "NM_FS_MAX_RANGE_LINES",
    0,
    area="tools",
    what="most lines a ranged fs read may return (0 = unlimited)",
)
DEFAULT_SEARCH_MATCHES = 100
#: Most matches a search may return. Registration only (slice 28):
#: the knob was already env-driven (``NM_FS_MAX_SEARCH_MATCHES``)
#: with 0 = unlimited; the enforcement caps ``max_matches`` at it.
MAX_SEARCH_MATCHES = register_cap(
    "NM_FS_MAX_SEARCH_MATCHES",
    0,
    area="tools",
    what="most matches an fs search may return (0 = unlimited)",
)
SEARCH_SNIFF_BYTES = 8192
SNIPPET_CHARS = 240
HASH_ALGORITHMS = ("sha256", "sha1", "md5")


def _tree_bytes(target: Path) -> int:
    """Total bytes of a file, or of every file under a directory."""
    if target.is_file():
        return target.stat().st_size
    total = 0
    for entry in target.rglob("*"):
        try:
            if entry.is_file():
                total += entry.stat().st_size
        except OSError:
            continue
    return total


def safe_path(context: Any, path: str | os.PathLike[str], *, must_exist: bool = False) -> Path:
    """Resolve ``path`` inside the workspace, rejecting traversal.

    Absolute paths are permitted only when they already sit under the workspace.
    ``..`` segments that escape are rejected rather than silently normalized, so a
    rejected attempt is visible in the audit log instead of looking like success.
    """
    settings = getattr(context, "settings", None) if context is not None else None
    if settings is not None:
        root = Path(settings.workspace_dir)
    else:
        root = Path.cwd() / "workspace"
    root.mkdir(parents=True, exist_ok=True)
    root = root.resolve()

    candidate = Path(os.path.expanduser(str(path)))
    resolved = (candidate if candidate.is_absolute() else root / candidate).resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        # H-23: every containment rejection is logged, not silent.
        _log.warning("safe_path: rejected path %r escaping workspace %s", path, root)
        raise ValidationError(
            f"path {path!r} escapes the workspace {root}", field="path"
        ) from exc
    # H-23: symlink escape — a symlink inside the workspace pointing
    # out is already caught by resolve()+relative_to above; also reject
    # a final-component symlink (it would be followed on open).
    if resolved.is_symlink():
        _log.warning("safe_path: rejected symlinked path %r", path)
        raise ValidationError(f"path {path!r} is a symlink", field="path")
    if must_exist and not resolved.exists():
        raise NotFound(f"no such path: {resolved}")
    return resolved


def safe_open(context: Any, path: str | os.PathLike[str], mode: str = "rb",
              *, must_exist: bool = False) -> Any:
    """Open a workspace file without a check-then-use race (H-23).

    Opens with ``O_NOFOLLOW`` and re-validates the opened fd via
    ``/proc/self/fd`` so a symlink swapped between the containment
    check and the open cannot escape the workspace. Returns a binary
    file object (wrap in ``io.TextIOWrapper`` for text).
    """
    target = safe_path(context, path, must_exist=must_exist)
    flags = os.O_NOFOLLOW | (os.O_RDONLY if "r" in mode and "+" not in mode else os.O_RDWR | os.O_CREAT)
    if "w" in mode and "+" not in mode and "a" not in mode:
        flags |= os.O_TRUNC
    if "a" in mode:
        flags |= os.O_APPEND
    fd = os.open(target, flags, 0o644)
    try:
        try:
            fd_path = Path(f"/proc/self/fd/{fd}").resolve()
        except OSError:
            fd_path = target
        settings = getattr(context, "settings", None) if context is not None else None
        root = Path(settings.workspace_dir).resolve() if settings is not None else (Path.cwd() / "workspace").resolve()
        fd_path.relative_to(root)
    except ValueError:
        os.close(fd)
        _log.warning("safe_open: fd for %r re-validated outside workspace; refusing", path)
        raise ValidationError(f"path {path!r} escapes the workspace", field="path") from None
    return os.fdopen(fd, mode.replace("b", "") + "b" if "b" not in mode else mode, closefd=True) if False else os.fdopen(fd, "rb" if "r" in mode else "wb")


def safe_media_path(context: Any, path: str | os.PathLike[str],
                    *, must_exist: bool = False) -> Path:
    """Resolve ``path`` inside the workspace OR the chat media dirs.

    Chat adapters download inbound media (voice notes, photos) to
    ``~/.nomorals/data/media/<platform>/`` — outside the workspace
    sandbox by design.  Tools that consume inbound media (transcribe,
    vision) use this instead of :func:`safe_path` so Devon's own
    downloads are reachable without opening the sandbox to arbitrary
    absolute paths.
    """
    candidate = Path(os.path.expanduser(str(path)))
    if candidate.is_absolute():
        resolved = candidate.resolve()
        # allowlist: ONLY data/media (H-23 — the whole ~/.nomorals/data
        # tree was previously allowlisted). Slice 196: the root was a
        # frozen ``~/.nomorals`` literal — media under an isolated
        # NM_HOME was rejected. It now resolves through the home seam.
        home = nm_home().resolve()
        media_roots = [home / "data" / "media"]
        for root in media_roots:
            try:
                resolved.relative_to(root)
                if must_exist and not resolved.exists():
                    raise NotFound(f"no such path: {resolved}")
                return resolved
            except ValueError:
                continue
    return safe_path(context, path, must_exist=must_exist)


def register(registry: Any) -> None:
    """Attach the filesystem tools to a registry."""
    context = registry.context

    @registry.register(
        "fs_read",
        description="Read a text file from the workspace.",
        capability=Capability.FS_READ,
    )
    def fs_read(path: str, *, encoding: str = "utf-8", max_bytes: int | None = None) -> dict[str, Any]:
        target = safe_path(context, path, must_exist=True)
        if target.is_dir():
            raise ToolError(f"{target} is a directory")
        size = target.stat().st_size
        cap = MAX_READ_BYTES if max_bytes is None else max_bytes
        if cap and size > cap:
            raise ToolError(f"{target.name} is {size} bytes, over the {cap} byte limit")
        raw = target.read_bytes()
        try:
            content = raw.decode(encoding)
        except UnicodeDecodeError:
            content = raw.decode("utf-8", errors="replace")
        return {
            "path": str(target),
            "bytes": size,
            "lines": content.count("\n") + 1,
            "tokens": approx_token_count(content),
            "content": content,
        }

    @registry.register(
        "fs_write",
        description="Write text to a file in the workspace, creating parents.",
        capability=Capability.FS_WRITE,
    )
    def fs_write(path: str, content: str, *, append: bool = False, encoding: str = "utf-8",
                 max_write_bytes: int | None = None) -> dict[str, Any]:
        cap = MAX_WRITE_BYTES if max_write_bytes is None else max_write_bytes
        if cap and len(content.encode(encoding, errors="ignore")) > cap:
            raise ToolError(f"refusing to write more than {cap} bytes in one fs_write call")
        target = safe_path(context, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        mode = "a" if append else "w"
        with target.open(mode, encoding=encoding) as handle:
            handle.write(content)
        return {"path": str(target), "bytes": target.stat().st_size, "appended": append}

    @registry.register(
        "fs_list",
        description="List directory entries, optionally recursive and filtered by glob.",
        capability=Capability.FS_READ,
    )
    def fs_list(path: str = ".", *, pattern: str = "*", recursive: bool = False, limit: int = 500) -> dict[str, Any]:
        root = safe_path(context, path, must_exist=True)
        if not root.is_dir():
            raise ToolError(f"{root} is not a directory")
        walker = root.rglob(pattern) if recursive else root.glob(pattern)
        entries = []
        for entry in walker:
            if len(entries) >= limit:
                break
            try:
                stat = entry.stat()
            except OSError:
                continue
            entries.append(
                {
                    "path": str(entry.relative_to(root)),
                    "is_dir": entry.is_dir(),
                    "bytes": stat.st_size if entry.is_file() else 0,
                }
            )
        entries.sort(key=lambda e: (not e["is_dir"], e["path"]))
        return {"root": str(root), "count": len(entries), "entries": entries}

    @registry.register(
        "fs_glob",
        description="Find files matching a glob pattern anywhere in the workspace.",
        capability=Capability.FS_READ,
    )
    def fs_glob(pattern: str, *, limit: int = 200) -> dict[str, Any]:
        root = safe_path(context, ".")
        matches = []
        for entry in root.rglob("*"):
            if len(matches) >= limit:
                break
            if entry.is_file() and fnmatch.fnmatch(entry.name, pattern):
                matches.append(str(entry.relative_to(root)))
        return {"pattern": pattern, "count": len(matches), "matches": sorted(matches)}

    @registry.register(
        "fs_delete",
        description="Delete a file or directory inside the workspace. Requires fingerprint approval.",
        capability=Capability.FS_DELETE,
        confirm="biometric",
    )
    def fs_delete(path: str, *, recursive: bool = False) -> dict[str, Any]:
        target = safe_path(context, path, must_exist=True)
        if target.is_dir():
            if not recursive:
                raise ToolError("refusing to delete a directory without recursive=True")
            shutil.rmtree(target)
        else:
            target.unlink()
        return {"deleted": str(target), "recursive": recursive}

    @registry.register(
        "fs_copy",
        description="Copy a file within the workspace.",
        capability=Capability.FS_WRITE,
    )
    def fs_copy(source: str, destination: str, *, max_write_bytes: int | None = None) -> dict[str, Any]:
        src = safe_path(context, source, must_exist=True)
        cap = MAX_WRITE_BYTES if max_write_bytes is None else max_write_bytes
        if cap and src.stat().st_size > cap:
            raise ToolError(f"refusing to copy {src.stat().st_size} bytes (cap {cap})")
        dst = safe_path(context, destination)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        return {"from": str(src), "to": str(dst), "bytes": dst.stat().st_size}

    @registry.register(
        "fs_info",
        description="Stat a path: size, kind, and modification time.",
        capability=Capability.FS_READ,
    )
    def fs_info(path: str) -> dict[str, Any]:
        target = safe_path(context, path, must_exist=True)
        stat = target.stat()
        return {
            "path": str(target),
            "is_dir": target.is_dir(),
            "bytes": stat.st_size,
            "modified": stat.st_mtime,
            "suffix": target.suffix,
            "is_text": target.suffix.lower() in TEXT_SUFFIXES,
        }

    @registry.register(
        "fs_move",
        description=(
            "Move or rename a file or directory inside the workspace. "
            "Refuses to overwrite an existing destination unless "
            "overwrite=True; a directory destination receives the source "
            "under its own name."
        ),
        capability=Capability.FS_WRITE,
    )
    def fs_move(source: str, destination: str, *, overwrite: bool = False) -> dict[str, Any]:
        src = safe_path(context, source, must_exist=True)
        root = safe_path(context, ".")
        if src == root:
            raise ToolError("refusing to move the workspace root")
        dst = safe_path(context, destination)
        if dst.is_dir():
            # mv semantics: an existing directory destination receives
            # the source under the source's own name.
            dst = dst / src.name
        if dst == src:
            return {
                "from": str(src), "to": str(dst), "moved": False,
                "note": "source and destination are the same path",
            }
        if src.is_dir() and dst.is_relative_to(src):
            raise ToolError(f"cannot move {src} into its own subtree at {dst}")
        overwrote = False
        if dst.exists():
            if not overwrite:
                raise ToolError(
                    f"destination exists: {dst} "
                    "(pass overwrite=True to replace it)"
                )
            overwrote = True
        is_dir = src.is_dir()
        size = _tree_bytes(src)
        dst.parent.mkdir(parents=True, exist_ok=True)
        cross_device = False
        try:
            os.replace(src, dst) if overwrote else os.rename(src, dst)
        except OSError as exc:
            if exc.errno != errno.EXDEV:
                raise ToolError(f"move failed: {exc}") from exc
            # Cross-device: copy, then remove the source.  With
            # overwrite, the old destination goes first — this path
            # is not atomic, and the result says so.
            cross_device = True
            try:
                if overwrote:
                    if dst.is_dir():
                        shutil.rmtree(dst)
                    else:
                        dst.unlink()
                if is_dir:
                    shutil.copytree(src, dst)
                    shutil.rmtree(src)
                else:
                    shutil.copy2(src, dst)
                    src.unlink()
            except OSError as copy_exc:
                raise ToolError(
                    f"cross-device move failed: {copy_exc}"
                ) from copy_exc
        return {
            "from": str(src),
            "to": str(dst),
            "moved": True,
            "is_dir": is_dir,
            "bytes": size,
            "overwrote": overwrote,
            "cross_device": cross_device,
        }

    @registry.register(
        "fs_mkdir",
        description="Create a directory inside the workspace.",
        capability=Capability.FS_WRITE,
    )
    def fs_mkdir(path: str, *, parents: bool = True) -> dict[str, Any]:
        target = safe_path(context, path)
        if target.exists():
            if target.is_dir():
                return {
                    "path": str(target), "created": False,
                    "note": "directory already exists",
                }
            raise ToolError(f"{target} exists and is not a directory")
        try:
            target.mkdir(parents=parents, exist_ok=False)
        except OSError as exc:
            raise ToolError(f"mkdir failed: {exc}") from exc
        return {"path": str(target), "created": True}

    @registry.register(
        "fs_hash",
        description="Hash a workspace file (sha256/sha1/md5), streamed.",
        capability=Capability.FS_READ,
    )
    def fs_hash(path: str, *, algorithm: str = "sha256") -> dict[str, Any]:
        target = safe_path(context, path, must_exist=True)
        if target.is_dir():
            raise ToolError(f"{target} is a directory")
        if algorithm not in HASH_ALGORITHMS:
            raise ValidationError(
                f"unsupported hash algorithm {algorithm!r}; "
                f"use one of {', '.join(HASH_ALGORITHMS)}",
                field="algorithm",
            )
        digest = hashlib.new(algorithm)
        total = 0
        with target.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
                total += len(chunk)
        return {
            "path": str(target),
            "algorithm": algorithm,
            "hexdigest": digest.hexdigest(),
            "bytes": total,
        }

    @registry.register(
        "fs_read_range",
        description=(
            "Read part of a workspace file too big for fs_read: a byte "
            "range (offset/length) or a line range (start_line/"
            "line_count). Reports the file's total size so the caller "
            "can page deliberately."
        ),
        capability=Capability.FS_READ,
    )
    def fs_read_range(path: str, *, offset: int = 0,
                      length: int = DEFAULT_RANGE_BYTES,
                      start_line: int | None = None,
                      line_count: int | None = None,
                      encoding: str = "utf-8") -> dict[str, Any]:
        target = safe_path(context, path, must_exist=True)
        if target.is_dir():
            raise ToolError(f"{target} is a directory")
        total = target.stat().st_size
        if start_line is not None:
            if start_line < 1:
                raise ValidationError("start_line is 1-based", field="start_line")
            wanted = line_count if line_count is not None else 200
            if wanted < 1:
                raise ValidationError("line_count must be positive", field="line_count")
            capped = bool(MAX_RANGE_LINES) and wanted > MAX_RANGE_LINES
            if MAX_RANGE_LINES:
                wanted = min(wanted, MAX_RANGE_LINES)
            picked: list[str] = []
            total_lines = 0
            with target.open("r", encoding=encoding, errors="replace") as handle:
                for number, line in enumerate(handle, start=1):
                    total_lines = number
                    if start_line <= number < start_line + wanted:
                        picked.append(line.rstrip("\n"))
            beyond = start_line > total_lines
            result: dict[str, Any] = {
                "path": str(target),
                "mode": "lines",
                "total_bytes": total,
                "total_lines": total_lines,
                "start_line": start_line,
                "lines_returned": len(picked),
                "line_count_capped": capped,
                "eof": start_line + len(picked) - 1 >= total_lines,
                "content": "\n".join(picked),
            }
            if beyond:
                result["note"] = (
                    f"start_line {start_line} is beyond the end of the "
                    f"file ({total_lines} lines)"
                )
            return result
        if offset < 0:
            raise ValidationError("offset must be >= 0", field="offset")
        if length < 1:
            raise ValidationError("length must be positive", field="length")
        capped = bool(MAX_READ_BYTES) and length > MAX_READ_BYTES
        length = length if not MAX_READ_BYTES else min(length, MAX_READ_BYTES)
        if offset >= total:
            return {
                "path": str(target),
                "mode": "bytes",
                "total_bytes": total,
                "offset": offset,
                "returned_bytes": 0,
                "length_capped": capped,
                "eof": True,
                "next_offset": None,
                "content": "",
                "note": (
                    f"offset {offset} is at or beyond the end of the "
                    f"file ({total} bytes)"
                ),
            }
        with target.open("rb") as handle:
            handle.seek(offset)
            raw = handle.read(length)
        try:
            content = raw.decode(encoding)
            lossy = False
        except UnicodeDecodeError:
            content = raw.decode(encoding, errors="replace")
            lossy = True
        end = offset + len(raw)
        return {
            "path": str(target),
            "mode": "bytes",
            "total_bytes": total,
            "offset": offset,
            "returned_bytes": len(raw),
            "length_capped": capped,
            "eof": end >= total,
            "next_offset": None if end >= total else end,
            "lossy_decode": lossy,
            "content": content,
        }

    @registry.register(
        "fs_search",
        description=(
            "Search file contents under a workspace path (literal or "
            "regex), with line numbers. Binary and oversized files are "
            "skipped and counted; the match cap is stated when hit."
        ),
        capability=Capability.FS_READ,
    )
    def fs_search(pattern: str, *, path: str = ".", glob: str = "*",
                  regex: bool = False, case_sensitive: bool = True,
                  max_matches: int = DEFAULT_SEARCH_MATCHES,
                  max_file_bytes: int = MAX_READ_BYTES) -> dict[str, Any]:
        if not pattern:
            raise ValidationError("pattern must not be empty", field="pattern")
        root = safe_path(context, path, must_exist=True)
        if max_matches < 1:
            raise ValidationError("max_matches must be positive (or huge; no ceiling)", field="max_matches")
        cap = min(max_matches, MAX_SEARCH_MATCHES) if MAX_SEARCH_MATCHES else max_matches
        matcher: Any
        if regex:
            flags = 0 if case_sensitive else re.IGNORECASE
            try:
                compiled = re.compile(pattern, flags)
            except re.error as exc:
                raise ValidationError(f"invalid regex: {exc}", field="pattern") from exc
            matcher = compiled.search
        else:
            needle = pattern if case_sensitive else pattern.lower()
            if case_sensitive:
                matcher = lambda line: needle in line  # noqa: E731
            else:
                matcher = lambda line: needle in line.lower()  # noqa: E731
        if root.is_file():
            candidates = [root]
            display_root = root.parent
        else:
            display_root = root
            candidates = []
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames.sort()
                for name in sorted(filenames):
                    if fnmatch.fnmatch(name, glob):
                        candidates.append(Path(dirpath) / name)
        matches: list[dict[str, Any]] = []
        searched = skipped_binary = skipped_large = skipped_unreadable = 0
        truncated = False
        for candidate in candidates:
            if truncated:
                break
            try:
                if max_file_bytes and candidate.stat().st_size > max_file_bytes:
                    skipped_large += 1
                    continue
                raw = candidate.read_bytes()
            except OSError:
                skipped_unreadable += 1
                continue
            if b"\x00" in raw[:SEARCH_SNIFF_BYTES]:
                skipped_binary += 1
                continue
            searched += 1
            text = raw.decode("utf-8", errors="replace")
            for number, line in enumerate(text.splitlines(), start=1):
                if matcher(line):
                    snippet = line.strip()
                    if len(snippet) > SNIPPET_CHARS:
                        snippet = snippet[:SNIPPET_CHARS] + "…"
                    matches.append({
                        "file": str(candidate.relative_to(display_root)),
                        "line": number,
                        "text": snippet,
                    })
                    if len(matches) >= cap:
                        truncated = True
                        break
        return {
            "pattern": pattern,
            "root": str(root),
            "regex": regex,
            "case_sensitive": case_sensitive,
            "matches": matches,
            "count": len(matches),
            "truncated": truncated,
            "cap": cap,
            "files_searched": searched,
            "files_skipped_binary": skipped_binary,
            "files_skipped_large": skipped_large,
            "files_skipped_unreadable": skipped_unreadable,
        }


# ── Wave 152: filesystem parity composition ─────────────────────────
# One composed query over the filesystem organ exactly: the same
# registered fs_* closures the brain drives, captured from register()
# (games precedent) bound to the caller's context — no second fs
# layer, no divergent copy of the logic. safe_path containment stays
# exactly as the organ has it: owner-sovereignty/anti-hijack, so a
# prompt-injected surface cannot read outside the workspace.
# Validation runs before any filesystem touch. fs_delete's biometric
# confirm gate is never bypassed: action=delete is an honest refusal
# naming the gate, and deletes nothing. No moral/artificial limits:
# the organ caps keep their 0 = unlimited defaults, page size is the
# caller's, overwrite/append are the owner's flags.

FILESYSTEM_QUERY_ACTIONS = (
    "status", "home", "actions", "list", "glob", "info", "read",
    "read_range", "hash", "search",
    "write", "mkdir", "copy", "move", "delete",
)
_FQ_READS = ("status", "home", "actions", "list", "glob", "info",
             "read", "read_range", "hash", "search")
_FQ_WRITES = ("write", "mkdir", "copy", "move")
#: Content-bearing actions: POST-only at the endpoint so file
#: content never rides a query string (delete included: it is
#: refused there too, naming the confirm gate).
_FQ_POST_ONLY = ("read", "read_range") + _FQ_WRITES + ("delete",)
_FQ_SOURCE = ("filesystem organ (registered fs_* tools over "
              "safe_path workspace containment; local filesystem)")
_FQ_CATALOGUE = (
    {"name": "status", "action": "status",
     "does": "workspace census (files/dirs/bytes) + paged "
             "top-level entries"},
    {"name": "list", "action": "list",
     "does": "paged directory entries, pattern/recursive filters"},
    {"name": "glob", "action": "glob",
     "does": "paged files matching a name pattern anywhere in "
             "the workspace"},
    {"name": "info", "action": "info",
     "does": "stat one path: kind, bytes, modified, is_text"},
    {"name": "read", "action": "read",
     "does": "read a text file whole (POST: content never rides "
             "a query string)"},
    {"name": "read_range", "action": "read_range",
     "does": "read a byte or line window of a big file (POST)"},
    {"name": "hash", "action": "hash",
     "does": "streamed file hash: " + "|".join(HASH_ALGORITHMS)},
    {"name": "search", "action": "search",
     "does": "paged content search, literal or regex, with line "
             "numbers; binary/oversized skips counted"},
    {"name": "write", "action": "write",
     "does": "write/append text, parents created (POST)"},
    {"name": "mkdir", "action": "mkdir",
     "does": "create a directory (POST)"},
    {"name": "copy", "action": "copy",
     "does": "copy a file within the workspace (POST)"},
    {"name": "move", "action": "move",
     "does": "move/rename, refuses to clobber without "
             "overwrite=True (POST)"},
    {"name": "delete", "action": "delete",
     "does": "never here: fs_delete requires biometric "
             "confirmation; this query refuses and names the gate"},
)


def _fq_err(msg, kind="bad_input", action="", **extra):
    return {"ok": False, "action": action, "error": msg,
            "error_kind": kind, "source": _FQ_SOURCE, **extra}


def _fq_page(rows, limit, offset):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows),
                  "total_is_floor": False}


def _fq_organ(context):
    """The registered fs_* tools themselves, captured from
    register() bound to this context — one real implementation."""
    captured: dict[str, Any] = {}

    class _Capture:
        def __init__(self):
            self.context = context

        def register(self, name: str, **_kw: Any):
            def deco(fn: Any) -> Any:
                captured[name] = fn
                return fn
            return deco

    register(_Capture())
    return captured


def _fq_root_label(context):
    """Workspace root as a string, no filesystem touch (home and
    validation errors must not create or stat anything)."""
    settings = getattr(context, "settings", None) \
        if context is not None else None
    if settings is not None:
        return str(Path(settings.workspace_dir).expanduser())
    return str(Path.cwd() / "workspace")


def filesystem_query(action="status", *, limit=20, offset=0,
                     path="", source="", destination="",
                     pattern="", glob="*", content=None,
                     algorithm="sha256", recursive=False,
                     append=False, overwrite=False, parents=True,
                     regex=False, case_sensitive=True,
                     encoding="utf-8", byte_offset=0,
                     length=DEFAULT_RANGE_BYTES, start_line=None,
                     line_count=None, max_bytes=None,
                     max_write_bytes=None, context=None):
    """Composed surface over the filesystem organ exactly;
    validation before any filesystem touch, no second fs layer.
    ``context`` carries settings.workspace_dir exactly as the
    organ reads it. Writes and content reads are the endpoint's
    POST-only set; delete is refused here, always, naming the
    biometric confirm gate it will not bypass."""
    import codecs
    import sys

    action = str(action or "status").strip().lower()
    if action not in FILESYSTEM_QUERY_ACTIONS:
        return _fq_err(
            f"unknown filesystem action {action!r} — one of "
            f"{', '.join(FILESYSTEM_QUERY_ACTIONS)}", action=action)
    for field, v in (("limit", limit), ("offset", offset),
                     ("byte_offset", byte_offset),
                     ("length", length)):
        if isinstance(v, bool) or not isinstance(v, int):
            return _fq_err(f"{field} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _fq_err("limit must be >= 1, offset >= 0",
                       action=action)
    if byte_offset < 0:
        return _fq_err("byte_offset must be >= 0", action=action)
    if length < 1:
        return _fq_err("length must be positive", action=action)
    for field, v in (("start_line", start_line),
                     ("line_count", line_count),
                     ("max_bytes", max_bytes),
                     ("max_write_bytes", max_write_bytes)):
        if v is not None and (isinstance(v, bool)
                              or not isinstance(v, int)):
            return _fq_err(f"{field} must be an integer",
                           action=action)
    if start_line is not None and start_line < 1:
        return _fq_err("start_line is 1-based", action=action)
    if line_count is not None and line_count < 1:
        return _fq_err("line_count must be positive", action=action)
    if max_bytes is not None and max_bytes < 0:
        return _fq_err("max_bytes must be >= 0 (0 = unlimited)",
                       action=action)
    if max_write_bytes is not None and max_write_bytes < 0:
        return _fq_err(
            "max_write_bytes must be >= 0 (0 = unlimited)",
            action=action)
    for field, v in (("recursive", recursive), ("append", append),
                     ("overwrite", overwrite), ("parents", parents),
                     ("regex", regex),
                     ("case_sensitive", case_sensitive)):
        if not isinstance(v, bool):
            return _fq_err(f"{field} must be a boolean",
                           action=action)
    for field, v in (("path", path), ("source", source),
                     ("destination", destination),
                     ("pattern", pattern), ("glob", glob),
                     ("algorithm", algorithm),
                     ("encoding", encoding)):
        if not isinstance(v, str):
            return _fq_err(f"{field} must be a string",
                           action=action)
    if content is not None and not isinstance(content, str):
        return _fq_err("content must be a string", action=action)
    algo = algorithm.strip().lower() or "sha256"
    if algo not in HASH_ALGORITHMS:
        return _fq_err(
            f"unsupported hash algorithm {algorithm!r}; use one "
            f"of {', '.join(HASH_ALGORITHMS)}", action=action)
    try:
        codecs.lookup(encoding or "utf-8")
    except (LookupError, TypeError):
        return _fq_err(f"unknown encoding {encoding!r}",
                       action=action)
    # Exact organ inputs: filenames/patterns may carry spaces,
    # so nothing is trimmed here.
    path_v, source_v = path, source
    dest_v, pattern_v = destination, pattern
    if action in ("info", "read", "read_range", "hash", "write",
                  "mkdir", "delete") and not path_v:
        return _fq_err(f"{action} needs a path", action=action)
    if action in ("copy", "move") and (not source_v or not dest_v):
        return _fq_err(f"{action} needs a source and a destination",
                       action=action)
    if action in ("glob", "search") and not pattern_v:
        return _fq_err(f"{action} needs a pattern", action=action)
    if action == "write" and content is None:
        return _fq_err("write needs content (empty string writes "
                       "an empty file)", action=action)
    if action == "search" and regex:
        try:
            re.compile(pattern_v)
        except re.error as exc:
            return _fq_err(f"invalid regex: {exc}", action=action)
    base = {"ok": True, "action": action, "source": _FQ_SOURCE,
            "workspace": _fq_root_label(context),
            "write": action in _FQ_WRITES}
    if action in ("home", "actions"):
        rows = [dict(r) for r in _FQ_CATALOGUE]
        page, meta = _fq_page(rows, limit, offset)
        return {**base, "catalogue": page, **meta,
                "actions": list(FILESYSTEM_QUERY_ACTIONS),
                "reads": list(_FQ_READS),
                "writes": list(_FQ_WRITES),
                "post_only": list(_FQ_POST_ONLY),
                "hash_algorithms": list(HASH_ALGORITHMS),
                "caps": {"max_read_bytes": MAX_READ_BYTES,
                         "max_write_bytes": MAX_WRITE_BYTES,
                         "max_range_lines": MAX_RANGE_LINES,
                         "max_search_matches": MAX_SEARCH_MATCHES,
                         "note": "0 = unlimited"},
                "delete_gate": "fs_delete requires biometric "
                               "confirmation; filesystem_query "
                               "never bypasses it"}
    if action == "delete":
        # The confirm gate is the organ's owner-sovereignty check;
        # this surface has no fingerprint, so it refuses honestly
        # and touches nothing — the file survives.
        return _fq_err(
            "delete requires biometric confirmation "
            "(fs_delete confirm='biometric'); filesystem_query "
            "never bypasses that gate — nothing was deleted",
            kind="refused", action=action,
            workspace=base["workspace"], confirm="biometric",
            deleted=False)
    try:
        organ = _fq_organ(context)
        # Resolved root, organ-created exactly as any fs_* call
        # would; "." can never escape containment.
        base["workspace"] = str(safe_path(context, "."))
        if action == "status":
            # Exact census: the organ's own recursive list with
            # no caller cap (0-limit semantics are the organ's;
            # a huge limit is simply "all of it").
            tree = organ["fs_list"](".", pattern="*",
                                    recursive=True,
                                    limit=sys.maxsize)
            entries = tree["entries"]
            files = [e for e in entries if not e["is_dir"]]
            top = organ["fs_list"](".", pattern="*",
                                   limit=sys.maxsize)
            page, meta = _fq_page(top["entries"], limit, offset)
            return {**base, "root": tree["root"],
                    "files": len(files),
                    "dirs": len(entries) - len(files),
                    "bytes": sum(e["bytes"] for e in files),
                    "entries": page, **meta}
        if action == "list":
            out = organ["fs_list"](
                path_v or ".", pattern=pattern_v or "*",
                recursive=recursive, limit=sys.maxsize)
            page, meta = _fq_page(out["entries"], limit, offset)
            return {**base, "root": out["root"],
                    "entries": page, **meta}
        if action == "glob":
            out = organ["fs_glob"](pattern_v, limit=sys.maxsize)
            page, meta = _fq_page(out["matches"], limit, offset)
            return {**base, "pattern": out["pattern"],
                    "matches": page, **meta}
        if action == "info":
            return {**base, **organ["fs_info"](path_v)}
        if action == "read":
            return {**base, **organ["fs_read"](
                path_v, encoding=encoding or "utf-8",
                max_bytes=max_bytes)}
        if action == "read_range":
            return {**base, **organ["fs_read_range"](
                path_v, offset=byte_offset, length=length,
                start_line=start_line, line_count=line_count,
                encoding=encoding or "utf-8")}
        if action == "hash":
            return {**base, **organ["fs_hash"](path_v,
                                               algorithm=algo)}
        if action == "search":
            # Probe one past the page; the organ's own env cap
            # (0 = unlimited) may cut the probe short, and then
            # the total is honestly a floor.
            probe = offset + limit + 1
            out = organ["fs_search"](
                pattern_v, path=path_v or ".", glob=glob or "*",
                regex=regex, case_sensitive=case_sensitive,
                max_matches=probe)
            rows = out["matches"]
            page = rows[offset:offset + limit]
            floor = bool(out["truncated"]
                         and len(rows) < probe)
            return {**base, "pattern": out["pattern"],
                    "root": out["root"], "regex": out["regex"],
                    "case_sensitive": out["case_sensitive"],
                    "matches": page, "count": len(page),
                    "total": len(rows),
                    "has_more": len(rows) > offset + limit
                    or floor,
                    "total_is_floor": floor,
                    "truncated": out["truncated"],
                    "cap": out["cap"],
                    "files_searched": out["files_searched"],
                    "files_skipped_binary":
                        out["files_skipped_binary"],
                    "files_skipped_large":
                        out["files_skipped_large"],
                    "files_skipped_unreadable":
                        out["files_skipped_unreadable"]}
        if action == "write":
            return {**base, **organ["fs_write"](
                path_v, content, append=append,
                encoding=encoding or "utf-8",
                max_write_bytes=max_write_bytes)}
        if action == "mkdir":
            return {**base, **organ["fs_mkdir"](path_v,
                                                parents=parents)}
        if action == "copy":
            return {**base, **organ["fs_copy"](
                source_v, dest_v,
                max_write_bytes=max_write_bytes)}
        if action == "move":
            return {**base, **organ["fs_move"](
                source_v, dest_v, overwrite=overwrite)}
    except NotFound as exc:
        return _fq_err(str(exc), kind="not_found", action=action,
                       workspace=base["workspace"])
    except ValidationError as exc:
        msg = str(exc)
        kind = "refused" if ("escapes the workspace" in msg
                             or "is a symlink" in msg) \
            else "bad_input"
        return _fq_err(msg, kind=kind, action=action,
                       workspace=base["workspace"])
    except ToolError as exc:
        msg = str(exc)
        if ("destination exists" in msg or "refusing" in msg
                or "cannot move" in msg
                or "exists and is not a directory" in msg
                or "over the" in msg):
            kind = "refused"
        elif "is a directory" in msg \
                or "is not a directory" in msg:
            kind = "bad_input"
        else:
            kind = "upstream"
        return _fq_err(msg, kind=kind, action=action,
                       workspace=base["workspace"])
    except OSError as exc:
        kind = "unavailable" if exc.errno in (
            errno.EACCES, errno.EROFS, errno.ENOSPC,
            errno.EPERM) else "upstream"
        return _fq_err(f"{type(exc).__name__}: {exc}", kind=kind,
                       action=action,
                       workspace=base["workspace"])
    except Exception as exc:  # noqa: BLE001 — honest upstream
        return _fq_err(f"{type(exc).__name__}: {exc}",
                       kind="upstream", action=action,
                       workspace=base["workspace"])
    return _fq_err(f"unhandled filesystem action {action!r}",
                   kind="upstream", action=action)


def format_filesystem_query(out):
    """Plain-words rendering for TG/WA parity — names only what
    the query actually returned, workspace always carried."""
    if not out.get("ok"):
        return f"Files: {out.get('error') or 'failed'}"
    action = out.get("action")
    workspace = out.get("workspace") or ""
    if action in ("home", "actions"):
        lines = [f"Files — workspace {workspace}:"]
        lines += [f"• {row['name']}: {row['does']}"
                  for row in out.get("catalogue") or []]
        if out.get("has_more"):
            lines.append("… more — ask for the next page")
        return "\n".join(lines)
    if action == "status":
        lines = [f"Workspace {workspace}: {out.get('files', 0)} "
                 f"file(s), {out.get('dirs', 0)} folder(s), "
                 f"{out.get('bytes', 0)} bytes."]
        lines += [f"• {e['path']}"
                  + ("/" if e.get("is_dir")
                     else f" ({e.get('bytes', 0)} bytes)")
                  for e in out.get("entries") or []]
        if out.get("has_more"):
            lines.append("… more — ask for the next page")
        return "\n".join(lines)
    if action == "list":
        rows = out.get("entries") or []
        if not rows:
            return f"Nothing in {out.get('root') or workspace}."
        lines = [f"• {e['path']}"
                  + ("/" if e.get("is_dir")
                     else f" ({e.get('bytes', 0)} bytes)")
                  for e in rows]
        if out.get("has_more"):
            lines.append("… more — ask for the next page")
        return "\n".join(lines)
    if action == "glob":
        rows = out.get("matches") or []
        if not rows:
            return f"No files match {out.get('pattern')!r}."
        lines = [f"• {m}" for m in rows]
        if out.get("has_more"):
            lines.append("… more — ask for the next page")
        return "\n".join(lines)
    if action == "search":
        rows = out.get("matches") or []
        if not rows:
            return (f"No matches for {out.get('pattern')!r} "
                    f"({out.get('files_searched', 0)} file(s) "
                    "searched).")
        lines = [f"• {m['file']}:{m['line']} {m['text']}"
                 for m in rows]
        if out.get("has_more"):
            lines.append("… more — ask for the next page")
        return "\n".join(lines)
    if action == "info":
        kind = "folder" if out.get("is_dir") else "file"
        return (f"{out.get('path')}: {kind}, "
                f"{out.get('bytes', 0)} bytes.")
    if action in ("read", "read_range"):
        content = out.get("content") or ""
        head = (f"{out.get('path')} "
                f"({out.get('bytes', out.get('total_bytes', 0))} "
                "bytes):")
        return head + ("\n" + content if content else " (empty)")
    if action == "hash":
        return (f"{out.get('path')}: {out.get('algorithm')} "
                f"{out.get('hexdigest')} "
                f"({out.get('bytes', 0)} bytes).")
    if action == "write":
        verb = "Appended to" if out.get("appended") else "Wrote"
        return f"{verb} {out.get('path')} ({out.get('bytes', 0)} bytes)."
    if action == "mkdir":
        if out.get("created"):
            return f"Created folder {out.get('path')}."
        return f"Folder already there: {out.get('path')}."
    if action == "copy":
        return (f"Copied {out.get('from')} to {out.get('to')} "
                f"({out.get('bytes', 0)} bytes).")
    if action == "move":
        if not out.get("moved"):
            return out.get("note") or "Nothing moved."
        return f"Moved {out.get('from')} to {out.get('to')}."
    return "Files done."
