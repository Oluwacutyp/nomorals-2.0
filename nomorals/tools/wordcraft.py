"""WordCraft: open, read, edit and save real .docx files (WordCraft
port of storytold/wordcraft — a clean-room word processor).

A thin surface over :mod:`nomorals.documents.word` — the organ owns
the OOXML package, the document model and the fidelity-preserving
editor; the tool only routes arguments and shapes the reply. Pure
local work, stdlib only, no upload, no retention. Writes output
files, so FS_WRITE.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..documents.word import (
    WordDocument,
    WordEditor,
)
from ..documents.word import (
    run_parity as run_wordcraft_parity,
)
from ..documents.word import (
    verify_attribution as verify_wordcraft_attribution,
)

__all__ = ["register", "wordcraft_query", "format_wordcraft_query",
           "WORDCRAFT_QUERY_ACTIONS"]

_ACTIONS = ("inspect", "create", "replace", "style", "add", "table",
            "metadata", "parity", "attribution")


def _split_list(value: str | list[str] | None) -> list[str]:
    if not value:
        return []
    if isinstance(value, list):
        return [str(v) for v in value]
    return [part.strip() for part in value.split(",") if part.strip()]


def _split_rows(value: str | list[Any] | None) -> list[list[str]]:
    if not value:
        return []
    if isinstance(value, list):
        return [[str(cell) for cell in row] for row in value]
    rows: list[list[str]] = []
    for row in value.split(";"):
        rows.append([cell.strip() for cell in row.split("|")])
    return rows


def register(registry: Any) -> None:
    """Attach the wordcraft family to a registry."""
    @registry.register(
        "wordcraft",
        description=(
            "Open, read, edit and save real .docx word-processor "
            "documents, local and uncapped — inspect paragraphs, runs, "
            "styles, headings, lists, tables, images, headers and "
            "footers; replace text, restyle runs and paragraphs, add "
            "headings, paragraphs, list items and tables, set document "
            "metadata, or create a blank document. Edits preserve the "
            "untouched parts byte-for-byte. WordCraft actions "
            "(document model + fidelity-preserving edits): "
            "inspect=<read the document inventory, sources=[path]>; "
            "create=<blank document, output=<path>, title=<t>, "
            "author=<a>>; replace=<replace text, text=<old>, "
            "new_text=<new>, first_only=<true|false>>; style=<restyle, "
            "para=<n>, run=<n>, bold=<true|false>, italic=<true|false>, "
            "color=<hex>, size=<half-points>, style_name=<paragraph "
            "style>>; add=<add a block, kind=<heading|paragraph|list>, "
            "text=<t>, level=<n>, ordered=<true|false>>; "
            "table=<append a table, headers=<a,b>, rows=<1|2;3|4>>; "
            "metadata=<set title/author, title=<t>, author=<a>>; "
            "parity=<run the machine-checked parity TOML>; "
            "attribution=<verify the SHA-256 attribution DB>. "
            "action=<inspect|create|replace|style|add|table|metadata|"
            "parity|attribution>; sources=<list of .docx paths>; "
            "output=<path to write>."
        ),
        capability=Capability.FS_WRITE,
    )
    def wordcraft_tool(action: str = "inspect",
                       sources: list[str] | None = None,
                       output: str = "", text: str = "",
                       new_text: str = "", first_only: bool = False,
                       para: int = 0, run: int = 0,
                       bold: bool | None = None,
                       italic: bool | None = None,
                       color: str = "", size: int = 0,
                       style_name: str = "", kind: str = "paragraph",
                       level: int = 1, ordered: bool = False,
                       headers: str | list[str] | None = None,
                       rows: str | list[Any] | None = None,
                       title: str = "", author: str = ""
                       ) -> dict[str, Any]:
        action = (action or "inspect").lower()
        if action not in _ACTIONS:
            raise ValueError(f"unknown wordcraft action {action!r}; use "
                             f"one of {', '.join(_ACTIONS)}")
        sources = list(sources or [])
        if action == "inspect":
            if not sources:
                raise ValueError("wordcraft inspect needs a source .docx")
            summary = WordDocument.from_bytes(
                Path(sources[0]).read_bytes()).to_dict()
            summary["reply"] = (
                f"{sources[0]}: .docx, "
                f"{len(summary['paragraphs'])} paragraph(s), "
                f"{len(summary['tables'])} table(s), "
                f"{len(summary['images'])} image(s), "
                f"{len(summary['headers'])} header(s), "
                f"{len(summary['footers'])} footer(s).")
            return summary
        if action == "parity":
            result = run_wordcraft_parity()
            failed = [c["id"] for c in result["cases"]
                      if c["status"] == "fail"]
            result["reply"] = (
                f"wordcraft parity: {result['passed']} passed, "
                f"{result['failed']} failed"
                + (f" ({', '.join(failed)})" if failed else "") + ".")
            return result
        if action == "attribution":
            result = verify_wordcraft_attribution()
            result["reply"] = (
                f"wordcraft attribution: {result['checked']} verified, "
                f"{result['failed']} failed, "
                f"{result['skipped']} skipped (clone not on disk).")
            return result
        if action == "create":
            if not output:
                raise ValueError("wordcraft create needs output=<path>")
            editor = WordEditor.create(title=title or "",
                                       author=author or "")
            saved = editor.save()
            out_path = Path(output).expanduser()
            out_path.write_bytes(saved)
            return {"ok": True, "output": str(out_path),
                    "paragraphs": len(editor.document.paragraphs),
                    "size_after": len(saved),
                    "reply": f"created blank .docx at {out_path}."}
        if not sources:
            raise ValueError(f"wordcraft {action} needs a source .docx")
        if not output:
            raise ValueError(f"wordcraft {action} needs output=<path>")
        original = Path(sources[0]).read_bytes()
        editor = WordEditor.from_bytes(original)
        if action == "replace":
            if not text:
                raise ValueError("wordcraft replace needs text=<old>")
            replaced = editor.replace_text(text, new_text,
                                           first_only=first_only)
            detail = f"replaced {replaced} occurrence(s) of " \
                     f"{text!r} with {new_text!r}"
        elif action == "style":
            if style_name:
                editor.set_paragraph_style(para, style_name)
                detail = (f"paragraph {para} restyled to "
                          f"{style_name!r}")
            else:
                editor.set_run_format(
                    para, run, bold=bold, italic=italic,
                    color=color or None,
                    size_half_points=size or None)
                detail = f"run {run} of paragraph {para} restyled"
        elif action == "add":
            kind = (kind or "paragraph").lower()
            if kind == "heading":
                editor.add_heading(text, level)
            elif kind == "list":
                editor.add_list_item(text, ordered=ordered)
            elif kind == "paragraph":
                editor.add_paragraph(text)
            else:
                raise ValueError(
                    f"wordcraft add kind {kind!r}; use heading, "
                    f"paragraph, or list")
            detail = f"added {kind} {text!r}"
        elif action == "table":
            head = _split_list(headers)
            body = _split_rows(rows)
            if not head and not body:
                raise ValueError(
                    "wordcraft table needs headers=<a,b> and/or "
                    "rows=<1|2;3|4>")
            editor.add_table(head, body)
            detail = (f"added table {len(head)} column(s), "
                      f"{len(body)} row(s)")
        elif action == "metadata":
            fields: dict[str, str] = {}
            if title:
                fields["title"] = title
            if author:
                fields["author"] = author
            if not fields:
                raise ValueError(
                    "wordcraft metadata needs title=<t> and/or "
                    "author=<a>")
            editor.set_metadata(**fields)
            detail = "metadata set: " + ", ".join(
                f"{key}={value!r}" for key, value in fields.items())
        else:  # pragma: no cover - guarded by _ACTIONS above
            raise ValueError(f"unknown wordcraft action {action!r}")
        saved = editor.save()
        out_path = Path(output).expanduser()
        out_path.write_bytes(saved)
        result: dict[str, Any] = {
            "ok": True, "output": str(out_path),
            "paragraphs": len(editor.document.paragraphs),
            "tables": len(editor.document.tables),
            "size_before": len(original),
            "size_after": len(saved),
            "reply": f"{detail}; saved to {out_path}."}
        if action == "replace":
            result["replacements"] = replaced
        return result


# ── Wave 159: composed parity query ────────────────────────────────
# One query surface over the same WordDocument/WordEditor organ the
# brain tool routes to — no second parser/editor/store. Reads page
# their rows; writes delegate to the editor exactly and save to a
# named output (the source is never overwritten unless the caller
# names it as the output). When a home is given, source/output are
# confined to <home>/workspace so the HTTP surface cannot wander the
# host filesystem; without a home the caller's explicit paths stand.

WORDCRAFT_QUERY_ACTIONS = (
    "status", "home", "actions", "kinds", "inspect", "paragraphs",
    "outline", "tables", "styles", "parts", "text", "create",
    "replace", "style", "add", "table", "metadata", "parity",
    "attribution",
)
_WQ_READS = ("status", "home", "actions", "kinds", "inspect",
             "paragraphs", "outline", "tables", "styles", "parts",
             "text", "parity", "attribution")
_WQ_WRITES = ("create", "replace", "style", "add", "table",
              "metadata")
_WQ_KINDS = ("heading", "paragraph", "list")
_WQ_PROVENANCE = ("local .docx organ (nomorals.documents.word, "
                  "stdlib OOXML, offline); untouched parts preserved "
                  "byte-for-byte")


def _wq_err(message: str, *, kind: str = "bad_input",
            action: str = "") -> dict[str, Any]:
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "provenance": _WQ_PROVENANCE}


def _wq_page(rows: list, limit: int, offset: int) -> dict[str, Any]:
    page = rows[offset:offset + limit]
    return {"count": len(page), "total": len(rows),
            "has_more": offset + len(page) < len(rows),
            "limit": limit, "offset": offset}


def _wq_catalogue() -> list[dict[str, Any]]:
    detail = {
        "status": "organ + actions named, no file touched",
        "home": "same as status, plain-words entry",
        "actions": "paged action catalogue",
        "kinds": "paged add-block kinds",
        "inspect": "counts + core properties of a .docx",
        "paragraphs": "paged paragraphs with style/runs",
        "outline": "paged headings",
        "tables": "paged tables as row text",
        "styles": "paged document styles",
        "parts": "paged OOXML part names",
        "text": "paged plain-text lines",
        "create": "blank .docx at output (title/author optional)",
        "replace": "replace text, saved to output",
        "style": "restyle a paragraph/run, saved to output",
        "add": "add heading/paragraph/list block, saved to output",
        "table": "append a table (headers required), saved to output",
        "metadata": "set title/author, saved to output",
        "parity": "machine-checked parity cases, paged",
        "attribution": "SHA-256 attribution entries, paged",
    }
    return [{"name": name, "detail": detail[name],
             "write": name in _WQ_WRITES}
            for name in WORDCRAFT_QUERY_ACTIONS]


def _wq_resolve(raw: str, home: str, *, field: str,
                action: str) -> tuple[Path | None, dict | None]:
    path = Path(raw).expanduser()
    if home:
        workspace = (Path(home).expanduser() / "workspace").resolve()
        if not path.is_absolute():
            path = workspace / path
        path = path.resolve()
        if workspace not in path.parents and path != workspace:
            return None, _wq_err(
                f"{field} escapes the workspace: {raw!r}",
                action=action)
    return path, None


def wordcraft_query(action: str = "status", *, home: str = "",
                    source: str = "", output: str = "",
                    text: str = "", new_text: str = "",
                    first_only: bool = False, para: int = 0,
                    run: int = 0, bold: bool | None = None,
                    italic: bool | None = None, color: str = "",
                    size: int = 0, style_name: str = "",
                    kind: str = "paragraph", level: int = 1,
                    ordered: bool = False,
                    headers: str | list[str] | None = None,
                    rows: str | list[Any] | None = None,
                    title: str = "", author: str = "",
                    limit: int = 20,
                    offset: int = 0) -> dict[str, Any]:
    """Composed wordcraft surface; validation before any file touch."""
    if not isinstance(action, str):
        return _wq_err("action must be a string")
    action = (action or "status").strip().lower()
    if action not in WORDCRAFT_QUERY_ACTIONS:
        return _wq_err(
            f"unknown wordcraft action {action!r} — one of "
            f"{', '.join(WORDCRAFT_QUERY_ACTIONS)}", action=action)
    for name, value in (("limit", limit), ("offset", offset),
                        ("para", para), ("run", run),
                        ("size", size), ("level", level)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _wq_err(f"{name} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _wq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if para < 0 or run < 0 or size < 0:
        return _wq_err("para, run and size must be >= 0",
                       action=action)
    if not 1 <= level <= 6:
        return _wq_err("level must be 1..6", action=action)
    for name, value in (("home", home), ("source", source),
                        ("output", output), ("text", text),
                        ("new_text", new_text), ("color", color),
                        ("style_name", style_name), ("kind", kind),
                        ("title", title), ("author", author)):
        if value is not None and not isinstance(value, str):
            return _wq_err(f"{name} must be a string", action=action)
    for name, value in (("first_only", first_only),
                        ("ordered", ordered)):
        if not isinstance(value, bool):
            return _wq_err(f"{name} must be a boolean", action=action)
    for name, value in (("bold", bold), ("italic", italic)):
        if value is not None and not isinstance(value, bool):
            return _wq_err(f"{name} must be a boolean or null",
                           action=action)
    if color and not (len(color) == 6 and all(
            c in "0123456789abcdefABCDEF" for c in color)):
        return _wq_err("color must be a 6-digit hex value",
                       action=action)
    kind = (kind or "paragraph").strip().lower()
    if kind not in _WQ_KINDS:
        return _wq_err(
            f"kind must be one of {', '.join(_WQ_KINDS)}",
            action=action)
    if headers is not None and not isinstance(headers, (str, list)):
        return _wq_err("headers must be a string or list",
                       action=action)
    if isinstance(headers, list) and not all(
            isinstance(h, str) for h in headers):
        return _wq_err("headers entries must be strings",
                       action=action)
    if rows is not None and not isinstance(rows, (str, list)):
        return _wq_err("rows must be a string or list", action=action)
    if isinstance(rows, list) and not all(
            isinstance(r, list) for r in rows):
        return _wq_err("rows entries must be lists", action=action)
    home = (home or "").strip()
    source = (source or "").strip()
    output = (output or "").strip()
    # Per-action required fields, checked before any file is touched.
    needs_source = action in ("inspect", "paragraphs", "outline",
                              "tables", "styles", "parts", "text",
                              "replace", "style", "add", "table",
                              "metadata")
    if needs_source and not source:
        return _wq_err(f"{action} needs source=<.docx path>",
                       action=action)
    if action in _WQ_WRITES and not output:
        return _wq_err(f"{action} needs output=<.docx path>",
                       action=action)
    if output and not output.lower().endswith(".docx"):
        return _wq_err("output must end in .docx", action=action)
    if action == "replace" and not text:
        return _wq_err("replace needs text=<old>", action=action)
    if action == "add" and not text:
        return _wq_err("add needs text=<block text>", action=action)
    if action == "table" and not _split_list(headers):
        # The organ's add_table needs a header row; the brain tool
        # let rows-only through to an uncaught organ error.
        return _wq_err("table needs headers=<a,b> (rows optional)",
                       action=action)
    if action == "metadata" and not (title or author):
        return _wq_err("metadata needs title and/or author",
                       action=action)
    if action == "style" and not (style_name or bold is not None
                                  or italic is not None or color
                                  or size):
        return _wq_err(
            "style needs style_name, bold, italic, color or size",
            action=action)

    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(WORDCRAFT_QUERY_ACTIONS),
        "post_only": list(_WQ_WRITES),
        "provenance": _WQ_PROVENANCE}
    if action in ("status", "home"):
        return {**base, "kinds": list(_WQ_KINDS),
                "note": ("give a workspace .docx: inspect/paragraphs/"
                         "outline/tables/styles/parts/text read it "
                         "paged; create/replace/style/add/table/"
                         "metadata write a named output, source "
                         "untouched unless named as output")}
    if action == "actions":
        rows_cat = _wq_catalogue()
        return {**base, "catalogue": rows_cat[offset:offset + limit],
                **_wq_page(rows_cat, limit, offset)}
    if action == "kinds":
        rows_k = [{"kind": k} for k in _WQ_KINDS]
        return {**base, "kinds": rows_k[offset:offset + limit],
                **_wq_page(rows_k, limit, offset)}
    if action == "parity":
        result = run_wordcraft_parity()
        cases = list(result.get("cases") or [])
        return {**base, "passed": result.get("passed"),
                "failed": result.get("failed"),
                "cases": cases[offset:offset + limit],
                **_wq_page(cases, limit, offset)}
    if action == "attribution":
        result = verify_wordcraft_attribution()
        entries = list(result.get("entries") or [])
        return {**base, "checked": result.get("checked"),
                "failed": result.get("failed"),
                "skipped": result.get("skipped"),
                "entries": entries[offset:offset + limit],
                **_wq_page(entries, limit, offset)}

    out_path: Path | None = None
    if action in _WQ_WRITES:
        out_path, err = _wq_resolve(output, home, field="output",
                                    action=action)
        if err:
            return err
    if action == "create":
        editor = WordEditor.create(title=title or "",
                                   author=author or "")
        saved = editor.save()
        assert out_path is not None
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(saved)
        return {**base, "output": str(out_path),
                "paragraphs": len(editor.document.paragraphs),
                "tables": len(editor.document.tables),
                "size_after": len(saved),
                "title": title, "author": author}

    src_path, err = _wq_resolve(source, home, field="source",
                                action=action)
    if err:
        return err
    assert src_path is not None
    if not src_path.is_file():
        return _wq_err(f"no such file: {source}", kind="not_found",
                       action=action)
    original = src_path.read_bytes()
    try:
        document = WordDocument.from_bytes(original)
    except Exception as exc:  # organ parse refusal, named honestly
        return _wq_err(f"not a readable .docx: {exc}",
                       action=action)
    if action in _WQ_READS:
        data = document.to_dict()
        common = {**base, "source": str(src_path),
                  "size_bytes": len(original),
                  "core_properties": data["core_properties"]}
        if action == "inspect":
            return {**common,
                    "paragraphs": len(data["paragraphs"]),
                    "tables": len(data["tables"]),
                    "images": len(data["images"]),
                    "headers": len(data["headers"]),
                    "footers": len(data["footers"]),
                    "footnotes": len(data["footnotes"]),
                    "sections": len(data["sections"]),
                    "styles": len(data["styles"]),
                    "parts": len(data["part_names"]),
                    "outline": document.outline()}
        if action == "paragraphs":
            rows_p = [{"index": i, **p} for i, p in
                      enumerate(data["paragraphs"])]
            return {**common,
                    "paragraphs": rows_p[offset:offset + limit],
                    **_wq_page(rows_p, limit, offset)}
        if action == "outline":
            rows_o = document.outline()
            return {**common,
                    "outline": rows_o[offset:offset + limit],
                    **_wq_page(rows_o, limit, offset)}
        if action == "tables":
            rows_t = [{"index": i, "rows": t.rows_text()}
                      for i, t in enumerate(document.tables)]
            return {**common,
                    "tables": rows_t[offset:offset + limit],
                    **_wq_page(rows_t, limit, offset)}
        if action == "styles":
            rows_s = data["styles"]
            return {**common,
                    "styles": rows_s[offset:offset + limit],
                    **_wq_page(rows_s, limit, offset)}
        if action == "parts":
            rows_parts = [{"part": p} for p in data["part_names"]]
            return {**common,
                    "parts": rows_parts[offset:offset + limit],
                    **_wq_page(rows_parts, limit, offset)}
        # text
        lines = document.plain_text().splitlines()
        rows_l = [{"line": i, "text": line}
                  for i, line in enumerate(lines)]
        return {**common, "lines": rows_l[offset:offset + limit],
                **_wq_page(rows_l, limit, offset)}

    # Writes over an existing document, delegated to the editor.
    try:
        editor = WordEditor.from_bytes(original)
        detail: dict[str, Any] = {}
        if action == "replace":
            detail["replacements"] = editor.replace_text(
                text, new_text, first_only=first_only)
        elif action == "style":
            if style_name:
                editor.set_paragraph_style(para, style_name)
            else:
                editor.set_run_format(
                    para, run, bold=bold, italic=italic,
                    color=color or None,
                    size_half_points=size or None)
            detail.update({"para": para, "run": run})
        elif action == "add":
            if kind == "heading":
                detail["index"] = editor.add_heading(text, level)
            elif kind == "list":
                detail["index"] = editor.add_list_item(
                    text, ordered=ordered)
            else:
                detail["index"] = editor.add_paragraph(text)
            detail["kind"] = kind
        elif action == "table":
            head = _split_list(headers)
            body = _split_rows(rows)
            detail["index"] = editor.add_table(head, body)
            detail.update({"columns": len(head),
                           "rows_added": len(body)})
        elif action == "metadata":
            fields = {}
            if title:
                fields["title"] = title
            if author:
                fields["author"] = author
            editor.set_metadata(**fields)
            detail["fields"] = fields
    except Exception as exc:
        kind_err = getattr(exc, "kind", "")
        return _wq_err(str(exc),
                       kind=("bad_input" if kind_err in
                             ("invalid_argument", "parse")
                             else "upstream"),
                       action=action)
    saved = editor.save()
    assert out_path is not None
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(saved)
    return {**base, "source": str(src_path),
            "output": str(out_path),
            "paragraphs": len(editor.document.paragraphs),
            "tables": len(editor.document.tables),
            "size_before": len(original),
            "size_after": len(saved), **detail}


def format_wordcraft_query(out: dict[str, Any]) -> str:
    """Plain-words rendering, same on Telegram and WhatsApp."""
    if not out.get("ok"):
        return f"Wordcraft: {out.get('error', 'failed')}"
    action = out.get("action")
    if action in ("status", "home"):
        return ("Wordcraft (.docx): " + ", ".join(out["actions"])
                + ". " + out["note"])
    if action == "actions":
        return "\n".join(
            f"{r['name']}: {r['detail']}"
            for r in out["catalogue"])
    if action == "kinds":
        return "Add kinds: " + ", ".join(
            r["kind"] for r in out["kinds"])
    if action == "inspect":
        props = out.get("core_properties") or {}
        head = props.get("title") or out.get("source", "document")
        return (f"{head}: {out['paragraphs']} paragraph(s), "
                f"{out['tables']} table(s), {out['images']} "
                f"image(s), {out['styles']} style(s), "
                f"{out['parts']} part(s).")
    if action == "paragraphs":
        return "\n".join(
            f"{r['index']}. [{r.get('style_id') or 'Normal'}] "
            f"{r.get('text', '')}" for r in out["paragraphs"]) \
            or "No paragraphs on this page."
    if action == "outline":
        return "\n".join(
            f"{'  ' * (int(r.get('level') or 1) - 1)}"
            f"{r.get('text', '')}" for r in out["outline"]) \
            or "No headings."
    if action == "tables":
        lines = []
        for table in out["tables"]:
            lines.append(f"Table {table['index']}:")
            lines += [" | ".join(row) for row in table["rows"]]
        return "\n".join(lines) or "No tables on this page."
    if action == "styles":
        return "\n".join(
            str(r.get("name") or r.get("style_id") or r)
            for r in out["styles"]) or "No styles on this page."
    if action == "parts":
        return "\n".join(r["part"] for r in out["parts"]) \
            or "No parts on this page."
    if action == "text":
        return "\n".join(r["text"] for r in out["lines"]) \
            or "No text on this page."
    if action == "parity":
        return (f"Wordcraft parity: {out['passed']} passed, "
                f"{out['failed']} failed.")
    if action == "attribution":
        return (f"Wordcraft attribution: {out['checked']} "
                f"verified, {out['failed']} failed, "
                f"{out['skipped']} skipped.")
    if action == "create":
        return f"Created blank .docx at {out['output']}."
    if action == "replace":
        return (f"Replaced {out['replacements']} occurrence(s); "
                f"saved to {out['output']}.")
    return (f"Wordcraft {action} done; saved to "
            f"{out.get('output', '')} "
            f"({out.get('size_before', 0)} → "
            f"{out.get('size_after', 0)} bytes).")
