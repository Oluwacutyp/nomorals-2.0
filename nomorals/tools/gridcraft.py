"""GridCraft: open, read, edit and recalculate real .xlsx files
(GridCraft port of storytold/gridcraft — a clean-room spreadsheet).

A thin surface over :mod:`nomorals.documents.sheets` — the organ
owns the workbook model, the formula engine, the calc graph and
the fidelity-preserving editor; the tool only routes arguments and
shapes the reply. Pure local work, stdlib only, no upload, no
retention. Writes output files, so FS_WRITE.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..documents.sheets import (
    SheetEditor,
    Workbook,
)
from ..documents.sheets import (
    run_parity as run_gridcraft_parity,
)
from ..documents.sheets import (
    verify_attribution as verify_gridcraft_attribution,
)
from ..documents.sheets.calc import recalc

__all__ = ["register", "gridcraft_query",
           "format_gridcraft_query", "GRIDRAFT_QUERY_ACTIONS"]

_ACTIONS = ("inspect", "create", "set", "formula", "style", "add",
            "recalc", "metadata", "parity", "attribution")


def _parse_text(text: str) -> Any:
    """A set value: int, then float, then the raw string."""
    stripped = (text or "").strip()
    try:
        return int(stripped)
    except ValueError:
        pass
    try:
        return float(stripped)
    except ValueError:
        pass
    if stripped.lower() == "true":
        return True
    if stripped.lower() == "false":
        return False
    return text


def _cell_map(wb: Workbook) -> dict[str, Any]:
    """Every formula cell as "Sheet!Ref" → cached value."""
    from ..documents.sheets.model import CellError

    out: dict[str, Any] = {}
    for ws in wb.sheets:
        for cell in ws.cells.values():
            if cell.formula is None:
                continue
            cached = cell.cached
            if isinstance(cached, CellError):
                cached = cached.display
            out[f"{ws.name}!{cell.ref}"] = cached
    return out


def register(registry: Any) -> None:
    """Attach the gridcraft family to a registry."""
    @registry.register(
        "gridcraft",
        description=(
            "Open, read, edit and recalculate real .xlsx spreadsheets, "
            "local and uncapped — inspect sheets, cells, formulas, "
            "styles and named ranges; set values and formulas; restyle "
            "cells; add sheets; insert rows and columns; recalculate "
            "the whole workbook; or run the parity TOML and the "
            "attribution check. Edits preserve the untouched parts "
            "byte-for-byte. GridCraft actions (spreadsheet model + "
            "calc engine + fidelity-preserving edits): "
            "inspect=<read the workbook inventory, sources=[path]>; "
            "create=<blank workbook, output=<path>, title=<t>, "
            "author=<a>>; set=<set a value, sheet=<s>, ref=<A1>, "
            "text=<value>>; formula=<set a formula, sheet=<s>, "
            "ref=<A1>, text=<formula>>; style=<restyle a cell, "
            "sheet=<s>, ref=<A1>, bold=<true|false>, color=<hex>, "
            "number_format=<fmt>>; add=<add a sheet, text=<name>>; "
            "recalc=<recalculate, sources=[path]>; metadata=<set "
            "title/author, title=<t>, author=<a>>; parity=<run the "
            "machine-checked parity TOML>; attribution=<verify the "
            "SHA-256 attribution DB>. action=<inspect|create|set|"
            "formula|style|add|recalc|metadata|parity|attribution>; "
            "sources=<list of .xlsx paths>; output=<path to write>."
        ),
        capability=Capability.FS_WRITE,
    )
    def gridcraft_tool(action: str = "inspect",
                       sources: list[str] | None = None,
                       output: str = "", text: str = "",
                       sheet: str = "", ref: str = "",
                       bold: bool | None = None,
                       italic: bool | None = None,
                       color: str = "", number_format: str = "",
                       title: str = "", author: str = ""
                       ) -> dict[str, Any]:
        action = (action or "inspect").lower()
        if action not in _ACTIONS:
            raise ValueError(f"unknown gridcraft action {action!r}; use "
                             f"one of {', '.join(_ACTIONS)}")
        sources = list(sources or [])
        if action == "inspect":
            if not sources:
                raise ValueError("gridcraft inspect needs a source .xlsx")
            wb = Workbook.from_bytes(Path(sources[0]).read_bytes())
            summary = SheetEditor(wb).summary()
            summary["reply"] = (
                f"{sources[0]}: .xlsx, "
                f"{len(summary['sheets'])} sheet(s), "
                f"{sum(s['cells'] for s in summary['sheets'])} cell(s), "
                f"{sum(s['formulas'] for s in summary['sheets'])} "
                f"formula(s): "
                + ", ".join(s["name"] for s in summary["sheets"])
                + ".")
            return summary
        if action == "parity":
            result = run_gridcraft_parity()
            failed = result["failed"]
            result["reply"] = (
                f"gridcraft parity: {result['passed']} passed, "
                f"{len(failed)} failed"
                + (f" ({', '.join(failed)})" if failed else "") + ".")
            return result
        if action == "attribution":
            result = verify_gridcraft_attribution()
            result["reply"] = (
                f"gridcraft attribution: {result['checked']} verified, "
                f"{len(result['failed'])} failed, "
                f"{len(result['skipped'])} skipped (clone not on disk).")
            return result
        if action == "recalc":
            if not sources:
                raise ValueError("gridcraft recalc needs a source .xlsx")
            wb = Workbook.from_bytes(Path(sources[0]).read_bytes())
            result = recalc(wb)
            cells = _cell_map(wb)
            return {
                "ok": True,
                "cells": cells,
                "changed": result.changed,
                "cycles": result.cycles,
                "errors": result.errors,
                "reply": (
                    f"recalculated {sources[0]}: "
                    f"{len(cells)} formula cell(s), "
                    f"{len(result.cycles)} cycle(s)"
                    + (f" ({'; '.join(','.join(c) for c in result.cycles)})"
                       if result.cycles else "") + "."),
            }
        if action == "create":
            if not output:
                raise ValueError("gridcraft create needs output=<path>")
            wb = Workbook.blank()
            if title or author:
                editor = SheetEditor(wb)
                editor.set_metadata(title=title or "",
                                    author=author or "")
            saved = wb.to_bytes()
            out_path = Path(output).expanduser()
            out_path.write_bytes(saved)
            return {"ok": True, "output": str(out_path),
                    "sheets": wb.sheet_names,
                    "size_after": len(saved),
                    "reply": f"created blank .xlsx at {out_path}."}
        if not sources:
            raise ValueError(f"gridcraft {action} needs a source .xlsx")
        if not output:
            raise ValueError(f"gridcraft {action} needs output=<path>")
        original = Path(sources[0]).read_bytes()
        wb = Workbook.from_bytes(original)
        editor = SheetEditor(wb)
        if action == "set":
            if not sheet or not ref:
                raise ValueError(
                    "gridcraft set needs sheet=<s> and ref=<A1>")
            value = _parse_text(text)
            editor.set_value(sheet, ref, value)
            detail = f"set {sheet}!{ref} to {value!r}"
            extra: dict[str, Any] = {"value": value}
        elif action == "formula":
            if not sheet or not ref:
                raise ValueError(
                    "gridcraft formula needs sheet=<s> and ref=<A1>")
            editor.set_formula(sheet, ref, text)
            detail = f"set {sheet}!{ref} to {text!r}"
            extra = {}
        elif action == "style":
            if not sheet or not ref:
                raise ValueError(
                    "gridcraft style needs sheet=<s> and ref=<A1>")
            kwargs: dict[str, Any] = {}
            if bold is not None:
                kwargs["bold"] = bold
            if italic is not None:
                kwargs["italic"] = italic
            if color:
                kwargs["color"] = color
            if number_format:
                kwargs["number_format"] = number_format
            if not kwargs:
                raise ValueError(
                    "gridcraft style needs at least one of bold, "
                    "italic, color, number_format")
            editor.restyle(sheet, ref, **kwargs)
            detail = f"restyled {sheet}!{ref}"
            extra = {}
        elif action == "add":
            if not text:
                raise ValueError(
                    "gridcraft add needs text=<new sheet name>")
            editor.add_sheet(text)
            detail = f"added sheet {text!r}"
            extra = {}
        elif action == "metadata":
            fields: dict[str, str] = {}
            if title:
                fields["title"] = title
            if author:
                fields["author"] = author
            if not fields:
                raise ValueError(
                    "gridcraft metadata needs title=<t> and/or "
                    "author=<a>")
            editor.set_metadata(**fields)
            detail = "metadata set: " + ", ".join(
                f"{key}={value!r}" for key, value in fields.items())
            extra = {}
        else:  # pragma: no cover - guarded by _ACTIONS above
            raise ValueError(f"unknown gridcraft action {action!r}")
        recalc(wb)
        saved = editor.to_bytes()
        out_path = Path(output).expanduser()
        out_path.write_bytes(saved)
        result: dict[str, Any] = {
            "ok": True, "output": str(out_path),
            "sheets": wb.sheet_names,
            "cells": _cell_map(wb),
            "size_before": len(original),
            "size_after": len(saved),
            "reply": f"{detail}; saved to {out_path}."}
        result.update(extra)
        return result


# ── Wave 168: composed parity query ───────────────────────────────
# One query surface over the same Workbook/SheetEditor/calc organ
# the brain tool routes to — no second codec/editor. Reads page
# rows; writes delegate exactly, save to named output. The editor's
# insert/rename/remove structural edits, unreachable from any
# surface before, are composed here. With home, paths confine to
# <home>/workspace.

import re as _re

GRIDRAFT_QUERY_ACTIONS = (
    "status", "home", "actions", "inspect", "sheets", "cells",
    "formulas", "names", "merged", "values", "recalc",
    "create", "set", "formula", "style", "add", "rename",
    "remove", "insert_rows", "insert_cols", "metadata",
    "parity", "attribution",
)
_GQ_READS = ("status", "home", "actions", "inspect", "sheets",
             "cells", "formulas", "names", "merged", "values",
             "recalc", "parity", "attribution")
_GQ_WRITES = ("create", "set", "formula", "style", "add",
              "rename", "remove", "insert_rows", "insert_cols",
              "metadata")
_GQ_PROVENANCE = ("local spreadsheet organ "
                  "(nomorals.documents.sheets, .xlsx codec + "
                  "formula/calc engine + fidelity-preserving "
                  "editor, offline, stdlib only); untouched "
                  "parts preserved byte-for-byte")
_GQ_REF = _re.compile(r"^[A-Za-z]{1,3}[1-9][0-9]*$")
_GQ_COLOR = _re.compile(r"^#?[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?$")


def _gq_err(message, *, kind="bad_input", action=""):
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "provenance": _GQ_PROVENANCE}


def _gq_page(rows, limit, offset):
    page = rows[offset:offset + limit]
    return {"count": len(page), "total": len(rows),
            "has_more": offset + len(page) < len(rows),
            "limit": limit, "offset": offset}


def _gq_catalogue():
    detail = {
        "status": "organ + actions named, no file touched",
        "home": "same as status, plain-words entry",
        "actions": "paged action catalogue",
        "inspect": "sheet inventory + defined names",
        "sheets": "paged sheets with sizes/counts",
        "cells": "paged cells (sheet filter optional)",
        "formulas": "paged formula cells with cached values",
        "names": "paged defined names",
        "merged": "paged merged ranges",
        "values": "paged display-value rows per sheet",
        "recalc": "recalculate, formula results + cycles/errors",
        "create": "blank workbook at output",
        "set": "set a cell value, saved to output",
        "formula": "set a cell formula, saved to output",
        "style": "restyle a cell, saved to output",
        "add": "add a sheet, saved to output",
        "rename": "rename a sheet, formulas retargeted",
        "remove": "remove a sheet, readers go #REF!",
        "insert_rows": "insert blank rows, refs shifted",
        "insert_cols": "insert blank columns, refs shifted",
        "metadata": "set title/author, saved to output",
        "parity": "machine-checked parity cases, paged",
        "attribution": "SHA-256 attribution entries, paged",
    }
    return [{"name": n, "detail": detail[n],
             "write": n in _GQ_WRITES}
            for n in GRIDRAFT_QUERY_ACTIONS]


def _gq_resolve(raw, home, *, field, action):
    path = Path(raw).expanduser()
    if home:
        workspace = (Path(home).expanduser() / "workspace").resolve()
        if not path.is_absolute():
            path = workspace / path
        path = path.resolve()
        if workspace not in path.parents and path != workspace:
            return None, _gq_err(
                f"{field} escapes the workspace: {raw!r}",
                action=action)
    return path, None


def _gq_jsonable(value):
    from ..documents.sheets.model import CellError
    if isinstance(value, CellError):
        return value.display
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _gq_cell_row(sheet_name, cell):
    return {"sheet": sheet_name, "ref": cell.ref,
            "row": cell.row, "col": cell.col, "kind": cell.kind,
            "value": _gq_jsonable(cell.value),
            "formula": cell.formula,
            "cached": _gq_jsonable(cell.cached),
            "display": _gq_jsonable(cell.display_value),
            "style": cell.style.to_dict()}


def gridcraft_query(action="status", *, home="", source="",
                    output="", sheet="", ref="", text="", name="",
                    bold=None, italic=None, color="",
                    number_format="", title="", author="",
                    at=1, count=1, limit=20, offset=0):
    """Composed gridcraft surface; validation before file touch."""
    if not isinstance(action, str):
        return _gq_err("action must be a string")
    action = (action or "status").strip().lower()
    if action not in GRIDRAFT_QUERY_ACTIONS:
        return _gq_err(
            f"unknown gridcraft action {action!r} — one of "
            f"{', '.join(GRIDRAFT_QUERY_ACTIONS)}", action=action)
    for nm, val in (("limit", limit), ("offset", offset),
                    ("at", at), ("count", count)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _gq_err(f"{nm} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _gq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if at < 1 or count < 1:
        return _gq_err("at and count must be >= 1", action=action)
    for nm, val in (("home", home), ("source", source),
                    ("output", output), ("sheet", sheet),
                    ("ref", ref), ("text", text), ("name", name),
                    ("color", color),
                    ("number_format", number_format),
                    ("title", title), ("author", author)):
        if val is not None and not isinstance(val, str):
            return _gq_err(f"{nm} must be a string", action=action)
    for nm, val in (("bold", bold), ("italic", italic)):
        if val is not None and not isinstance(val, bool):
            return _gq_err(f"{nm} must be true/false or null",
                           action=action)
    home = (home or "").strip(); source = (source or "").strip()
    output = (output or "").strip(); sheet = (sheet or "").strip()
    ref = (ref or "").strip().upper(); text = text or ""
    name = (name or "").strip(); color = (color or "").strip()
    needs_source = action not in (
        "status", "home", "actions", "create", "parity",
        "attribution")
    if needs_source and not source:
        return _gq_err(f"{action} needs source=<.xlsx path>",
                       action=action)
    if source and not source.lower().endswith(".xlsx"):
        return _gq_err("source must end in .xlsx", action=action)
    if action in _GQ_WRITES and not output:
        return _gq_err(f"{action} needs output=<path>",
                       action=action)
    if output and not output.lower().endswith(".xlsx"):
        return _gq_err("output must end in .xlsx", action=action)
    if action in ("set", "formula", "style", "rename", "remove",
                  "insert_rows", "insert_cols") and not sheet:
        return _gq_err(f"{action} needs sheet=<name>",
                       action=action)
    if action in ("set", "formula", "style"):
        if not _GQ_REF.match(ref):
            return _gq_err(f"{action} needs ref=<A1 cell>",
                           action=action)
    if action == "formula" and not text.strip():
        return _gq_err("formula needs text=<formula>",
                       action=action)
    if action == "add" and not (name or text.strip()):
        return _gq_err("add needs name=<new sheet name>",
                       action=action)
    if action == "rename" and not name:
        return _gq_err("rename needs name=<new sheet name>",
                       action=action)
    if action == "style":
        if color and not _GQ_COLOR.match(color):
            return _gq_err("color must be a hex colour",
                           action=action)
        if bold is None and italic is None and not color \
                and not number_format:
            return _gq_err(
                "style needs at least one of bold, italic, "
                "color, number_format", action=action)
    if action == "metadata" and not (title or author):
        return _gq_err("metadata needs title and/or author",
                       action=action)

    base = {"ok": True, "action": action,
            "actions": list(GRIDRAFT_QUERY_ACTIONS),
            "post_only": list(_GQ_WRITES),
            "provenance": _GQ_PROVENANCE}
    if action in ("status", "home"):
        return {**base, "note": (
            "give a workspace .xlsx: inspect/sheets/cells/"
            "formulas/names/merged/values/recalc read it paged; "
            "create/set/formula/style/add/rename/remove/"
            "insert_rows/insert_cols/metadata write named output")}
    if action == "actions":
        cat = _gq_catalogue()
        return {**base, "catalogue": cat[offset:offset + limit],
                **_gq_page(cat, limit, offset)}
    if action == "parity":
        try:
            result = run_gridcraft_parity()
        except Exception as exc:  # noqa: BLE001 - named, not faked
            return _gq_err(f"parity failed: {exc}",
                           kind="upstream", action=action)
        cases = result.get("cases") or []
        return {**base, "passed": result.get("passed"),
                "failed": list(result.get("failed") or []),
                "cases": cases[offset:offset + limit],
                **_gq_page(cases, limit, offset)}
    if action == "attribution":
        try:
            result = verify_gridcraft_attribution()
        except Exception as exc:  # noqa: BLE001
            return _gq_err(f"attribution failed: {exc}",
                           kind="upstream", action=action)
        entries = result.get("entries") or []
        return {**base, "checked": result.get("checked"),
                "failed": list(result.get("failed") or []),
                "skipped": list(result.get("skipped") or []),
                "entries": entries[offset:offset + limit],
                **_gq_page(entries, limit, offset)}

    out_path = None
    if output:
        out_path, err = _gq_resolve(output, home, field="output",
                                    action=action)
        if err:
            return err
    if action == "create":
        wb = Workbook.blank()
        if title or author:
            SheetEditor(wb).set_metadata(title=title or "",
                                         author=author or "")
        saved = wb.to_bytes()
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(saved)
        except OSError as exc:
            return _gq_err(f"cannot write output: {exc}",
                           kind="upstream", action=action)
        return {**base, "output": str(out_path),
                "sheets": wb.sheet_names,
                "size_after": len(saved)}

    src_path, err = _gq_resolve(source, home, field="source",
                                action=action)
    if err:
        return err
    if not src_path.is_file():
        return _gq_err(f"no such workbook: {source!r}",
                       kind="not_found", action=action)
    try:
        original = src_path.read_bytes()
        wb = Workbook.from_bytes(original)
    except Exception as exc:  # noqa: BLE001 - unreadable named
        return _gq_err(f"unreadable .xlsx: {exc}", action=action)
    if sheet and sheet not in wb.sheet_names:
        return _gq_err(
            f"no sheet named {sheet!r} — sheets: "
            f"{', '.join(wb.sheet_names)}",
            kind="not_found", action=action)
    editor = SheetEditor(wb)
    summary = editor.summary()

    if action == "inspect":
        return {**base, "source": str(src_path), **summary,
                "properties": dict(wb.core_properties),
                "size": len(original)}
    if action == "sheets":
        rows = summary["sheets"]
        return {**base, "sheets": rows[offset:offset + limit],
                **_gq_page(rows, limit, offset)}
    if action in ("cells", "formulas"):
        rows = [_gq_cell_row(ws.name, ws.cells[key])
                for ws in wb.sheets
                if not sheet or ws.name == sheet
                for key in sorted(ws.cells)
                if action == "cells"
                or ws.cells[key].formula is not None]
        return {**base, "cells": rows[offset:offset + limit],
                **_gq_page(rows, limit, offset)}
    if action == "names":
        rows = [{"name": k, "target": v} for k, v in
                sorted(wb.defined_names.items())]
        return {**base, "names": rows[offset:offset + limit],
                **_gq_page(rows, limit, offset)}
    if action == "merged":
        rows = [{"sheet": ws.name, "range": rng}
                for ws in wb.sheets
                if not sheet or ws.name == sheet
                for rng in ws.merged_cells]
        return {**base, "merged": rows[offset:offset + limit],
                **_gq_page(rows, limit, offset)}
    if action == "values":
        rows = []
        for ws in wb.sheets:
            if sheet and ws.name != sheet:
                continue
            for row in range(1, ws.max_row + 1):
                vals = [_gq_jsonable(
                    ws.cells[(row, col)].display_value)
                    if (row, col) in ws.cells else None
                    for col in range(1, ws.max_column + 1)]
                rows.append({"sheet": ws.name, "row": row,
                             "values": vals})
        return {**base, "rows": rows[offset:offset + limit],
                **_gq_page(rows, limit, offset)}
    if action == "recalc":
        result = recalc(wb)
        cells = _cell_map(wb)
        rows = [{"cell": k, "value": _gq_jsonable(v)}
                for k, v in sorted(cells.items())]
        return {**base, "cells": rows[offset:offset + limit],
                **_gq_page(rows, limit, offset),
                "changed": result.changed,
                "cycles": result.cycles,
                "errors": {k: _gq_jsonable(v) for k, v in
                           (result.errors or {}).items()}}

    # Writes: delegate to the editor exactly, recalc, save named.
    extra: dict[str, Any] = {}
    try:
        if action == "set":
            value = _parse_text(text)
            editor.set_value(sheet, ref, value)
            extra = {"value": _gq_jsonable(value)}
        elif action == "formula":
            editor.set_formula(sheet, ref, text)
        elif action == "style":
            kwargs: dict[str, Any] = {}
            if bold is not None:
                kwargs["bold"] = bold
            if italic is not None:
                kwargs["italic"] = italic
            if color:
                kwargs["color"] = color
            if number_format:
                kwargs["number_format"] = number_format
            editor.restyle(sheet, ref, **kwargs)
        elif action == "add":
            editor.add_sheet(name or text.strip())
        elif action == "rename":
            editor.rename_sheet(sheet, name)
        elif action == "remove":
            editor.remove_sheet(sheet)
        elif action == "insert_rows":
            editor.insert_rows(sheet, at, count)
        elif action == "insert_cols":
            editor.insert_cols(sheet, at, count)
        elif action == "metadata":
            fields = {}
            if title:
                fields["title"] = title
            if author:
                fields["author"] = author
            editor.set_metadata(**fields)
    except Exception as exc:  # noqa: BLE001 - organ refusal named
        return _gq_err(f"{action} refused: {exc}", action=action)
    recalc(wb)
    saved = editor.to_bytes()
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(saved)
    except OSError as exc:
        return _gq_err(f"cannot write output: {exc}",
                       kind="upstream", action=action)
    cells = _cell_map(wb)
    rows = [{"cell": k, "value": _gq_jsonable(v)}
            for k, v in sorted(cells.items())]
    return {**base, "output": str(out_path),
            "sheets": wb.sheet_names, **extra,
            "cells": rows[offset:offset + limit],
            **_gq_page(rows, limit, offset),
            "size_before": len(original),
            "size_after": len(saved)}


def format_gridcraft_query(out):
    """Plain-words rendering for TG/WA parity."""
    if not isinstance(out, dict):
        return "Gridcraft: no result."
    if not out.get("ok"):
        return f"Gridcraft: {out.get('error') or 'failed'}"
    action = out.get("action") or "status"
    if action in ("status", "home"):
        return ("Gridcraft spreadsheet organ — inspect/sheets/"
                "cells/formulas/values/recalc read a workbook "
                "paged; set/formula/style/add/rename/remove/"
                "insert rows/cols write a named output.")
    if action == "inspect":
        sheets = out.get("sheets") or []
        return (f"Workbook: {len(sheets)} sheet(s) — "
                + ", ".join(
                    f"{s['name']} ({s['cells']} cells, "
                    f"{s['formulas']} formulas)"
                    for s in sheets) + ".")
    if action in ("cells", "formulas"):
        rows = out.get("cells") or []
        lines = [f"{r['sheet']}!{r['ref']} = "
                 f"{r['display']!r}"
                 + (f" (={r['formula']})" if r.get("formula")
                    else "") for r in rows]
        return (f"{action}: {out.get('count')} of "
                f"{out.get('total')}\n" + "\n".join(lines))
    if action == "values":
        rows = out.get("rows") or []
        return "\n".join(
            f"{r['sheet']} row {r['row']}: "
            + " | ".join("" if v is None else str(v)
                         for v in r["values"])
            for r in rows) or "No values."
    if action == "recalc":
        return (f"Recalculated: {out.get('total')} formula "
                f"cell(s), {len(out.get('cycles') or [])} "
                f"cycle(s).")
    if action in _GQ_WRITES:
        return (f"{action} done — saved to {out.get('output')} "
                f"(sheets: {', '.join(out.get('sheets') or [])}).")
    if action == "parity":
        return (f"Gridcraft parity: {out.get('passed')} passed, "
                f"{len(out.get('failed') or [])} failed.")
    if action == "attribution":
        return (f"Gridcraft attribution: {out.get('checked')} "
                f"verified, {len(out.get('failed') or [])} "
                f"failed, {len(out.get('skipped') or [])} "
                f"skipped.")
    total = out.get("total")
    if total is not None:
        return (f"Gridcraft {action}: {out.get('count')} of "
                f"{total} shown.")
    return f"Gridcraft {action}: done."
