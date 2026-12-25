"""Zip / unzip archives plus send wiring for the social chats.

This module is the chat send-fusion surface; the archive ENGINE is the
Archivist (:mod:`nomorals.archives`) — the same organ behind the
``archive`` brain tool and the ``/zip`` command (WS1-P1 unification).
The callables here keep their long-standing signatures and result
shapes, but create/extract ride the Archivist underneath, so there is
exactly ONE archive semantics in the system:

* ``zip_create`` — zip a file set or whole directory into
  ``workspace/archives/<name>.zip`` (deflate, max compression; member
  names workspace-relative, as they have always been here).
* ``zip_extract`` — unzip an archive back into the workspace on the
  Archivist's skip-and-report semantics: an entry whose name would
  escape the destination (``../`` / absolute / backslash traversal)
  is SKIPPED and named in the result's ``skipped`` list — never
  silently, and the good entries still land. The whole archive is
  refused only when nothing in it could be extracted, or when a
  zip-bomb shape trips a cap: entry count / declared total size are
  pre-flighted (``NM_ARCHIVE_MAX_EXTRACT_MB`` /
  ``NM_ARCHIVE_MAX_EXTRACT_FILES`` — both default 0 = unlimited, and
  both registered caps; set e.g. ``NM_ARCHIVE_MAX_EXTRACT_FILES=10000``
  and ``NM_ARCHIVE_MAX_EXTRACT_MB=2048`` to opt back into the old
  protective bounds) and the byte budget is enforced live while
  streaming, since zip header sizes can be lies. The ``0`` default is
  deliberate (slice 21): the Archivist engine underneath already
  treats 0 as unlimited at every enforcement point (``if max_files
  and ...`` / ``if max_bytes and ...``), and this module's own
  comment always said 0 = unlimited — the preflight here was the
  sole outlier, refusing every non-empty archive at the default
  because its guards lacked the ``> 0`` check. Zip-slip protection
  (unsafe entries skipped and reported) is independent of the caps
  and is unaffected by 0.
  Entries stream in chunks, never read() whole into memory. Because
  the engine identifies by magic bytes, a ``.zip`` path holding a
  tarball now extracts as what it really is.
* ``zip_send`` — zip then send the archive to a chat in one call
  (``zip → send`` works from a single chat command).
* ``unzip_send`` — extract an archive, then send each resulting file to a
  chat (up to ``max_files`` per call; the rest is reported, not silently
  dropped; extraction-skipped entries are reported too, under
  ``unsafe_skipped``).

All paths are sandboxed to the workspace via :func:`filesystem.safe_path`;
sending reuses :func:`filesend.send_file` — the same live-gateway path the
rest of the bot uses, with its auto-compression for large files.
"""

from __future__ import annotations

import time
import zipfile
from pathlib import Path
from typing import Any

from ..core.errors import ToolError
from ..core.limits import register_cap, take
from ..core.logging_setup import get_logger
from ..core.policy import Capability
from .filesystem import safe_path

_log = get_logger(__name__)

__all__ = [
    "zip_create",
    "zip_extract",
    "zip_send",
    "unzip_send",
    "archive_query",
    "format_archive_query",
    "ARCHIVE_QUERY_ACTIONS",
    "register",
]

#: refuse to extract archives whose total uncompressed size exceeds this
#: (env-overridable; also enforced live while writing, since the declared
#: per-entry sizes in a zip header can be lies). 0 = unlimited (the
#: default): set NM_ARCHIVE_MAX_EXTRACT_MB=2048 to opt back into the
#: old protective 2 GiB bound. Registered cap (slice 21); the module
#: constant stays monkeypatchable for tests.
MAX_EXTRACT_BYTES = (
    register_cap(
        "NM_ARCHIVE_MAX_EXTRACT_MB",
        0,
        area="archive",
        what="most uncompressed bytes one archive extraction may land (0 = unlimited)",
    )
    * 1024
    * 1024
)
#: refuse archives with more entries than this (zip-bomb guard).
#: 0 = unlimited (the default): set NM_ARCHIVE_MAX_EXTRACT_FILES=10000
#: to opt back into the old protective bound. Registered cap (slice 21).
MAX_EXTRACT_FILES = register_cap(
    "NM_ARCHIVE_MAX_EXTRACT_FILES",
    0,
    area="archive",
    what="most entries one archive extraction may land (0 = unlimited)",
)
#: how many extracted files one unzip_send call will forward.
#: Registered cap (slice 27); 0 = forward every extracted file.
DEFAULT_MAX_SEND_FILES = register_cap(
    "NM_TOOLS_ARCHIVE_MAX_SEND_FILES",
    10,
    area="tools",
    what="most extracted files one unzip_send call forwards (0 = unlimited)",
)


def _workspace_root(context: Any) -> Path:
    settings = getattr(context, "settings", None)
    root = Path(getattr(settings, "workspace_dir", "") or "workspace")
    return root.resolve()


def _collect_sources(context: Any, sources: list[str]) -> list[Path]:
    """Resolve ``sources`` inside the workspace; expand directories."""
    if not sources:
        raise ToolError("zip: needs at least one source path")
    resolved: list[Path] = []
    seen: set[Path] = set()
    for raw in sources:
        target = safe_path(context, raw, must_exist=True)
        if target.is_dir():
            for entry in sorted(target.rglob("*")):
                if entry.is_file() and entry not in seen:
                    seen.add(entry)
                    resolved.append(entry)
        elif target.is_file():
            if target not in seen:
                seen.add(target)
                resolved.append(target)
        else:
            raise ToolError(f"zip: cannot zip {raw!r}: not a file or directory")
    if not resolved:
        raise ToolError("zip: found no files to zip")
    return resolved


def zip_create(context: Any, sources: list[str], *, name: str = "") -> dict[str, Any]:
    """Zip ``sources`` (workspace paths; directories included recursively).

    Returns the archive path, file count, and sizes. Fail-fast: an empty
    source list or a missing path raises instead of producing an empty zip.
    The bytes are written by the Archivist (the one archive engine);
    member names stay workspace-relative, as this surface has always
    produced, via the engine's ``arc_base``.
    """
    from ..archives import Archivist
    from ..core.text import slugify

    started = time.perf_counter()
    files = _collect_sources(context, sources)
    root = _workspace_root(context)
    slug = (slugify(name or "archive", limit=60, keep_case=True, extra="._-",
                    strip="-.") or f"archive-{int(time.time())}")
    if not slug.endswith(".zip"):
        slug += ".zip"
    archive: Path = safe_path(context, f"archives/{slug}")
    archive.parent.mkdir(parents=True, exist_ok=True)
    info = Archivist(context).create(
        [str(f) for f in files], str(archive), fmt="zip",
        arc_base=str(root))
    total_in = int(info.get("total_bytes") or 0)
    total_out = int(info.get("compressed_bytes") or archive.stat().st_size)
    _log.info("zip created: %s (%d files, %d → %d bytes)",
              archive, len(files), total_in, total_out)
    return {
        "path": str(archive),
        "files": len(files),
        "input_bytes": total_in,
        "archive_bytes": total_out,
        "ratio": round(total_out / total_in, 3) if total_in else 1.0,
        "seconds": round(time.perf_counter() - started, 2),
    }


def _preflight_bomb_shapes(archive: Path) -> None:
    """Refuse zip-bomb SHAPES before anything is written.

    Only the cost shape is pre-flighted — entry count and the DECLARED
    total uncompressed size against this module's caps. Entry SAFETY
    is not decided here: that is the Archivist's per-entry
    skip-and-report, applied while streaming (the live byte budget
    still guards against headers that lie about their sizes).
    """
    if not zipfile.is_zipfile(archive):
        raise ToolError(f"unzip: {archive.name} is not a zip archive")
    with zipfile.ZipFile(archive, "r") as zf:
        infos = zf.infolist()
    # 0 = unlimited (slice 21): without the ``> 0`` check the default
    # refused every archive with >= 1 entry / >= 1 byte.
    if MAX_EXTRACT_FILES > 0 and len(infos) > MAX_EXTRACT_FILES:
        raise ToolError(
            f"unzip: archive has {len(infos)} entries — over the "
            f"{MAX_EXTRACT_FILES} file cap (zip-bomb guard); refusing to extract")
    total = sum(info.file_size for info in infos)
    if MAX_EXTRACT_BYTES > 0 and total > MAX_EXTRACT_BYTES:
        raise ToolError(
            f"unzip: archive would extract {total} bytes — over the "
            f"{MAX_EXTRACT_BYTES}-byte cap (zip-bomb guard); refusing to extract")


def zip_extract(context: Any, archive: str, *, destination: str = "") -> dict[str, Any]:
    """Extract an archive inside the workspace, on the Archivist's
    skip-and-report semantics.

    Unsafe entries are skipped and named in the result's ``skipped``
    list (with ``skipped_count``); the good entries still land. The
    whole archive is refused only when nothing in it could be
    extracted, or a zip-bomb cap trips. Returns the destination, file
    count, and the extracted relative paths (capped at 200 in the
    report — the count is always exact).
    """
    from ..archives import Archivist, detect_format

    started = time.perf_counter()
    src = safe_path(context, archive, must_exist=True)
    if src.is_dir():
        raise ToolError(f"unzip: {archive!r} is a directory, not a zip archive")
    if detect_format(src) == "zip":
        _preflight_bomb_shapes(src)

    dest_name = destination or f"extracted/{src.stem}"
    try:
        result = Archivist(context).extract(
            str(src), dest=dest_name,
            max_files=MAX_EXTRACT_FILES, max_bytes=MAX_EXTRACT_BYTES)
    except ToolError as exc:
        msg = str(exc)
        raise ToolError(msg if msg.startswith("unzip")
                        else f"unzip: {msg}") from exc
    skipped = list(result.get("skipped") or [])
    skipped_count = int(result.get("skipped_count", len(skipped)))
    extracted = int(result.get("extracted") or 0)
    if extracted == 0 and skipped_count:
        details = list(result.get("skipped_details") or [])
        if details and not any(
                "traversal" in str(d.get("reason", ""))
                for d in details):
            # The skips were not unsafe paths — name the real
            # reasons (corrupt entries, unwritable names, …)
            # instead of calling everything a zip-slip.
            shown = "; ".join(
                f"{d.get('name')!r}: {d.get('reason')}"
                for d in details[:3])
            raise ToolError(
                f"unzip: refusing {src.name}: nothing could be "
                f"extracted ({skipped_count} skipped: {shown})")
        shown = ", ".join(repr(s) for s in skipped[:5])
        raise ToolError(
            f"unzip: refusing {src.name}: every file entry was a "
            f"zip-slip / unsafe path ({skipped_count} skipped: {shown}); "
            "nothing could be extracted")
    files = list(result.get("files") or [])
    dest_dir = Path(result.get("dest") or safe_path(context, dest_name))
    _log.info("zip extracted: %s → %s (%d files, %d skipped)",
              src.name, dest_dir, extracted, skipped_count)
    return {
        "archive": str(src),
        "destination": str(dest_dir),
        "files": extracted,
        "paths": files,
        "truncated": extracted > len(files),
        "skipped": skipped,
        "skipped_count": skipped_count,
        "format": result.get("format", ""),
        "seconds": round(time.perf_counter() - started, 2),
    }


def zip_send(
    context: Any,
    sources: list[str],
    platform: str,
    chat_id: str,
    *,
    name: str = "",
    caption: str = "",
) -> dict[str, Any]:
    """Zip ``sources`` then send the archive to a chat — one call, one flow."""
    from .filesend import send_file

    if not (platform or "").strip():
        raise ToolError("zip: send needs a platform (telegram | whatsapp | …)")
    if not (chat_id or "").strip():
        raise ToolError("zip: send needs a chat_id")
    created = zip_create(context, sources, name=name)
    try:
        sent = send_file(context, platform, chat_id, created["path"],
                         caption=caption or f"🗜 {Path(created['path']).name}")
    except Exception as exc:  # noqa: BLE001
        raise ToolError(f"zip_send: archive created but send failed: {exc}") from exc
    if not getattr(sent, "get", lambda k, d=None: None)("sent", False) \
            and isinstance(sent, dict) and sent.get("sent") is False:
        raise ToolError(f"zip_send: archive created but send reported failure: {sent}")
    out = dict(created)
    out.update(sent if isinstance(sent, dict) else {})
    out["ok"] = True
    return out


def unzip_send(
    context: Any,
    archive: str,
    platform: str,
    chat_id: str,
    *,
    destination: str = "",
    max_files: int = DEFAULT_MAX_SEND_FILES,
    caption_prefix: str = "",
) -> dict[str, Any]:
    """Extract an archive, then send each resulting file to a chat.

    Sends up to ``max_files`` files; anything beyond that is listed under
    ``skipped`` with the reason — never silently dropped. Entries the
    extractor skipped as unsafe are reported under ``unsafe_skipped``.
    """
    from .filesend import send_file

    if not (platform or "").strip():
        raise ToolError("unzip: send needs a platform (telegram | whatsapp | …)")
    if not (chat_id or "").strip():
        raise ToolError("unzip: send needs a chat_id")
    if max_files < 0:
        raise ToolError("unzip: max_files must be ≥ 0 (0 = send every file)")
    extracted = zip_extract(context, archive, destination=destination)
    dest_dir = Path(extracted["destination"])
    files = sorted(p for p in dest_dir.rglob("*") if p.is_file())
    # Slice 27: take() honours 0 = all; ``files[max_files:]`` would
    # list EVERYTHING as skipped at 0, so skipped is the remainder
    # after what was actually taken.
    to_send = take(files, max_files)
    skipped = [str(p.relative_to(dest_dir)) for p in files[len(to_send):]]

    sent: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    for path in to_send:
        rel = str(path.relative_to(dest_dir))
        try:
            result = send_file(
                context, platform, chat_id, str(path),
                caption=f"{caption_prefix}{rel}" if caption_prefix else rel)
            sent.append({"path": rel, "message_id": result.get("message_id", ""),
                         "bytes": result.get("bytes", 0)})
        except Exception as exc:  # noqa: BLE001 - one bad file must not sink the rest
            failed.append({"path": rel, "error": str(exc)})
    report = {
        "ok": not failed and bool(sent),
        "archive": extracted["archive"],
        "destination": extracted["destination"],
        "extracted_files": extracted["files"],
        "unsafe_skipped": extracted.get("skipped", []),
        "unsafe_skipped_count": extracted.get("skipped_count", 0),
        "sent": sent,
        "failed": failed,
        "skipped": skipped,
        "skipped_reason": (
            f"over the per-call max_files={max_files} cap" if skipped else ""),
    }
    if failed and not sent:
        raise ToolError(
            f"unzip_send: extracted {extracted['files']} files but every send "
            f"failed: {failed[0]['error']}")
    return report


# ── composed query surface (wave 121) ─────────────────────────────────────
# One parity organ over the Archivist engine + this module's legacy
# zip shapes, composed the way waves 83-120 composed the other
# departments: no-network/no-store ``status``/``home`` naming the
# actions, paged ``formats`` catalogue and paged ``list`` entries
# (inspect an archive from the phone WITHOUT extracting it),
# ``inspect`` by magic bytes (a renamed tarball reports as what it
# really is), and ``create``/``extract``/``compress``/``append``/
# ``remove`` delegated to the one engine — extract keeps the legacy
# zip_extract shape incl. skip-and-report. Honest error kinds:
# ``bad_input`` (unknown action, bad paging, missing path/sources,
# unsupported format, not-an-archive, wrong/missing password — all
# named before or instead of fake work) vs ``not_found`` (workspace
# path absent) vs ``unavailable`` (7z/rar binary absent, named,
# never a fake listing). Provenance preserved: real format,
# filename encoding, encrypted flag, engine source. A supplied
# password is passed to the engine only — never echoed, logged, or
# persisted here.

ARCHIVE_QUERY_ACTIONS = (
    "status", "home", "formats", "inspect", "list",
    "create", "extract", "compress", "append", "remove",
)
_ARCHIVE_SOURCE = ("Archivist engine (nomorals.archives) + "
                   "tools.archive legacy zip shapes; local, "
                   "no network")
#: (format, kind, create, append/remove, engine note) — the honest
#: capability table the engine itself implements: stdlib formats
#: always; 7z/rar ride external binaries when installed.
_ARCHIVE_FORMATS = (
    ("zip", "container", True, True, "stdlib; AES-256 create via 7z"),
    ("tar", "container", True, True, "stdlib"),
    ("tar.gz", "container", True, True, "stdlib"),
    ("tar.bz2", "container", True, True, "stdlib"),
    ("tar.xz", "container", True, True, "stdlib"),
    ("gzip", "single-file", False, False, "stdlib; compress -> .gz"),
    ("bzip2", "single-file", False, False, "stdlib; compress -> .bz2"),
    ("xz", "single-file", False, False, "stdlib; compress -> .xz"),
    ("7z", "container", False, False, "external 7z binary when installed"),
    ("rar", "container", False, False,
     "external unrar/unar binary when installed"),
)
_CREATE_FORMATS = ("zip", "tar", "tar.gz", "tar.bz2", "tar.xz")
_COMPRESS_FORMATS = ("gz", "bz2", "xz")


def _aq_err(message: str, kind: str = "bad_input") -> dict[str, Any]:
    return {"ok": False, "error": message, "error_kind": kind,
            "source": _ARCHIVE_SOURCE}


def _aq_int(name: str, value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be an integer, got {value!r}")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be an integer") from None


def _aq_page(rows: list, limit: int, offset: int) -> tuple[list, dict]:
    total = len(rows)
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": total,
                  "has_more": offset + len(page) < total,
                  "limit": limit, "offset": offset}


def _aq_format_rows() -> list[dict[str, Any]]:
    import shutil

    engines = {"7z": bool(shutil.which("7z") or shutil.which("7za")
                          or shutil.which("7zr")),
               "rar": bool(shutil.which("unrar")
                           or shutil.which("unar"))}
    rows = []
    for fmt, kind, create, mutate, note in _ARCHIVE_FORMATS:
        row = {"format": fmt, "kind": kind, "create": create,
               "inspect": True, "list": True, "extract": True,
               "append": mutate, "remove": mutate, "engine": note}
        if fmt in engines:
            row["engine_installed"] = engines[fmt]
        rows.append(row)
    return rows


def _aq_str_list(name: str, value: Any) -> list[str]:
    if isinstance(value, str):
        value = [part.strip() for part in value.split(",")
                 if part.strip()]
    if not isinstance(value, (list, tuple)) or not value:
        raise ValueError(f"{name} needs at least one entry")
    out = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"{name} entries must be non-empty strings")
        out.append(item.strip())
    return out


def _aq_map_error(exc: Exception) -> dict[str, Any]:
    from ..core.errors import NotFound, ValidationError

    msg = str(exc) or exc.__class__.__name__
    if isinstance(exc, NotFound):
        return _aq_err(msg, kind="not_found")
    if isinstance(exc, ValidationError):
        return _aq_err(msg)
    low = msg.lower()
    if ("needs the 7z" in low or "needs 7z" in low
            or "needs unrar" in low
            or "installed to inspect" in low):
        return _aq_err(msg, kind="unavailable")
    return _aq_err(msg)


def archive_query(action: str = "status", *, path: str = "",
                  sources: Any = None, name: str = "",
                  destination: str = "", format: str = "",
                  members: Any = None, password: str | None = None,
                  limit: Any = 20, offset: Any = 0,
                  context: Any = None,
                  archivist_fn: Any = None) -> dict[str, Any]:
    """Compose the archive organ. ``archivist_fn`` injectable for
    tests (callable(context) -> Archivist-shaped object); the real
    engine is the default. ``context`` carries the workspace
    (``settings.workspace_dir``), same sandbox as every archive
    surface. Validation happens before the engine is built."""
    action = str(action or "").strip().lower()
    if action not in ARCHIVE_QUERY_ACTIONS:
        return _aq_err(f"unknown action {action!r} — one of "
                       f"{', '.join(ARCHIVE_QUERY_ACTIONS)}")
    try:
        limit = _aq_int("limit", limit)
        offset = _aq_int("offset", offset)
    except ValueError as exc:
        return _aq_err(str(exc))
    if limit < 1 or offset < 0:
        return _aq_err("limit must be >= 1 and offset >= 0")

    if action in ("status", "home"):
        rows = _aq_format_rows()
        return {"ok": True, "action": action,
                "actions": list(ARCHIVE_QUERY_ACTIONS),
                "formats": [r["format"] for r in rows],
                "engines": {r["format"]: r["engine_installed"]
                            for r in rows
                            if "engine_installed" in r},
                "caps": {"max_extract_files": MAX_EXTRACT_FILES,
                         "max_extract_bytes": MAX_EXTRACT_BYTES,
                         "note": "0 = unlimited"},
                "source": _ARCHIVE_SOURCE}
    if action == "formats":
        page, meta = _aq_page(_aq_format_rows(), limit, offset)
        return {"ok": True, "action": action, "formats": page,
                **meta, "source": _ARCHIVE_SOURCE}

    # ── validate per-action inputs before any engine work ──
    path = str(path or "").strip()
    fmt = str(format or "").strip().lower().lstrip(".")
    try:
        if action in ("inspect", "list", "extract", "compress",
                      "append", "remove") and not path:
            raise ValueError(f"{action} needs a workspace archive path")
        src_list: list[str] = []
        if action in ("create", "append"):
            src_list = _aq_str_list("sources", sources)
        member_list: list[str] = []
        if action == "remove":
            member_list = _aq_str_list("members", members)
        if action == "create" and fmt and fmt not in _CREATE_FORMATS:
            raise ValueError(
                f"unsupported create format {fmt!r} — one of "
                f"{', '.join(_CREATE_FORMATS)}")
        if action == "compress" and fmt and fmt not in _COMPRESS_FORMATS:
            raise ValueError(
                f"unsupported compress format {fmt!r} — one of "
                f"{', '.join(_COMPRESS_FORMATS)}")
    except ValueError as exc:
        return _aq_err(str(exc))

    if archivist_fn is None:
        def archivist_fn(ctx: Any) -> Any:
            from ..archives import Archivist

            return Archivist(ctx)

    try:
        engine = archivist_fn(context)
        if action == "inspect":
            out = engine.info(path, password=password)
            note = str(out.get("note") or "")
            if note:
                kind = ("unavailable" if "installed to inspect" in note
                        else "bad_input")
                return _aq_err(f"{path}: {note}", kind=kind)
            return {"ok": True, "action": action, **out,
                    "source": _ARCHIVE_SOURCE}
        if action == "list":
            out = engine.list(path, limit=0, password=password)
            entries = list(out.get("entries") or [])
            page, meta = _aq_page(entries, limit, offset)
            result = {"ok": True, "action": action,
                      "path": out.get("path", path),
                      "format": out.get("format", ""),
                      "entries": page, **meta,
                      "source": _ARCHIVE_SOURCE}
            for key in ("encrypted", "filename_encoding"):
                if key in out:
                    result[key] = out[key]
            return result
        if action == "create":
            fmt = fmt or "zip"
            dest = str(destination or "").strip()
            if not dest:
                base = Path(str(name or "archive").strip()
                            or "archive").name or "archive"
                if base.lower().endswith("." + fmt):
                    base = base[:-(len(fmt) + 1)]
                dest = f"archives/{base}.{fmt}"
            root = _workspace_root(context)
            out = engine.create(src_list, dest, fmt=fmt,
                                arc_base=str(root),
                                password=password)
            return {"ok": True, "action": action, **out,
                    "sources": src_list, "source": _ARCHIVE_SOURCE}
        if action == "extract":
            # Legacy zip_extract shape (skip-and-report, caps,
            # refusal only when nothing lands) over the engine.
            # A password rides the engine directly: zip_extract's
            # long-standing signature has no password slot.
            if password is None:
                out = zip_extract(context, path,
                                  destination=str(destination or ""))
            else:
                raw = engine.extract(
                    path, dest=str(destination or ""),
                    max_files=MAX_EXTRACT_FILES,
                    max_bytes=MAX_EXTRACT_BYTES, password=password)
                if not raw.get("extracted") and raw.get("skipped_count"):
                    return _aq_err(
                        f"unzip: refusing {path}: nothing could be "
                        f"extracted ({raw['skipped_count']} skipped: "
                        f"{', '.join(map(repr, raw.get('skipped', [])[:5]))})")
                out = {"archive": raw.get("path", path),
                       "destination": raw.get("dest", ""),
                       "files": raw.get("extracted", 0),
                       "paths": raw.get("files", []),
                       "truncated": (raw.get("extracted", 0)
                                     > len(raw.get("files", []))),
                       "skipped": raw.get("skipped", []),
                       "skipped_count": raw.get("skipped_count", 0),
                       "format": raw.get("format", "")}
            return {"ok": True, "action": action, **out,
                    "source": _ARCHIVE_SOURCE}
        if action == "compress":
            out = engine.compress(path, fmt=fmt or "gz")
            return {"ok": True, "action": action, **out,
                    "source": _ARCHIVE_SOURCE}
        if action == "append":
            out = engine.append(path, src_list,
                                arc_base=str(_workspace_root(context)),
                                password=password)
            return {"ok": True, "action": action, **out,
                    "source": _ARCHIVE_SOURCE}
        # remove
        out = engine.remove_members(path, member_list,
                                    password=password)
        return {"ok": True, "action": action, **out,
                "source": _ARCHIVE_SOURCE}
    except Exception as exc:  # noqa: BLE001 - engine failure is data
        return _aq_map_error(exc)


def format_archive_query(out: dict[str, Any]) -> str:
    """Plain-words rendering, same on TG and WA."""
    if not out.get("ok"):
        return str(out.get("error") or "couldn't do that archive job")
    action = out.get("action")
    if action in ("status", "home"):
        engines = out.get("engines") or {}
        ext = ", ".join(f"{k} {'ready' if v else 'not installed'}"
                        for k, v in engines.items())
        return (f"Archive: {', '.join(out.get('actions', []))}\n"
                f"Formats: {', '.join(out.get('formats', []))}"
                + (f"\nExternal engines: {ext}" if ext else "")
                + f"\n({out.get('source', '')})")
    if action == "formats":
        lines = [f"{r['format']} — {r['kind']}, "
                 f"{'create+extract' if r['create'] else 'extract'}"
                 f" ({r['engine']})"
                 for r in out.get("formats", [])]
        if out.get("has_more"):
            lines.append(f"… {out['total'] - out['offset'] - out['count']}"
                         " more formats")
        return "\n".join(lines)
    if action == "inspect":
        bits = [f"{Path(str(out.get('path', ''))).name}: "
                f"{out.get('format', '?')} archive, "
                f"{out.get('entries', 0)} entries, "
                f"{out.get('total_bytes', 0)} bytes inside, "
                f"{out.get('compressed_bytes', 0)} bytes on disk"]
        if out.get("encrypted"):
            bits.append("password-protected")
        if out.get("filename_encoding"):
            bits.append(f"names: {out['filename_encoding']}")
        return ", ".join(bits)
    if action == "list":
        lines = [f"{e['name']} ({e['size']} bytes)"
                 + (" [folder]" if e.get("is_dir") else "")
                 for e in out.get("entries", [])]
        head = (f"{Path(str(out.get('path', ''))).name} "
                f"({out.get('format', '?')}): {out.get('total', 0)} "
                f"entries, showing {out.get('count', 0)}")
        if out.get("has_more"):
            lines.append(f"… {out['total'] - out['offset'] - out['count']}"
                         " more — ask for the next page")
        return "\n".join([head, *lines])
    if action == "create":
        return (f"Created {Path(str(out.get('path', ''))).name} "
                f"({out.get('format', '?')}, {out.get('entries', 0)} "
                f"entries, {out.get('compressed_bytes', 0)} bytes)")
    if action == "extract":
        lines = [f"Extracted {out.get('files', 0)} files to "
                 f"{out.get('destination', '')}"]
        if out.get("skipped_count"):
            lines.append(f"Skipped {out['skipped_count']} unsafe/"
                         f"unreadable entries: "
                         f"{', '.join(out.get('skipped', [])[:5])}")
        return "\n".join(lines)
    if action == "compress":
        return (f"Compressed to {Path(str(out.get('path', ''))).name} "
                f"({out.get('compressed_bytes', 0)} bytes)")
    if action == "append":
        return (f"Added {len(out.get('added', []))}, replaced "
                f"{len(out.get('replaced', []))} in "
                f"{Path(str(out.get('path', ''))).name}")
    if action == "remove":
        text = (f"Removed {len(out.get('removed', []))} from "
                f"{Path(str(out.get('path', ''))).name}; "
                f"{out.get('entries', 0)} entries left")
        if out.get("missing"):
            text += f"; not members: {', '.join(out['missing'])}"
        return text
    return str(out.get("source") or "archive done")


def register(registry: Any) -> None:
    """Attach the archive tools to a registry."""
    context = registry.context

    @registry.register(
        "zip_create",
        description=(
            "Zip files or directories (workspace paths; directories zipped "
            "recursively) into workspace/archives/<name>.zip with max "
            "deflate. Returns path, file count, and sizes."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "sources": "list[str] — workspace file/dir paths to include",
            "name": "str (optional) — archive base name",
        },
    )
    def create(sources: list[str], *, name: str = "") -> dict[str, Any]:
        return zip_create(context, sources, name=name)

    @registry.register(
        "zip_extract",
        description=(
            "Unzip an archive into the workspace (the Archivist engine; "
            "a mislabeled tarball extracts as what it really is). "
            "Entries with unsafe paths are skipped and reported in the "
            "result's 'skipped' list — never silently; the archive is "
            "refused only when nothing in it can be extracted or a "
            "zip-bomb cap (entry count / size) trips."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "archive": "str — workspace path to the .zip",
            "destination": "str (optional) — workspace dir to extract into",
        },
    )
    def extract(archive: str, *, destination: str = "") -> dict[str, Any]:
        return zip_extract(context, archive, destination=destination)

    @registry.register(
        "zip_send",
        description=(
            "Zip → send in one call: zip a file set or directory, then send "
            "the archive to an active chat (telegram, whatsapp, …) through "
            "the live gateway."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "sources": "list[str] — workspace file/dir paths to include",
            "platform": "str — telegram | whatsapp | discord | console | …",
            "chat_id": "str — the target chat id",
            "name": "str (optional) — archive base name",
            "caption": "str (optional)",
        },
    )
    def send(sources: list[str], platform: str, chat_id: str, *,
             name: str = "", caption: str = "") -> dict[str, Any]:
        return zip_send(context, sources, platform, chat_id,
                        name=name, caption=caption)

    @registry.register(
        "unzip_send",
        description=(
            "Extract a zip archive, then send each resulting file to an "
            "active chat (up to max_files per call; the rest is reported "
            "under 'skipped', never silently dropped)."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "archive": "str — workspace path to the .zip",
            "platform": "str — telegram | whatsapp | discord | console | …",
            "chat_id": "str — the target chat id",
            "destination": "str (optional) — workspace dir to extract into",
            "max_files": "int (optional, 10) — per-call send cap",
            "caption_prefix": "str (optional)",
        },
    )
    def extract_and_send(archive: str, platform: str, chat_id: str, *,
                         destination: str = "",
                         max_files: int = DEFAULT_MAX_SEND_FILES,
                         caption_prefix: str = "") -> dict[str, Any]:
        return unzip_send(context, archive, platform, chat_id,
                          destination=destination, max_files=max_files,
                          caption_prefix=caption_prefix)
