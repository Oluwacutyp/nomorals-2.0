"""Pagewise: merge/split/rotate/stamp/compress/repair/protect/unlock/
archive/scan/sign over PDFs (Smallpdf #48 + ILovePDF #49 core).

A thin surface over :mod:`nomorals.documents.pagewise` — the organ
owns the object-graph surgery; the tool only routes arguments and
shapes the reply. Pure local work, no upload, no retention, no daily
cap. Writes output files, so FS_WRITE.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..documents.pagewise import (
    ArchiveOp,
    CompressOp,
    CropOp,
    DeleteOp,
    MergeOp,
    PagewiseJob,
    ProtectOp,
    ReorderOp,
    RepairOp,
    RotateOp,
    ScanOp,
    SelectOp,
    SignOp,
    StampOp,
    UnlockOp,
    format_pagewise_reply,
    pdf_info,
    run_pagewise,
)
from ..documents.pdfcraft import PdfDocument, PdfEditor
from ..documents.pdfcraft import run_parity as run_pdfcraft_parity
from ..documents.pdfcraft import (
    verify_attribution as verify_pdfcraft_attribution,
)

__all__ = ["register"]

_ACTIONS = ("merge", "select", "delete", "reorder", "rotate", "crop",
            "stamp", "compress", "repair", "protect", "unlock",
            "archive", "scan", "sign", "info",
            # PdfCraft port (documents/pdfcraft/): object-model reads and
            # incremental edits ride the same tool, not a second one.
            "inspect", "annotate", "metadata", "parity", "attribution")


def _parse_box(spec: str) -> tuple[float, float, float, float]:
    parts = [p.strip() for p in spec.split(",")]
    if len(parts) != 4:
        raise ValueError("box needs four numbers: x0,y0,x1,y1")
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        raise ValueError(f"bad box {spec!r}") from None
    return (nums[0], nums[1], nums[2], nums[3])


def _parse_order(spec: str) -> list[int]:
    try:
        return [int(p.strip()) for p in spec.split(",") if p.strip()]
    except ValueError:
        raise ValueError(f"bad order {spec!r}; use 3,1,2") from None


def _build_op(action: str, args: dict[str, Any]) -> Any:
    if action == "merge":
        return MergeOp()
    if action == "select":
        return SelectOp(args["ranges"] or "all")
    if action == "delete":
        return DeleteOp(args["pages"] or args["ranges"])
    if action == "reorder":
        return ReorderOp(_parse_order(args["order"]))
    if action == "rotate":
        return RotateOp(args["pages"] or "all", int(args["degrees"]))
    if action == "crop":
        return CropOp(args["pages"] or "all", _parse_box(args["box"]))
    if action == "stamp":
        return StampOp(args["text"], args["pages"] or "all",
                       position=args["position"])
    if action == "compress":
        return CompressOp()
    if action == "repair":
        return RepairOp()
    if action == "protect":
        return ProtectOp(args["password"],
                         owner_password=args["owner_password"] or None)
    if action == "unlock":
        return UnlockOp(args["password"])
    if action == "archive":
        return ArchiveOp(level=args["level"])
    if action == "scan":
        return ScanOp(images=tuple(args["images"] or []))
    if action == "sign":
        images = args["images"] or []
        if not images:
            raise ValueError("sign needs an image (images=[path])")
        return SignOp(image=images[0], page=int(args["page"] or 1),
                      rect=_parse_box(args["rect"])
                      if args["rect"] else (400, 700, 120, 40))
    raise ValueError(f"unknown pagewise action {action!r}; "
                     f"use one of {', '.join(_ACTIONS)}")


def _pagewise_run(action: str = "info",
                  sources: list[str] | None = None,
                  output: str = "", ranges: str = "",
                  pages: str = "", order: str = "",
                  degrees: int = 0, box: str = "",
                  text: str = "", position: str = "bottom-center",
                  password: str = "", owner_password: str = "",
                  level: str = "1b", images: list[str] | None = None,
                  rect: str = "", title: str = "",
                  page: int = 1, author: str = "") -> dict[str, Any]:
    action = (action or "info").lower()
    if action not in _ACTIONS:
        raise ValueError(f"unknown pagewise action {action!r}; use "
                         f"one of {', '.join(_ACTIONS)}")
    sources = list(sources or [])
    if action == "inspect":
        if not sources:
            raise ValueError("pagewise inspect needs a source PDF")
        summary = PdfDocument.from_bytes(
            Path(sources[0]).read_bytes()).to_dict()
        summary["reply"] = (
            f"{sources[0]}: PDF {summary['version']}, "
            f"{summary['page_count']} page(s), "
            f"{len(summary['fonts'])} font(s), "
            f"{len(summary['images'])} image(s), "
            f"{len(summary['annotations'])} annotation(s)"
            f"{', repaired xref' if summary['repaired'] else ''}.")
        return summary
    if action == "parity":
        result = run_pdfcraft_parity()
        failed = [c["id"] for c in result["cases"]
                  if c["status"] == "fail"]
        result["reply"] = (
            f"pdfcraft parity: {result['passed']} passed, "
            f"{result['failed']} failed"
            + (f" ({', '.join(failed)})" if failed else "") + ".")
        return result
    if action == "attribution":
        result = verify_pdfcraft_attribution()
        result["reply"] = (
            f"pdfcraft attribution: {result['checked']} verified, "
            f"{result['failed']} failed, "
            f"{result['skipped']} skipped (clone not on disk).")
        return result
    if action in ("annotate", "metadata"):
        if not sources:
            raise ValueError(
                f"pagewise {action} needs a source PDF")
        if not output:
            raise ValueError(
                f"pagewise {action} needs output=<path to write>")
        original = Path(sources[0]).read_bytes()
        editor = PdfEditor.from_bytes(original)
        if action == "annotate":
            if not text:
                raise ValueError(
                    "pagewise annotate needs text=<contents>")
            box = _parse_box(rect) if rect else (72, 700, 200, 720)
            editor.add_text_annotation(page, box, text)
        else:
            fields: dict[str, str] = {}
            if title:
                fields["title"] = title
            if author:
                fields["author"] = author
            if not fields:
                raise ValueError(
                    "pagewise metadata needs title=<t> and/or "
                    "author=<a>")
            editor.set_info(**fields)
        saved = editor.save_incremental()
        out_path = Path(output).expanduser()
        out_path.write_bytes(saved)
        row: dict[str, Any] = {
            "output": str(out_path),
            "pages": editor.document.page_count,
            "size_before": len(original),
            "size_after": len(saved),
            "incremental": True,
            "prefix_preserved": saved[:len(original)] == original,
        }
        if action == "annotate":
            row["annotations"] = len(editor.document.annotations())
            row["reply"] = (
                f"annotated page {page} of {sources[0]} "
                f"(incremental, {len(saved) - len(original)} bytes "
                f"appended).")
        else:
            row["title"] = editor.document.info.get("Title", "")
            row["author"] = editor.document.info.get("Author", "")
            row["reply"] = (
                f"metadata set on {sources[0]} (incremental, "
                f"{len(saved) - len(original)} bytes appended).")
        return row
    if action == "info":
        if not sources:
            raise ValueError("pagewise info needs a source PDF")
        info = pdf_info(Path(sources[0]).read_bytes())
        info["reply"] = (
            f"{sources[0]}: {info['pages']} page(s), "
            f"{'encrypted' if info['encrypted'] else 'not encrypted'}, "
            f"{info['size_bytes']} bytes.")
        return info
    args = {"ranges": ranges, "pages": pages, "order": order,
            "degrees": degrees, "box": box, "text": text,
            "position": position, "password": password,
            "owner_password": owner_password, "level": level,
            "images": images, "rect": rect, "page": page}
    op = _build_op(action, args)
    if action == "scan":
        job_sources: list[Any] = []
    else:
        if not sources:
            raise ValueError(f"pagewise {action} needs a source PDF")
        job_sources = sources
    result = run_pagewise(PagewiseJob(sources=job_sources, ops=[op],
                                      title=title or None))
    if not output:
        raise ValueError("pagewise needs output=<path to write>")
    out_path = Path(output).expanduser()
    out_path.write_bytes(result.data)
    row: dict[str, Any] = {
        "output": str(out_path),
        "pages": result.pages,
        "size_before": result.size_before,
        "size_after": result.size_after,
        "measurements": result.measurements,
        "labels": result.labels,
    }
    row["reply"] = format_pagewise_reply(result)
    return row


def register(registry: Any) -> None:
    """Attach the pagewise family to a registry."""
    @registry.register(
        "pagewise",
        description=(
            "Page surgery over PDFs, local and uncapped — merge, split, "
            "extract/delete/reorder pages, rotate, crop, stamp page "
            "numbers or a watermark, compress, repair a damaged PDF, "
            "protect/unlock with a password, write the PDF/A archival "
            "shape, scan images into a PDF, or place a signature image. "
            "PdfCraft actions (object model + incremental edits): "
            "inspect=<read the catalog, pages, fonts, images, "
            "annotations, metadata>; annotate=<append a sticky-note "
            "annotation, text=<contents>, page=<n>, rect=<x0,y0,x1,y1>>; "
            "metadata=<set the title/author incrementally, title=<t>, "
            "author=<a>>; parity=<run the machine-checked parity TOML>; "
            "attribution=<verify the SHA-256 attribution DB>. "
            "action=<merge|select|delete|reorder|rotate|crop|stamp|"
            "compress|repair|protect|unlock|archive|scan|sign|info|"
            "inspect|annotate|metadata|parity|attribution>; "
            "sources=<list of PDF paths>; output=<path to write>; "
            "ranges=<1-based pages like '2-5,7'>; pages=<1-based pages>; "
            "order=<new order like '3,1,2'>; degrees=<multiple of 90>; "
            "box=<x0,y0,x1,y1 crop box>; text=<stamp text, {n} and "
            "{total} expand>; position=<bottom-center|bottom-right|"
            "bottom-left|top-center|top-right|top-left|center>; "
            "password=<password>; images=<list of image paths for scan "
            "or sign>; rect=<x,y,w,h for the signature>; level=<PDF/A "
            "level, default 1b>."
        ),
        capability=Capability.FS_WRITE,
    )
    def pagewise_tool(action: str = "info",
                      sources: list[str] | None = None,
                      output: str = "", ranges: str = "",
                      pages: str = "", order: str = "",
                      degrees: int = 0, box: str = "",
                      text: str = "", position: str = "bottom-center",
                      password: str = "", owner_password: str = "",
                      level: str = "1b", images: list[str] | None = None,
                      rect: str = "", title: str = "",
                      page: int = 1, author: str = "") -> dict[str, Any]:
        return _pagewise_run(
            action, sources=sources, output=output, ranges=ranges,
            pages=pages, order=order, degrees=degrees, box=box,
            text=text, position=position, password=password,
            owner_password=owner_password, level=level, images=images,
            rect=rect, title=title, page=page, author=author)


# ── composed query (wave 177 parity composition) ─────────────────────
# One organ, every surface: brain tool, plain-words chat (TG/WA) and
# GET/POST /v1/devon/pagewise all compose the same _pagewise_run /
# documents.pagewise organ — no second PDF surgery layer.

PAGEWISE_QUERY_ACTIONS = (
    "status", "home", "actions", "positions", "levels",
    "info", "inspect", "pages", "fonts", "images", "annotations",
    "parity", "attribution",
    "merge", "select", "delete", "reorder", "rotate", "crop",
    "stamp", "compress", "repair", "protect", "unlock", "archive",
    "scan", "sign", "annotate", "metadata")
PAGEWISE_POST_ONLY = (
    "merge", "select", "delete", "reorder", "rotate", "crop",
    "stamp", "compress", "repair", "protect", "unlock", "archive",
    "scan", "sign", "annotate", "metadata")
_POSITIONS = ("bottom-center", "bottom-right", "bottom-left",
              "top-center", "top-right", "top-left", "center")
_LEVELS = ("1a", "1b", "2a", "2b", "2u", "3a", "3b", "3u")
_PROVENANCE = ("local documents.pagewise/pdfcraft organ, offline; "
               "content streams copied structurally, never uploaded")


def _pw_err(kind: str, msg: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": msg,
            "provenance": _PROVENANCE, **extra}


def _pw_paged(rows: list, limit: int, offset: int,
              key: str) -> dict[str, Any]:
    page = rows[offset:offset + limit]
    return {key: page, "count": len(page), "total": len(rows),
            "has_more": offset + len(page) < len(rows)}


def pagewise_query(action: str = "status", *, context: Any = None,
                   confine_root: Any = None,
                   sources: Any = None, source: str = "",
                   output: str = "", ranges: str = "", pages: str = "",
                   order: str = "", degrees: Any = 0, box: str = "",
                   text: str = "", position: str = "bottom-center",
                   password: str = "", owner_password: str = "",
                   level: str = "1b", images: Any = None,
                   rect: str = "", title: str = "", page: Any = 1,
                   author: str = "", limit: Any = 20,
                   offset: Any = 0) -> dict[str, Any]:
    """Composed pagewise surface. Validation before any file touch;
    catalogue actions read nothing; passwords are inputs only, never
    echoed, and ride POST-only at the endpoint."""
    import math
    import re as _re

    act = str(action or "status").strip().lower().replace("-", "_")
    if act not in PAGEWISE_QUERY_ACTIONS:
        return _pw_err("bad_input", f"unknown pagewise action {act!r}",
                       actions=list(PAGEWISE_QUERY_ACTIONS))
    for name, val, lo in (("limit", limit, 1), ("offset", offset, 0),
                          ("page", page, 1)):
        if isinstance(val, bool) or not isinstance(val, int) \
                or val < lo:
            return _pw_err("bad_input", f"{name} must be an int >= {lo}")
    if isinstance(degrees, bool) or not isinstance(degrees, int) \
            or degrees % 90:
        return _pw_err("bad_input",
                       "degrees must be an int multiple of 90")
    for name, val in (("source", source), ("output", output),
                      ("ranges", ranges), ("pages", pages),
                      ("order", order), ("box", box), ("text", text),
                      ("position", position), ("password", password),
                      ("owner_password", owner_password),
                      ("level", level), ("rect", rect),
                      ("title", title), ("author", author)):
        if not isinstance(val, str):
            return _pw_err("bad_input", f"{name} must be a string")
    srcs: list[str] = []
    if sources is not None:
        if not isinstance(sources, (list, tuple)) or not all(
                isinstance(s, str) and s.strip() for s in sources):
            return _pw_err("bad_input",
                           "sources must be a list of PDF paths")
        srcs = list(sources)
    if source.strip():
        srcs = [source] + [s for s in srcs if s != source]
    imgs: list[str] = []
    if images is not None:
        if not isinstance(images, (list, tuple)) or not all(
                isinstance(s, str) and s.strip() for s in images):
            return _pw_err("bad_input",
                           "images must be a list of image paths")
        imgs = list(images)
    if position not in _POSITIONS:
        return _pw_err("bad_input",
                       f"unknown stamp position {position!r}; use "
                       + ", ".join(_POSITIONS))
    if level.strip().lower() not in _LEVELS:
        return _pw_err("bad_input",
                       f"unknown PDF/A level {level!r}; use "
                       + ", ".join(_LEVELS))
    for name, spec in (("ranges", ranges), ("pages", pages)):
        if spec.strip() and spec.strip().lower() != "all" \
                and not _re.fullmatch(
                    r"\d+(-\d+)?(\s*,\s*\d+(-\d+)?)*", spec.strip()):
            return _pw_err("bad_input",
                           f"{name} must look like '2-5,7' or 'all'")
    if order.strip():
        try:
            nums = _parse_order(order)
        except ValueError as exc:
            return _pw_err("bad_input", str(exc))
        if not nums or any(n < 1 for n in nums) \
                or len(set(nums)) != len(nums):
            return _pw_err("bad_input",
                           "order must list distinct pages >= 1, "
                           "like '3,1,2'")
    for name, spec in (("box", box), ("rect", rect)):
        if spec.strip():
            try:
                vals = _parse_box(spec)
            except ValueError as exc:
                return _pw_err("bad_input", str(exc))
            if not all(math.isfinite(v) for v in vals):
                return _pw_err("bad_input",
                               f"{name} numbers must be finite")
            if name == "box" and (vals[2] <= vals[0]
                                  or vals[3] <= vals[1]):
                return _pw_err("bad_input",
                               "box needs x1 > x0 and y1 > y0")
            if name == "rect" and (vals[2] <= 0 or vals[3] <= 0):
                return _pw_err("bad_input",
                               "rect needs w > 0 and h > 0")
    # per-action requirements, still before any file touch
    needs_source = act not in ("status", "home", "actions",
                               "positions", "levels", "parity",
                               "attribution", "scan")
    if needs_source and not srcs:
        return _pw_err("bad_input", f"{act} needs a source PDF")
    if act in PAGEWISE_POST_ONLY:
        if not output.strip():
            return _pw_err("bad_input",
                           f"{act} needs output=<path to write>")
        if not output.strip().lower().endswith(".pdf"):
            return _pw_err("bad_input", "output must end .pdf")
    if act == "reorder" and not order.strip():
        return _pw_err("bad_input", "reorder needs order='3,1,2'")
    if act == "crop" and not box.strip():
        return _pw_err("bad_input", "crop needs box='x0,y0,x1,y1'")
    if act in ("stamp", "annotate") and not text.strip():
        return _pw_err("bad_input", f"{act} needs text")
    if act in ("protect", "unlock") and not password:
        return _pw_err("bad_input", f"{act} needs a password")
    if act in ("scan", "sign") and not imgs:
        return _pw_err("bad_input", f"{act} needs images=[path]")
    if act == "metadata" and not (title.strip() or author.strip()):
        return _pw_err("bad_input",
                       "metadata needs title and/or author")
    if act == "select" and not ranges.strip():
        return _pw_err("bad_input", "select needs ranges='2-5,7'")
    if act == "delete" and not (pages.strip() or ranges.strip()):
        return _pw_err("bad_input", "delete needs pages='2,4'")

    root = confine_root
    if root is None and context is not None:
        home = getattr(getattr(context, "settings", None),
                       "home_path", None)
        if home:
            root = Path(home) / "workspace"

    def _confine(raw: str) -> Path | None:
        path = Path(raw).expanduser()
        if root is None:
            return path
        base = Path(root).expanduser().resolve()
        cand = path if path.is_absolute() else base / path
        cand = cand.resolve()
        return cand if cand == base or base in cand.parents else None

    def _resolve(raws: list[str], what: str):
        out = []
        for raw in raws:
            cand = _confine(raw)
            if cand is None:
                return None, _pw_err(
                    "refused", f"{what} {raw!r} escapes the workspace")
            out.append(cand)
        return out, None

    base_out: dict[str, Any] = {"ok": True, "action": act,
                                "provenance": _PROVENANCE}
    if act in ("status", "home", "actions"):
        rows = [{"name": a, "write": a in PAGEWISE_POST_ONLY}
                for a in PAGEWISE_QUERY_ACTIONS]
        return {**base_out, **_pw_paged(rows, limit, offset,
                                         "catalogue"),
                "actions": list(PAGEWISE_QUERY_ACTIONS),
                "post_only": list(PAGEWISE_POST_ONLY),
                "positions": list(_POSITIONS),
                "levels": list(_LEVELS)}
    if act == "positions":
        return {**base_out, **_pw_paged(
            [{"name": p} for p in _POSITIONS], limit, offset,
            "positions")}
    if act == "levels":
        return {**base_out, **_pw_paged(
            [{"name": lv} for lv in _LEVELS], limit, offset,
            "levels")}
    if act in ("parity", "attribution"):
        try:
            result = (run_pdfcraft_parity() if act == "parity"
                      else verify_pdfcraft_attribution())
        except Exception as exc:  # noqa: BLE001 - named, not faked
            return _pw_err("upstream", f"{act} failed: {exc}")
        rows = result.get("cases") or result.get("entries") or []
        return {**base_out, **{k: v for k, v in result.items()
                                if k not in ("cases", "entries")},
                **_pw_paged(list(rows), limit, offset, "cases")}
    src_paths, err = _resolve(srcs, "source")
    if err:
        return err
    img_paths, err = _resolve(imgs, "image")
    if err:
        return err
    for cand in (src_paths or []) + (img_paths or []):
        if not cand.is_file():
            return _pw_err("not_found", f"no such file: {cand.name}")
    out_path = None
    if act in PAGEWISE_POST_ONLY:
        out_path = _confine(output)
        if out_path is None:
            return _pw_err("refused",
                           "output escapes the workspace")
        if out_path in (src_paths or []):
            return _pw_err("refused",
                           "output must differ from the source; "
                           "the original is never clobbered")
    if act in ("info", "inspect", "pages", "fonts", "images",
               "annotations"):
        try:
            if act == "info":
                info = pdf_info(src_paths[0].read_bytes())
                return {**base_out, **info,
                        "source": src_paths[0].name}
            summary = PdfDocument.from_bytes(
                src_paths[0].read_bytes()).to_dict()
        except FileNotFoundError:
            return _pw_err("not_found", "source vanished")
        except Exception as exc:  # noqa: BLE001
            kind = ("bad_input" if getattr(exc, "kind", "") in
                    ("invalid_argument", "parse", "encrypted")
                    else "upstream")
            return _pw_err(kind, f"{act} failed: {exc}")
        if act == "inspect":
            rows = summary.pop("pages", [])
            return {**base_out, **summary,
                    **_pw_paged(rows, limit, offset, "pages"),
                    "source": src_paths[0].name}
        rows = summary.get(act) or []
        return {**base_out, **_pw_paged(list(rows), limit, offset,
                                         act),
                "page_count": summary.get("page_count"),
                "source": src_paths[0].name}
    assert out_path is not None
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        row = _pagewise_run(
            act, sources=[str(p) for p in (src_paths or [])],
            output=str(out_path), ranges=ranges, pages=pages,
            order=order, degrees=degrees, box=box, text=text,
            position=position, password=password,
            owner_password=owner_password,
            level=level.strip().lower(),
            images=[str(p) for p in (img_paths or [])],
            rect=rect, title=title, page=page, author=author)
    except FileNotFoundError as exc:
        return _pw_err("not_found", str(exc))
    except Exception as exc:  # noqa: BLE001
        kind = ("bad_input" if isinstance(exc, ValueError) or
                getattr(exc, "kind", "") in
                ("invalid_argument", "parse", "encrypted")
                else "upstream")
        return _pw_err(kind, f"{act} failed: {exc}")
    row.pop("password", None)
    return {**base_out, **row, "output": out_path.name}


def format_pagewise_query(out: dict[str, Any]) -> str:
    """Plain-words pagewise reply for TG/WA parity."""
    if not out.get("ok"):
        return f"pagewise: {out.get('error', 'failed')}"
    act = out.get("action", "status")
    lines = [f"pagewise {act}:"]
    if "catalogue" in out:
        lines.append("actions: " + ", ".join(
            r["name"] for r in out["catalogue"])
            + f" ({out['count']} of {out['total']}"
            + (", more available" if out.get("has_more") else "")
            + ")")
    for key in ("positions", "levels", "pages", "fonts", "images",
                "annotations", "cases"):
        if key in out and isinstance(out[key], list) and out[key] \
                and isinstance(out[key][0], dict) \
                and "name" in out[key][0]:
            lines.append(f"{key}: " + ", ".join(
                str(r["name"]) for r in out[key])
                + f" ({out['count']} of {out['total']})")
    if act == "info":
        lines.append(f"{out.get('source')}: {out.get('pages')} "
                     f"page(s), {out.get('size_bytes')} bytes, "
                     f"{'encrypted' if out.get('encrypted') else 'not encrypted'}.")
    if act == "inspect":
        lines.append(f"{out.get('source')}: PDF "
                     f"{out.get('version')}, "
                     f"{out.get('page_count')} page(s).")
    if out.get("reply"):
        lines.append(str(out["reply"]))
    if out.get("output"):
        lines.append(f"output: {out['output']} "
                     f"({out.get('pages')} page(s), "
                     f"{out.get('size_after')} bytes)")
    lines.append(f"provenance: {out.get('provenance', _PROVENANCE)}")
    return "\n".join(lines)
