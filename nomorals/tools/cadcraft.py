"""CadCraft: sketch, constrain, solve, draft and render real CAD
drawings (CadCraft port of storytold/cadcraft — an open-source
clean-room CAD application in Rust).

A thin surface over :mod:`nomorals.media.cad` — the organ owns the
``.cadcraft`` codec, the document model, the constraint solver, the
typed command machines, the drafting operations and the renderer;
the tool only routes arguments and shapes the reply. Pure local
work, stdlib + PIL, no upload, no retention. Writes output files,
so FS_WRITE.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..media.cad import (
    CadDocument,
    CadEditor,
    CadError,
    GeomRef,
    render_document,
)
from ..media.cad import (
    run_parity as run_cad_parity,
)
from ..media.cad import (
    verify_attribution as verify_cad_attribution,
)
from ..media.cad.codec import (
    export_dxf,
    import_drawing,
    parse_document,
    to_document_bytes,
)
from ..media.cad.commands import CommandSession
from ..media.cad.solver import dof_report, solve

__all__ = ["register", "cadcraft_query",
           "format_cadcraft_query", "CADCRAFT_QUERY_ACTIONS"]

_ACTIONS = ("inspect", "create", "add", "move", "rotate", "scale",
            "constrain", "solve", "dimension", "draft", "render",
            "import", "export", "parity", "attribution")


def _split_ids(value: str | list[str] | None) -> list[str]:
    if not value:
        return []
    if isinstance(value, list):
        return [str(v) for v in value]
    return [part.strip() for part in value.split(",") if part.strip()]


def _refs(value: str | list[str] | None) -> list[GeomRef]:
    out: list[GeomRef] = []
    for part in _split_ids(value):
        handle, _, sub = part.partition(":")
        out.append(GeomRef(handle, sub or "whole"))
    return out


def _load(sources: list[str]) -> tuple[CadDocument, Path]:
    if not sources:
        raise ValueError("cadcraft needs a source file")
    path = Path(sources[0])
    if not path.is_file():
        raise ValueError(f"cadcraft source not found: {path}")
    if path.suffix.lower() in (".dxf", ".dwg"):
        return import_drawing(path.name, path.read_bytes()), path
    return parse_document(path.read_bytes()), path


def _save(doc: CadDocument, sources: list[str],
          output: str) -> Path:
    target = Path(output) if output else Path(sources[0])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(to_document_bytes(doc))
    return target


def register(registry: Any) -> None:
    """Attach the cadcraft family to a registry."""
    @registry.register(
        "cadcraft",
        description=(
            "Sketch, constrain, solve, draft and render real CAD "
            "drawings, local and uncapped — inspect sketches, "
            "entities, layers and constraints; add lines, arcs, "
            "circles, ellipses, splines, points, polylines and text; "
            "move, rotate and scale entities; apply constraints and "
            "solve the sketch (degrees of freedom reported honestly); "
            "add measured dimensions; draft with trim, extend, "
            "offset, fillet, chamfer, mirror and array; render the "
            "drawing to a real PNG; import and export DXF. CadCraft "
            "actions (CAD document model + constraint solver + "
            "drafting + renderer): inspect=<read the drawing "
            "inventory, sources=[path]>; create=<blank drawing, "
            "output=<path>, title=<t>>; add=<add an entity, "
            "kind=<line|circle|arc|rectangle|polyline|text>, x=<n>, "
            "y=<n>, width=<n>, height=<n>, radius=<n>, text=<t>>; "
            "move=<move entities, nodes=<id1,id2>, dx=<n>, dy=<n>>; "
            "rotate=<rotate entities, nodes=<ids>, x=<cx>, y=<cy>, "
            "angle=<degrees>>; scale=<scale entities, nodes=<ids>, "
            "x=<cx>, y=<cy>, factor=<n>>; constrain=<add a "
            "constraint, kind=<coincident|horizontal|vertical|"
            "parallel|perpendicular|tangent|equal|distance_aligned|"
            "distance_horizontal|distance_vertical|angular|radius|"
            "diameter|fix>, nodes=<id:sub,id:sub>, value=<n>>; "
            "solve=<solve the sketch's constraints>; dimension=<add "
            "a measured dimension, kind=<aligned|angular|radius|"
            "diameter>, nodes=<id:sub,id:sub>, x=<n>, y=<n>>; "
            "draft=<run one typed command, command=<line|circle|"
            "arc|trim|extend|offset|fillet|chamfer|mirror|array|"
            "move|rotate|scale|erase>, params=<dict>>; render=<render "
            "to PNG, sources=[path], output=<path.png>, width=<w>, "
            "height=<h>>; import=<import a DXF drawing, "
            "sources=[path.dxf], output=<path.cadcraft>>; export=<"
            "export to DXF, sources=[path], output=<path.dxf>>; "
            "parity=<run the machine-checked parity TOML>; "
            "attribution=<verify the SHA-256 attribution DB>. "
            "action=<inspect|create|add|move|rotate|scale|constrain|"
            "solve|dimension|draft|render|import|export|parity|"
            "attribution>; sources=<list of .cadcraft/.dxf paths>; "
            "output=<path to write>."
        ),
        capability=Capability.FS_WRITE,
    )
    def cadcraft_tool(action: str = "inspect",
                      sources: list[str] | None = None,
                      output: str = "", kind: str = "line",
                      x: float = 0.0, y: float = 0.0,
                      width: float = 0.0, height: float = 0.0,
                      radius: float = 0.0, text: str = "",
                      node: str = "",
                      nodes: str | list[str] | None = None,
                      dx: float = 0.0, dy: float = 0.0,
                      angle: float = 0.0, factor: float = 1.0,
                      value: float | None = None,
                      command: str = "",
                      params: dict | None = None,
                      title: str = "",
                      ) -> dict[str, Any]:
        action = (action or "inspect").lower()
        if action not in _ACTIONS:
            raise ValueError(f"unknown cadcraft action {action!r}; "
                             f"use one of {', '.join(_ACTIONS)}")
        sources = list(sources or [])
        if action == "parity":
            result = run_cad_parity()
            result.setdefault("ok", not result.get("failed"))
            failed = result["failed"]
            result["reply"] = (
                f"cadcraft parity: {result['passed']} passed, "
                f"{len(failed)} failed"
                + (f" ({', '.join(failed)})" if failed else "") + ".")
            return result
        if action == "attribution":
            result = verify_cad_attribution()
            result.setdefault("ok", not result.get("failed"))
            failed = result["failed"]
            result["reply"] = (
                f"cadcraft attribution: {result['checked']} verified, "
                f"{len(failed)} failed, {len(result['skipped'])} skipped, "
                f"{result['noted']} noted.")
            return result
        if action == "create":
            doc = CadDocument.blank(title=title or "Untitled")
            if not output:
                raise ValueError("cadcraft create needs output=<path>")
            target = _save(doc, sources, output)
            return {"output": str(target), "entities": 0,
                    "reply": f"created blank drawing at {target}."}
        if action == "import":
            if not sources:
                raise ValueError("cadcraft import needs sources=[path.dxf]")
            path = Path(sources[0])
            if not path.is_file():
                raise ValueError(f"cadcraft source not found: {path}")
            try:
                doc = import_drawing(path.name, path.read_bytes())
            except CadError as exc:
                raise ValueError(str(exc)) from exc
            if not output:
                raise ValueError("cadcraft import needs output=<path>")
            target = _save(doc, sources, output)
            return {"output": str(target),
                    "entities": doc.entity_count(),
                    "reply": (f"imported {path} as {target} "
                              f"({doc.entity_count()} entities).")}
        doc, path = _load(sources)
        editor = CadEditor(doc)
        if action == "inspect":
            bounds = doc.bounds()
            return {"title": doc.title, "entities": doc.entity_count(),
                    "constraints": doc.constraint_count(),
                    "layers": [layer.name for layer in doc.layers],
                    "bounds": list(bounds) if bounds else None,
                    "dof": dof_report(doc),
                    "reply": (f"{path}: CAD drawing, "
                              f"{doc.entity_count()} entities, "
                              f"{doc.constraint_count()} constraints, "
                              f"{len(doc.layers)} layers.")}
        if action == "solve":
            try:
                report = solve(doc)
            except CadError as exc:
                raise ValueError(str(exc)) from exc
            target = _save(doc, sources, output)
            report["output"] = str(target)
            report["reply"] = (
                f"solved {path}: converged={report['converged']}, "
                f"status={report['status']}, dof={report['dof']}, "
                f"max residual={report['max_residual']:.2e}.")
            return report
        if action == "render":
            if not output:
                raise ValueError("cadcraft render needs output=<path>")
            png = render_document(doc, width=int(width) or 800,
                                  height=int(height) or 600)
            target = Path(output)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(png)
            return {"output": str(target), "entities": doc.entity_count(),
                    "reply": f"rendered {path} to {target}."}
        if action == "add":
            if kind == "line":
                item = editor.add_line((x, y), (x + width, y + height))
            elif kind == "circle":
                item = editor.add_circle((x, y), radius)
            elif kind == "arc":
                item = editor.add_arc((x, y), radius, 0.0, 90.0)
            elif kind == "rectangle":
                item = editor.add_polyline(
                    [(x, y), (x + width, y), (x + width, y + height),
                     (x, y + height)], closed=True)
            elif kind == "polyline":
                item = editor.add_polyline([(x, y),
                                            (x + width, y + height)])
            elif kind == "text":
                item = editor.add_text((x, y), text or "Text",
                                       height or 2.5)
            else:
                raise ValueError(f"unknown cadcraft add kind {kind!r}")
            target = _save(doc, sources, output)
            return {"item": item, "output": str(target),
                    "reply": f"added {kind} {item} to {target}."}
        if action == "move":
            ids = _split_ids(nodes) or ([node] if node else [])
            if not ids:
                raise ValueError("cadcraft move needs nodes=<ids>")
            editor.move(ids, dx, dy)
            target = _save(doc, sources, output)
            return {"items": ids, "output": str(target),
                    "reply": f"moved {len(ids)} entities in {target}."}
        if action == "rotate":
            ids = _split_ids(nodes) or ([node] if node else [])
            if not ids:
                raise ValueError("cadcraft rotate needs nodes=<ids>")
            editor.rotate(ids, (x, y), angle)
            target = _save(doc, sources, output)
            return {"items": ids, "output": str(target),
                    "reply": f"rotated {len(ids)} entities in {target}."}
        if action == "scale":
            ids = _split_ids(nodes) or ([node] if node else [])
            if not ids:
                raise ValueError("cadcraft scale needs nodes=<ids>")
            editor.scale(ids, (x, y), factor)
            target = _save(doc, sources, output)
            return {"items": ids, "output": str(target),
                    "reply": f"scaled {len(ids)} entities in {target}."}
        if action == "constrain":
            refs = _refs(nodes)
            if not refs:
                raise ValueError("cadcraft constrain needs nodes=<refs>")
            try:
                cid = editor.constrain(kind, refs, value)
            except CadError as exc:
                raise ValueError(str(exc)) from exc
            target = _save(doc, sources, output)
            return {"constraint": cid, "output": str(target),
                    "reply": f"added {kind} constraint {cid} in {target}."}
        if action == "dimension":
            refs = _refs(nodes)
            if not refs:
                raise ValueError("cadcraft dimension needs nodes=<refs>")
            try:
                dim = editor.add_dimension(kind, refs, (x, y))
            except CadError as exc:
                raise ValueError(str(exc)) from exc
            target = _save(doc, sources, output)
            return {"dimension": dim.id, "value": dim.value,
                    "output": str(target),
                    "reply": (f"added {kind} dimension {dim.id} "
                              f"({dim.value:g}) in {target}.")}
        if action == "draft":
            if not command:
                raise ValueError("cadcraft draft needs command=<name>")
            session = CommandSession(doc)
            try:
                result = session.execute(command, params or {})
            except CadError as exc:
                raise ValueError(str(exc)) from exc
            target = _save(doc, sources, output)
            result["output"] = str(target)
            result["reply"] = (f"ran {command} in {target}: "
                               f"created {result['created']}.")
            return result
        if action == "export":
            if not output:
                raise ValueError("cadcraft export needs output=<path>")
            target = Path(output)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(export_dxf(doc))
            return {"output": str(target), "entities": doc.entity_count(),
                    "reply": f"exported {path} to DXF at {target}."}
        raise ValueError(f"unknown cadcraft action {action!r}")


# ── Wave 161: composed parity query ───────────────────────────────
# One query surface over the same CadDocument/CadEditor/solver/
# renderer organ the brain tool routes to — no second codec/editor.
# Reads page rows; writes delegate exactly, save to named output.
# With home, paths confine to <home>/workspace.

import math as _math

CADCRAFT_QUERY_ACTIONS = (
    "status", "home", "actions", "kinds", "constraints", "commands",
    "inspect", "entities", "layers", "blocks", "text", "dof",
    "create", "add", "move", "rotate", "scale", "constrain",
    "solve", "dimension", "draft", "render", "import", "export",
    "parity", "attribution",
)
_CQ_READS = ("status", "home", "actions", "kinds", "constraints",
             "commands", "inspect", "entities", "layers", "blocks",
             "text", "dof", "parity", "attribution")
_CQ_WRITES = ("create", "add", "move", "rotate", "scale",
              "constrain", "solve", "dimension", "draft", "render",
              "import", "export")
_CQ_KINDS = ("line", "circle", "arc", "rectangle", "polyline",
             "text", "ellipse", "point")
_CQ_CONSTRAINTS = ("coincident", "collinear", "concentric", "fix",
                   "parallel", "perpendicular", "horizontal",
                   "vertical", "tangent", "smooth", "symmetric",
                   "equal", "distance_aligned",
                   "distance_horizontal", "distance_vertical",
                   "angular", "radius", "diameter")
_CQ_COMMANDS = ("line", "circle", "arc", "trim", "extend",
                "offset", "fillet", "chamfer", "mirror", "array",
                "move", "rotate", "scale", "erase")
_CQ_DIMS = ("aligned", "angular", "radius", "diameter")
_CQ_PROVENANCE = ("local CAD organ (nomorals.media.cad, .cadcraft "
                  "codec + constraint solver + renderer, offline); "
                  "DXF import/export via the same organ")


def _cq_err(message, *, kind="bad_input", action=""):
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "provenance": _CQ_PROVENANCE}


def _cq_page(rows, limit, offset):
    page = rows[offset:offset + limit]
    return {"count": len(page), "total": len(rows),
            "has_more": offset + len(page) < len(rows),
            "limit": limit, "offset": offset}


def _cq_catalogue():
    detail = {
        "status": "organ + actions named, no file touched",
        "home": "same as status, plain-words entry",
        "actions": "paged action catalogue",
        "kinds": "paged add kinds",
        "constraints": "paged constraint kinds",
        "commands": "paged draft commands",
        "inspect": "counts, layers, bounds, dof of a drawing",
        "entities": "paged entities",
        "layers": "paged layers",
        "blocks": "paged blocks",
        "text": "paged text entities",
        "dof": "degrees-of-freedom report",
        "create": "blank drawing at output",
        "add": "add entity, saved to output",
        "move": "move entities, saved to output",
        "rotate": "rotate entities, saved to output",
        "scale": "scale entities, saved to output",
        "constrain": "add constraint, saved to output",
        "solve": "solve constraints, saved to output",
        "dimension": "add measured dimension, saved to output",
        "draft": "run typed draft command, saved to output",
        "render": "render to PNG output (width/height honoured)",
        "import": "import DXF/DWG to .cadcraft output",
        "export": "export drawing to DXF output",
        "parity": "machine-checked parity cases, paged",
        "attribution": "SHA-256 attribution entries, paged",
    }
    return [{"name": n, "detail": detail[n],
             "write": n in _CQ_WRITES}
            for n in CADCRAFT_QUERY_ACTIONS]


def _cq_resolve(raw, home, *, field, action):
    path = Path(raw).expanduser()
    if home:
        workspace = (Path(home).expanduser() / "workspace").resolve()
        if not path.is_absolute():
            path = workspace / path
        path = path.resolve()
        if workspace not in path.parents and path != workspace:
            return None, _cq_err(
                f"{field} escapes the workspace: {raw!r}",
                action=action)
    return path, None


def cadcraft_query(action="status", *, home="", source="",
                   output="", kind="line", x=0.0, y=0.0, width=0.0,
                   height=0.0, radius=0.0, text="", node="",
                   nodes=None, dx=0.0, dy=0.0, angle=0.0,
                   factor=1.0, value=None, command="",
                   params=None, title="", render_width=800,
                   render_height=600, limit=20, offset=0):
    """Composed cadcraft surface; validation before file touch."""
    if not isinstance(action, str):
        return _cq_err("action must be a string")
    action = (action or "status").strip().lower()
    if action not in CADCRAFT_QUERY_ACTIONS:
        return _cq_err(
            f"unknown cadcraft action {action!r} — one of "
            f"{', '.join(CADCRAFT_QUERY_ACTIONS)}", action=action)
    for name, val in (("limit", limit), ("offset", offset),
                      ("render_width", render_width),
                      ("render_height", render_height)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _cq_err(f"{name} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _cq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if render_width < 1 or render_height < 1:
        return _cq_err("render_width/render_height must be >= 1",
                       action=action)
    for name, val in (("x", x), ("y", y), ("width", width),
                      ("height", height), ("radius", radius),
                      ("dx", dx), ("dy", dy), ("angle", angle),
                      ("factor", factor)):
        if isinstance(val, bool) or not isinstance(val, (int, float)) \
                or not _math.isfinite(val):
            return _cq_err(f"{name} must be a finite number",
                           action=action)
    if value is not None and (isinstance(value, bool)
                              or not isinstance(value, (int, float))
                              or not _math.isfinite(value)):
        return _cq_err("value must be a finite number or null",
                       action=action)
    for name, val in (("home", home), ("source", source),
                      ("output", output), ("kind", kind),
                      ("text", text), ("node", node),
                      ("command", command), ("title", title)):
        if val is not None and not isinstance(val, str):
            return _cq_err(f"{name} must be a string", action=action)
    if nodes is not None and not isinstance(nodes, (str, list)):
        return _cq_err("nodes must be a string or list",
                       action=action)
    if isinstance(nodes, list) and not all(
            isinstance(n, str) for n in nodes):
        return _cq_err("nodes entries must be strings",
                       action=action)
    if params is not None and not isinstance(params, dict):
        return _cq_err("params must be an object", action=action)
    kind = (kind or "line").strip().lower()
    command = (command or "").strip().lower()
    home = (home or "").strip(); source = (source or "").strip()
    output = (output or "").strip()
    if action == "add" and kind not in _CQ_KINDS:
        return _cq_err(f"kind must be one of {', '.join(_CQ_KINDS)}",
                       action=action)
    if action == "constrain" and kind not in _CQ_CONSTRAINTS:
        return _cq_err(
            f"constraint kind must be one of "
            f"{', '.join(_CQ_CONSTRAINTS)}", action=action)
    if action == "dimension" and kind not in _CQ_DIMS:
        return _cq_err(
            f"dimension kind must be one of {', '.join(_CQ_DIMS)}",
            action=action)
    if action == "draft" and command not in _CQ_COMMANDS:
        return _cq_err(
            f"command must be one of {', '.join(_CQ_COMMANDS)}",
            action=action)
    if action in ("add",) and kind in ("circle", "arc") \
            and radius <= 0:
        return _cq_err(f"{kind} needs radius > 0", action=action)
    if action == "scale" and factor == 0:
        return _cq_err("scale factor must be non-zero",
                       action=action)
    needs_source = action not in (
        "status", "home", "actions", "kinds", "constraints",
        "commands", "create", "parity", "attribution")
    if needs_source and not source:
        return _cq_err(f"{action} needs source=<drawing path>",
                       action=action)
    if action in _CQ_WRITES and not output:
        return _cq_err(f"{action} needs output=<path>",
                       action=action)
    if action in _CQ_WRITES and action not in ("render", "export") \
            and not output.lower().endswith(".cadcraft"):
        return _cq_err("output must end in .cadcraft",
                       action=action)
    if action == "render" and not output.lower().endswith(".png"):
        return _cq_err("render output must end in .png",
                       action=action)
    if action == "export" and not output.lower().endswith(".dxf"):
        return _cq_err("export output must end in .dxf",
                       action=action)
    if action in ("move", "rotate", "scale", "constrain",
                  "dimension") and not (_split_ids(nodes) or node):
        return _cq_err(f"{action} needs nodes=<ids>",
                       action=action)

    base = {"ok": True, "action": action,
            "actions": list(CADCRAFT_QUERY_ACTIONS),
            "post_only": list(_CQ_WRITES),
            "provenance": _CQ_PROVENANCE}
    if action in ("status", "home"):
        return {**base, "kinds": list(_CQ_KINDS),
                "constraints": list(_CQ_CONSTRAINTS),
                "commands": list(_CQ_COMMANDS),
                "note": ("give a workspace .cadcraft/.dxf: "
                         "inspect/entities/layers/blocks/text/dof "
                         "read it paged; create/add/move/rotate/"
                         "scale/constrain/solve/dimension/draft/"
                         "render/import/export write named output")}
    if action == "actions":
        cat = _cq_catalogue()
        return {**base, "catalogue": cat[offset:offset + limit],
                **_cq_page(cat, limit, offset)}
    for act, vals, key in (("kinds", _CQ_KINDS, "kinds"),
                           ("constraints", _CQ_CONSTRAINTS,
                            "constraints"),
                           ("commands", _CQ_COMMANDS, "commands")):
        if action == act:
            rows = [{"kind": v} for v in vals]
            return {**base, key: rows[offset:offset + limit],
                    **_cq_page(rows, limit, offset)}
    if action == "parity":
        result = run_cad_parity()
        cases = list(result.get("cases") or [])
        return {**base, "passed": result.get("passed"),
                "failed": result.get("failed"),
                "cases": cases[offset:offset + limit],
                **_cq_page(cases, limit, offset)}
    if action == "attribution":
        result = verify_cad_attribution()
        entries = list(result.get("entries") or [])
        return {**base, "checked": result.get("checked"),
                "failed": result.get("failed"),
                "skipped": result.get("skipped"),
                "entries": entries[offset:offset + limit],
                **_cq_page(entries, limit, offset)}

    out_path = None
    if action in _CQ_WRITES:
        out_path, err = _cq_resolve(output, home, field="output",
                                    action=action)
        if err:
            return err
    if action == "create":
        doc = CadDocument.blank(title=title or "Untitled")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        saved = to_document_bytes(doc)
        out_path.write_bytes(saved)
        return {**base, "output": str(out_path), "entities": 0,
                "title": doc.title, "size_after": len(saved)}

    src_path, err = _cq_resolve(source, home, field="source",
                                action=action)
    if err:
        return err
    if not src_path.is_file():
        return _cq_err(f"no such file: {source}", kind="not_found",
                       action=action)
    original = src_path.read_bytes()
    try:
        if src_path.suffix.lower() in (".dxf", ".dwg"):
            doc = import_drawing(src_path.name, original)
        else:
            doc = parse_document(original)
    except Exception as exc:
        return _cq_err(f"not a readable drawing: {exc}",
                       action=action)
    if action == "import":
        out_path.parent.mkdir(parents=True, exist_ok=True)
        saved = to_document_bytes(doc)
        out_path.write_bytes(saved)
        return {**base, "source": str(src_path),
                "output": str(out_path),
                "entities": doc.entity_count(),
                "size_before": len(original),
                "size_after": len(saved)}
    data = doc.to_dict()
    if action in _CQ_READS:
        common = {**base, "source": str(src_path),
                  "size_bytes": len(original),
                  "title": doc.title, "units": doc.units}
        if action == "inspect":
            bounds = doc.bounds()
            return {**common, "entities": doc.entity_count(),
                    "constraints": doc.constraint_count(),
                    "layers": len(doc.layers),
                    "blocks": len(data.get("blocks") or []),
                    "bounds": list(bounds) if bounds else None,
                    "dof": dof_report(doc)}
        if action == "dof":
            return {**common, "dof": dof_report(doc),
                    "entities": doc.entity_count(),
                    "constraints": doc.constraint_count()}
        rows_map = {
            "entities": data.get("entities") or [],
            "layers": data.get("layers") or [],
            "blocks": data.get("blocks") or [],
            "text": [e for e in (data.get("entities") or [])
                     if e.get("kind") == "text"],
        }
        rows = rows_map[action]
        return {**common, action: rows[offset:offset + limit],
                **_cq_page(rows, limit, offset)}

    if action == "render":
        try:
            png = render_document(doc, width=render_width,
                                  height=render_height)
        except Exception as exc:
            return _cq_err(str(exc), action=action)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(png)
        return {**base, "source": str(src_path),
                "output": str(out_path),
                "width": render_width, "height": render_height,
                "entities": doc.entity_count(),
                "size_after": len(png)}
    if action == "export":
        try:
            blob = export_dxf(doc)
        except Exception as exc:
            return _cq_err(str(exc), kind="upstream", action=action)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(blob)
        return {**base, "source": str(src_path),
                "output": str(out_path),
                "entities": doc.entity_count(),
                "size_before": len(original),
                "size_after": len(blob)}

    editor = CadEditor(doc)
    detail = {}
    try:
        if action == "add":
            if kind == "line":
                item = editor.add_line((x, y), (x + width, y + height))
            elif kind == "circle":
                item = editor.add_circle((x, y), radius)
            elif kind == "arc":
                item = editor.add_arc((x, y), radius, 0.0, 90.0)
            elif kind == "rectangle":
                item = editor.add_polyline(
                    [(x, y), (x + width, y), (x + width, y + height),
                     (x, y + height)], closed=True)
            elif kind == "polyline":
                item = editor.add_polyline([(x, y),
                                            (x + width, y + height)])
            elif kind == "ellipse":
                item = editor.add_ellipse(
                    (x, y), (x + (width or radius or 1.0), y),
                    (height / width) if width and height else 0.5)
            elif kind == "point":
                item = editor.add_point((x, y))
            else:
                item = editor.add_text((x, y), text or "Text",
                                       height or 2.5)
            detail.update({"item": item, "kind": kind})
        elif action in ("move", "rotate", "scale"):
            ids = _split_ids(nodes) or [node]
            if action == "move":
                editor.move(ids, dx, dy)
            elif action == "rotate":
                editor.rotate(ids, (x, y), angle)
            else:
                editor.scale(ids, (x, y), factor)
            detail["items"] = ids
        elif action == "constrain":
            detail["constraint"] = editor.constrain(
                kind, _refs(nodes) or _refs(node), value)
            detail["kind"] = kind
        elif action == "dimension":
            dim = editor.add_dimension(
                kind, _refs(nodes) or _refs(node), (x, y))
            detail.update({"dimension": dim.id,
                           "value": dim.value, "kind": kind})
        elif action == "solve":
            detail.update(solve(doc))
        elif action == "draft":
            detail.update(
                CommandSession(doc).execute(command, params or {}))
            detail["command"] = command
    except Exception as exc:
        return _cq_err(str(exc), action=action)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    saved = to_document_bytes(doc)
    out_path.write_bytes(saved)
    return {**base, "source": str(src_path),
            "output": str(out_path),
            "entities": doc.entity_count(),
            "constraints": doc.constraint_count(),
            "size_before": len(original),
            "size_after": len(saved), **detail}


def format_cadcraft_query(out):
    """Plain-words rendering, same on Telegram and WhatsApp."""
    if not out.get("ok"):
        return f"Cadcraft: {out.get('error', 'failed')}"
    action = out.get("action")
    if action in ("status", "home"):
        return ("Cadcraft (CAD): " + ", ".join(out["actions"])
                + ". " + out["note"])
    if action == "actions":
        return "\n".join(f"{r['name']}: {r['detail']}"
                         for r in out["catalogue"])
    if action in ("kinds", "constraints", "commands"):
        return f"{action}: " + ", ".join(
            r["kind"] for r in out[action])
    if action == "inspect":
        return (f"{out.get('title') or out.get('source')}: "
                f"{out['entities']} entit(ies), "
                f"{out['constraints']} constraint(s), "
                f"{out['layers']} layer(s), bounds "
                f"{out.get('bounds')}.")
    if action == "entities":
        return "\n".join(
            f"{r.get('id')}: {r.get('kind')} "
            f"layer={r.get('layer')}"
            for r in out["entities"]) or "No entities on this page."
    if action == "layers":
        return "\n".join(
            f"{r.get('name')}: {r.get('color')} "
            f"visible={r.get('visible')}"
            for r in out["layers"]) or "No layers."
    if action == "blocks":
        return "\n".join(str(r) for r in out["blocks"]) \
            or "No blocks."
    if action == "text":
        return "\n".join(r.get("text", "") for r in out["text"]) \
            or "No text on this page."
    if action == "dof":
        return f"DOF: {out['dof']}"
    if action == "parity":
        return (f"Cadcraft parity: {out['passed']} passed, "
                f"{out['failed']} failed.")
    if action == "attribution":
        return (f"Cadcraft attribution: {out['checked']} "
                f"verified, {out['failed']} failed, "
                f"{out['skipped']} skipped.")
    if action == "create":
        return f"Created blank drawing at {out['output']}."
    if action == "render":
        return (f"Rendered {out['width']}x{out['height']} PNG "
                f"to {out['output']}.")
    if action == "solve":
        return (f"Solved: converged={out.get('converged')}, "
                f"status={out.get('status')}, dof={out.get('dof')}; "
                f"saved to {out['output']}.")
    return (f"Cadcraft {action} done; saved to "
            f"{out.get('output', '')} "
            f"({out.get('size_before', 0)} → "
            f"{out.get('size_after', 0)} bytes).")
