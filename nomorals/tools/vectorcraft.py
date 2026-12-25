"""VectorCraft: open, read, edit, render and save real SVG vector
art (VectorCraft port of storytold/vectorcraft — an open-source
vector art tool in pure Rust).

A thin surface over :mod:`nomorals.media.vector` — the organ owns
the SVG codec, the document model, the boolean engine and the
rasterizer; the tool only routes arguments and shapes the reply.
Pure local work, stdlib + PIL, no upload, no retention. Writes
output files, so FS_WRITE.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..media.vector import (
    Affine,
    VectorDocument,
    VectorEditor,
    render_document,
)
from ..media.vector import (
    run_parity as run_vectorcraft_parity,
)
from ..media.vector import (
    verify_attribution as verify_vectorcraft_attribution,
)

__all__ = ["register", "vectorcraft_query",
           "format_vectorcraft_query", "VECTORCRAFT_QUERY_ACTIONS"]

_ACTIONS = ("inspect", "create", "add", "style", "transform",
            "group", "boolean", "render", "parity", "attribution")


def _split_ids(value: str | list[str] | None) -> list[str]:
    if not value:
        return []
    if isinstance(value, list):
        return [str(v) for v in value]
    return [part.strip() for part in value.split(",") if part.strip()]


def _vectorcraft_run(action: str = "inspect",
                     sources: list[str] | None = None,
                     output: str = "", kind: str = "rect",
                     x: float = 0.0, y: float = 0.0,
                     width: float = 0.0, height: float = 0.0,
                     r: float = 0.0, text: str = "",
                     d: str = "", fill: str = "",
                     stroke: str = "", stroke_width: float = 0.0,
                     opacity: float = -1.0, node: str = "",
                     dx: float = 0.0, dy: float = 0.0,
                     rotate: float = 0.0, scale: float = 0.0,
                     nodes: str | list[str] | None = None,
                     name: str = "", op: str = "union",
                     a: str = "", b: str = "",
                     title: str = "") -> dict[str, Any]:
    """Exact organ the brain tool runs; query delegates here."""
    action = (action or "inspect").lower()
    if action not in _ACTIONS:
        raise ValueError(f"unknown vectorcraft action {action!r}; "
                         f"use one of {', '.join(_ACTIONS)}")
    sources = list(sources or [])
    if action == "inspect":
        if not sources:
            raise ValueError("vectorcraft inspect needs a source "
                             ".svg")
        summary = VectorDocument.from_bytes(
            Path(sources[0]).read_bytes()).to_dict()
        summary["reply"] = (
            f"{sources[0]}: .svg, {summary['nodes']} node(s), "
            f"{len(summary['layers'])} layer(s), "
            f"{len(summary['gradients'])} gradient(s).")
        return summary
    if action == "parity":
        result = run_vectorcraft_parity()
        result.setdefault("ok", not result.get("failed"))
        failed = [c["id"] for c in result["cases"]
                  if c["status"] == "fail"]
        result["reply"] = (
            f"vectorcraft parity: {result['passed']} passed, "
            f"{result['failed']} failed"
            + (f" ({', '.join(failed)})" if failed else "") + ".")
        return result
    if action == "attribution":
        result = verify_vectorcraft_attribution()
        result.setdefault("ok", not result.get("failed"))
        result["reply"] = (
            f"vectorcraft attribution: {result['checked']} "
            f"verified, {result['failed']} failed, "
            f"{result['skipped']} skipped (clone not on disk).")
        return result
    if action == "create":
        if not output:
            raise ValueError("vectorcraft create needs output=<path>")
        editor = VectorEditor.create(
            width or 800.0, height or 600.0, title=title)
        saved = editor.save()
        out_path = Path(output).expanduser()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(saved)
        return {"ok": True, "output": str(out_path),
                "nodes": 0, "size_after": len(saved),
                "reply": f"created blank .svg at {out_path}."}
    if action == "render":
        if not sources:
            raise ValueError("vectorcraft render needs a source "
                             ".svg")
        if not output:
            raise ValueError("vectorcraft render needs output=<path>")
        doc = VectorDocument.from_bytes(
            Path(sources[0]).read_bytes())
        png = render_document(doc, scale=scale or 1.0)
        out_path = Path(output).expanduser()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(png)
        return {"ok": True, "output": str(out_path),
                "size_after": len(png),
                "reply": f"rendered {sources[0]} to {out_path} "
                         f"({len(png)} bytes)."}
    if not sources:
        raise ValueError(f"vectorcraft {action} needs a source .svg")
    if not output:
        raise ValueError(f"vectorcraft {action} needs output=<path>")
    original = Path(sources[0]).read_bytes()
    editor = VectorEditor.from_bytes(original)
    if action == "add":
        kind = (kind or "rect").lower()
        if kind == "rect":
            node_id = editor.add_rect(x, y, width, height,
                                      fill=fill or "#000000")
        elif kind == "circle":
            node_id = editor.add_circle(x, y, r,
                                        fill=fill or "#000000")
        elif kind == "ellipse":
            node_id = editor.add_ellipse(x, y, width, height,
                                         fill=fill or "#000000")
        elif kind == "line":
            node_id = editor.add_line(x, y, width, height,
                                      stroke=stroke or "#000000")
        elif kind == "polygon":
            node_id = editor.add_polygon(
                [(x, y), (x + width, y),
                 (x + width / 2, y + height)],
                fill=fill or "#000000")
        elif kind == "path":
            if not d:
                raise ValueError("vectorcraft add path needs d=<data>")
            node_id = editor.add_path(d, fill=fill or "#000000")
        elif kind == "text":
            node_id = editor.add_text(x, y, text,
                                      fill=fill or "#000000")
        else:
            raise ValueError(
                f"vectorcraft add kind {kind!r}; use rect, circle, "
                "ellipse, line, polygon, path or text")
        detail = f"added {kind} {node_id}"
    elif action == "style":
        if not node:
            raise ValueError("vectorcraft style needs node=<id>")
        if fill:
            editor.set_fill(node, fill)
        if stroke:
            editor.set_stroke(
                node, stroke,
                width=stroke_width if stroke_width > 0 else None)
        if opacity >= 0.0:
            editor.set_opacity(node, opacity)
        detail = f"restyled node {node}"
        node_id = node
    elif action == "transform":
        if not node:
            raise ValueError("vectorcraft transform needs node=<id>")
        affine = Affine.identity()
        if rotate:
            affine = Affine.rotate(rotate)
        if scale:
            affine = Affine.scale(scale) * affine
        affine = Affine.translate(dx, dy) * affine
        editor.transform(node, affine)
        detail = f"transformed node {node}"
        node_id = node
    elif action == "group":
        ids = _split_ids(nodes)
        if len(ids) < 2:
            raise ValueError(
                "vectorcraft group needs nodes=<id1,id2>")
        node_id = editor.group(ids, name=name or "Group")
        detail = f"grouped {len(ids)} nodes into {node_id}"
    elif action == "boolean":
        if not a or not b:
            raise ValueError(
                "vectorcraft boolean needs a=<id> and b=<id>")
        result_ids = editor.apply_boolean(op, a, b)
        detail = (f"boolean {op} on {a} and {b}: "
                  f"{len(result_ids)} result node(s)")
        node_id = result_ids[0] if result_ids else ""
    else:  # pragma: no cover - guarded by _ACTIONS above
        raise ValueError(f"unknown vectorcraft action {action!r}")
    saved = editor.save()
    out_path = Path(output).expanduser()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(saved)
    result: dict[str, Any] = {
        "ok": True, "output": str(out_path),
        "nodes": len(editor.document.all_nodes()),
        "size_before": len(original),
        "size_after": len(saved),
        "reply": f"{detail}; saved to {out_path}."}
    if action in ("add", "group", "boolean"):
        result["node"] = node_id
    return result


def register(registry: Any) -> None:
    """Attach the vectorcraft family to a registry."""
    @registry.register(
        "vectorcraft",
        description=(
            "Open, read, edit, render and save real SVG vector art, "
            "local and uncapped — inspect layers, shapes, paths, "
            "gradients and text; add rectangles, circles, ellipses, "
            "lines, polygons, paths and text; restyle fills, strokes "
            "and opacity; transform, group and ungroup; boolean "
            "union, intersection, difference and xor on shapes; "
            "render to a real PNG. Edits preserve the untouched "
            "nodes. VectorCraft actions (vector document model + "
            "fidelity-preserving edits + rasterizer): "
            "inspect=<read the document inventory, sources=[path]>; "
            "create=<blank document, output=<path>, width=<w>, "
            "height=<h>, title=<t>>; add=<add a shape, "
            "kind=<rect|circle|ellipse|line|polygon|path|text>, "
            "x=<n>, y=<n>, width=<n>, height=<n>, r=<n>, text=<t>, "
            "d=<path data>, fill=<color>>; style=<restyle a node, "
            "node=<id>, fill=<color>, stroke=<color>, "
            "stroke_width=<n>, opacity=<0..1>>; transform=<move a "
            "node, node=<id>, dx=<n>, dy=<n>, rotate=<deg>, "
            "scale=<n>>; group=<group nodes, nodes=<id1,id2>, "
            "name=<n>>; boolean=<boolean op, op=<union|intersection|"
            "difference|xor>, a=<id>, b=<id>>; render=<render to PNG, "
            "sources=[path], output=<path.png>, scale=<n>>; "
            "parity=<run the machine-checked parity TOML>; "
            "attribution=<verify the SHA-256 attribution DB>. "
            "action=<inspect|create|add|style|transform|group|"
            "boolean|render|parity|attribution>; sources=<list of "
            ".svg paths>; output=<path to write>."
        ),
        capability=Capability.FS_WRITE,
    )
    def vectorcraft_tool(action: str = "inspect",
                         sources: list[str] | None = None,
                         output: str = "", kind: str = "rect",
                         x: float = 0.0, y: float = 0.0,
                         width: float = 0.0, height: float = 0.0,
                         r: float = 0.0, text: str = "",
                         d: str = "", fill: str = "",
                         stroke: str = "", stroke_width: float = 0.0,
                         opacity: float = -1.0, node: str = "",
                         dx: float = 0.0, dy: float = 0.0,
                         rotate: float = 0.0, scale: float = 0.0,
                         nodes: str | list[str] | None = None,
                         name: str = "", op: str = "union",
                         a: str = "", b: str = "",
                         title: str = ""
                         ) -> dict[str, Any]:
        return _vectorcraft_run(
            action=action, sources=sources, output=output,
            kind=kind, x=x, y=y, width=width, height=height,
            r=r, text=text, d=d, fill=fill, stroke=stroke,
            stroke_width=stroke_width, opacity=opacity,
            node=node, dx=dx, dy=dy, rotate=rotate, scale=scale,
            nodes=nodes, name=name, op=op, a=a, b=b, title=title)


# --- Wave 165: composed parity query -------------------------------------
# Same organ the brain tool runs (SVG codec + document model + boolean
# engine + rasterizer), composed into a paged, validated query +
# plain-words format so TG/WA/endpoint share one surface. No second
# vector editor, no second document store.

VECTORCRAFT_QUERY_ACTIONS = (
    "status", "home", "actions", "kinds", "ops", "inspect",
    "layers", "nodes", "gradients", "parity", "attribution",
    "create", "add", "style", "transform", "group", "boolean",
    "render",
)
_VC_CATALOGUE = (
    ("status", "actions/kinds/ops named, no file touch"),
    ("home", "same as status"),
    ("actions", "paged action catalogue"),
    ("kinds", "paged add-kind catalogue"),
    ("ops", "paged boolean-op catalogue"),
    ("inspect", "SVG inventory: layers/nodes/by_kind/gradients"),
    ("layers", "paged layer names from an SVG"),
    ("nodes", "paged node-kind counts from an SVG"),
    ("gradients", "paged gradient names from an SVG"),
    ("parity", "machine-checked parity TOML"),
    ("attribution", "verify SHA-256 attribution DB"),
    ("create", "blank .svg document (write)"),
    ("add", "add rect/circle/ellipse/line/polygon/path/text (write)"),
    ("style", "restyle fill/stroke/opacity on a node (write)"),
    ("transform", "translate/rotate/scale a node (write)"),
    ("group", "group two or more nodes (write)"),
    ("boolean", "union/intersection/difference/xor (write)"),
    ("render", "render the SVG to PNG (write)"),
)
_VC_KINDS = (
    ("rect", "rectangle, x/y/width/height"),
    ("circle", "circle, x/y centre and r"),
    ("ellipse", "ellipse, x/y centre, width/height radii"),
    ("line", "line, x/y to width/height endpoint"),
    ("polygon", "triangle polygon, x/y/width/height"),
    ("path", "path, d=<SVG path data>"),
    ("text", "text, x/y and text"),
)
_VC_OPS = (
    ("union", "merge two shapes"),
    ("intersection", "keep the overlap"),
    ("difference", "subtract b from a"),
    ("xor", "keep the non-overlapping parts"),
)
_VC_ADD_KINDS = tuple(n for n, _ in _VC_KINDS)
_VC_PATH_ACTIONS = ("inspect", "layers", "nodes", "gradients",
                    "add", "style", "transform", "group",
                    "boolean", "render")
_VC_WRITE_ACTIONS = ("create", "add", "style", "transform",
                     "group", "boolean", "render")
_VC_PROVENANCE = ("local SVG organ: codec, document model, boolean "
                  "engine, rasterizer; inventory as parsed, "
                  "never invented")


def _vc_err(msg, kind="bad_input", action=""):
    return {"ok": False, "action": action, "error": msg,
            "error_kind": kind, "provenance": _VC_PROVENANCE}


def _vc_page(rows, limit, offset):
    total = len(rows)
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": total,
                  "has_more": offset + len(page) < total,
                  "limit": limit, "offset": offset}


def vectorcraft_query(action="status", *, home="", path="",
                      output="", title="", kind="", op="union",
                      node="", nodes="", a="", b="", text="",
                      d="", fill="", stroke="", name="",
                      x=0.0, y=0.0, width=0.0, height=0.0, r=0.0,
                      dx=0.0, dy=0.0, rotate=0.0, scale=0.0,
                      stroke_width=0.0, opacity=-1.0,
                      limit=20, offset=0, runner=None):
    """Composed vectorcraft surface; validation before any touch.

    ``home`` confines path/output to ``<home>/workspace`` (endpoint
    passes NM_HOME). ``runner(kwargs)`` injectable; default delegates
    to the exact brain-tool organ.
    """
    import math
    import os
    if not isinstance(action, str):
        return _vc_err("action must be a string")
    action = (action or "status").strip().lower()
    if action not in VECTORCRAFT_QUERY_ACTIONS:
        return _vc_err(
            f"unknown vectorcraft action {action!r} — one of "
            f"{', '.join(VECTORCRAFT_QUERY_ACTIONS)}", action=action)
    for nm, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _vc_err(f"{nm} must be an integer", action=action)
    if limit < 1 or offset < 0:
        return _vc_err("limit must be >= 1 and offset >= 0",
                       action=action)
    floats = {}
    for nm, val in (("x", x), ("y", y), ("width", width),
                    ("height", height), ("r", r), ("dx", dx),
                    ("dy", dy), ("rotate", rotate),
                    ("scale", scale),
                    ("stroke_width", stroke_width),
                    ("opacity", opacity)):
        if isinstance(val, bool) \
                or not isinstance(val, (int, float)) \
                or not math.isfinite(val):
            return _vc_err(f"{nm} must be a finite number",
                           action=action)
        floats[nm] = float(val)
    if floats["opacity"] != -1.0 \
            and not 0.0 <= floats["opacity"] <= 1.0:
        return _vc_err("opacity must be 0..1", action=action)
    if floats["stroke_width"] < 0:
        return _vc_err("stroke_width must be >= 0", action=action)
    texts = {}
    for nm, val in (("home", home), ("path", path),
                    ("output", output), ("title", title),
                    ("kind", kind), ("op", op), ("node", node),
                    ("nodes", nodes), ("a", a), ("b", b),
                    ("text", text), ("d", d), ("fill", fill),
                    ("stroke", stroke), ("name", name)):
        if val is not None and not isinstance(val, str):
            return _vc_err(f"{nm} must be a string", action=action)
        texts[nm] = (val or "").strip()
    kind = texts["kind"].lower() or "rect"
    op = texts["op"].lower() or "union"
    if action == "add" and kind not in _VC_ADD_KINDS:
        return _vc_err(f"add kind must be one of {_VC_ADD_KINDS}",
                       action=action)
    if action == "boolean" and op not in dict(_VC_OPS):
        return _vc_err(
            f"boolean op must be one of {tuple(dict(_VC_OPS))}",
            action=action)
    if action in _VC_PATH_ACTIONS and not texts["path"]:
        return _vc_err(f"{action} needs an .svg path",
                       action=action)
    if action in _VC_WRITE_ACTIONS and not texts["output"]:
        return _vc_err(f"{action} needs an output path",
                       action=action)
    if action in _VC_PATH_ACTIONS \
            and not texts["path"].lower().endswith(".svg"):
        return _vc_err(f"{action} path must end .svg",
                       action=action)
    if action in ("create", "add", "style", "transform", "group",
                  "boolean") \
            and not texts["output"].lower().endswith(".svg"):
        return _vc_err(f"{action} output must end .svg",
                       action=action)
    if action == "render" \
            and not texts["output"].lower().endswith(".png"):
        return _vc_err("render output must end .png",
                       action=action)
    if action == "create" and (floats["width"] < 0
                               or floats["height"] < 0):
        return _vc_err("create width/height must be >= 0",
                       action=action)
    if action == "add":
        if kind in ("rect", "ellipse", "polygon") and (
                floats["width"] <= 0 or floats["height"] <= 0):
            return _vc_err(f"add {kind} needs width/height > 0",
                           action=action)
        if kind == "circle" and floats["r"] <= 0:
            return _vc_err("add circle needs r > 0", action=action)
        if kind == "path" and not texts["d"]:
            return _vc_err("add path needs d=<path data>",
                           action=action)
        if kind == "text" and not texts["text"]:
            return _vc_err("add text needs text", action=action)
    if action in ("style", "transform") and not texts["node"]:
        return _vc_err(f"{action} needs a node id", action=action)
    if action == "style" and not (texts["fill"] or texts["stroke"]
                                  or floats["opacity"] >= 0):
        return _vc_err(
            "style needs fill, stroke or opacity", action=action)
    if action == "transform" and not (floats["dx"] or floats["dy"]
                                      or floats["rotate"]
                                      or floats["scale"]):
        return _vc_err(
            "transform needs dx, dy, rotate or scale",
            action=action)
    group_ids = _split_ids(texts["nodes"])
    if action == "group" and (len(group_ids) < 2
                              or len(set(group_ids)) != len(group_ids)):
        return _vc_err(
            "group needs two or more distinct node ids in nodes",
            action=action)
    if action == "boolean":
        if not texts["a"] or not texts["b"]:
            return _vc_err("boolean needs a and b node ids",
                           action=action)
        if texts["a"] == texts["b"]:
            return _vc_err(
                "boolean needs two different nodes", action=action)
    if action == "render" and floats["scale"] < 0:
        return _vc_err("render scale must be >= 0", action=action)
    if texts["home"]:
        base = os.path.realpath(
            os.path.join(texts["home"], "workspace"))
        for nm in ("path", "output"):
            raw = texts[nm]
            if not raw:
                continue
            cand = raw if os.path.isabs(raw) else os.path.join(
                base, raw)
            cand = os.path.realpath(cand)
            if cand != base and not cand.startswith(base + os.sep):
                return _vc_err(f"{nm} path escapes the workspace",
                               action=action)
            texts[nm] = cand
    base_out = {"ok": True, "action": action,
                "provenance": _VC_PROVENANCE}
    if action in ("status", "home"):
        return {**base_out,
                "actions": list(VECTORCRAFT_QUERY_ACTIONS),
                "kinds": list(_VC_ADD_KINDS),
                "ops": [n for n, _ in _VC_OPS],
                "note": "inspect/layers/nodes/gradients read an "
                        ".svg; create/add/style/transform/group/"
                        "boolean/render write."}
    if action in ("actions", "kinds", "ops"):
        src = {"actions": _VC_CATALOGUE, "kinds": _VC_KINDS,
               "ops": _VC_OPS}[action]
        rows = [{"name": n, "detail": dt} for n, dt in src]
        page, meta = _vc_page(rows, limit, offset)
        return {**base_out, "catalogue": page, **meta}
    run = runner or (lambda kw: _vectorcraft_run(**kw))
    organ_action = "inspect" if action in ("layers", "nodes",
                                           "gradients") else action
    kw = {"action": organ_action,
          "sources": [texts["path"]] if texts["path"] else [],
          "output": texts["output"], "kind": kind,
          "x": floats["x"], "y": floats["y"],
          "width": floats["width"], "height": floats["height"],
          "r": floats["r"], "text": texts["text"],
          "d": texts["d"], "fill": texts["fill"],
          "stroke": texts["stroke"],
          "stroke_width": floats["stroke_width"],
          "opacity": floats["opacity"], "node": texts["node"],
          "dx": floats["dx"], "dy": floats["dy"],
          "rotate": floats["rotate"], "scale": floats["scale"],
          "nodes": texts["nodes"], "name": texts["name"],
          "op": op, "a": texts["a"], "b": texts["b"],
          "title": texts["title"]}
    try:
        res = run(kw)
    except FileNotFoundError as exc:
        return _vc_err(f"vectorcraft {action}: {exc}",
                       kind="not_found", action=action)
    except ValueError as exc:
        msg = str(exc)
        return _vc_err(msg,
                       kind="not_found" if "not found" in msg
                       or "no node" in msg else "bad_input", action=action)
    except Exception as exc:  # noqa: BLE001 - honest mapping
        msg = str(exc)
        kind_err = getattr(exc, "kind", "")
        mapped = "not_found" if kind_err == "not_found" \
            or "not found" in msg or "no node" in msg else \
            "bad_input" if kind_err in ("parse",
                                        "invalid_argument",
                                        "unsupported") \
            or "unknown" in msg else "upstream"
        return _vc_err(f"vectorcraft {action} failed: {exc}",
                       kind=mapped, action=action)
    if not isinstance(res, dict):
        return _vc_err(f"vectorcraft {action} returned no result",
                       kind="upstream", action=action)
    if action in ("layers", "nodes", "gradients"):
        if action == "nodes":
            rows = [{"name": str(k), "count_nodes": int(v)}
                    for k, v in sorted(
                        (res.get("by_kind") or {}).items())]
        else:
            rows = [{"name": str(r.get("name", r))
                     if isinstance(r, dict) else str(r),
                     **(r if isinstance(r, dict) else {})}
                    for r in res.get(action) or []]
        page, meta = _vc_page(rows, limit, offset)
        return {**base_out, "items": page, **meta,
                "title": res.get("title", ""),
                "text": str(res.get("reply") or "")}
    if not res.get("ok", True):
        return _vc_err(str(res.get("reply")
                           or f"vectorcraft {action} failed"),
                       kind="upstream", action=action)
    return {**base_out,
            **{k: v for k, v in res.items() if k != "reply"},
            "text": str(res.get("reply") or "")}


def format_vectorcraft_query(out):
    """Plain-words rendering, same on Telegram and WhatsApp."""
    if not out.get("ok"):
        return f"VectorCraft: {out.get('error', 'failed')}"
    action = out.get("action")
    if action in ("status", "home"):
        return ("VectorCraft: " + ", ".join(out["actions"])
                + ". Kinds: " + ", ".join(out["kinds"])
                + ". Boolean ops: " + ", ".join(out["ops"])
                + ". " + out["note"])
    if action in ("actions", "kinds", "ops"):
        return "\n".join(f"{r['name']}: {r['detail']}"
                         for r in out["catalogue"]) \
            or "Nothing on this page."
    if action in ("layers", "nodes", "gradients"):
        lines = []
        for r in out["items"]:
            lines.append(
                f"{r['name']}: {r['count_nodes']}"
                if "count_nodes" in r else r["name"])
        return "\n".join(lines) or f"No {action} on this page."
    return out.get("text") or f"VectorCraft {action}: ok"
