"""DesignCraft: open, read, edit, lay out and render real page
designs (DesignCraft port of storytold/designcraft — an
open-source page and layout design editor in pure Rust).

A thin surface over :mod:`nomorals.media.layout` — the organ owns
the ``.designcraft`` codec, the document model, the flex engine,
the composer, the renderer and the editor; the tool only routes
arguments and shapes the reply. Pure local work, stdlib + PIL, no
upload, no retention. Writes output files, so FS_WRITE.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..media.layout import (
    Fill,
    LayoutDocument,
    LayoutEditor,
    LayoutError,
    Stroke,
    render_page,
)
from ..media.layout import (
    run_parity as run_layout_parity,
)
from ..media.layout import (
    verify_attribution as verify_layout_attribution,
)
from ..media.layout.codec import parse_document, to_document_bytes
from ..media.layout.flex import layout_all

__all__ = ["register", "designcraft_query",
           "format_designcraft_query", "DESIGNCRAFT_QUERY_ACTIONS"]

_ACTIONS = ("inspect", "create", "add", "style", "move", "resize",
            "group", "layout", "render", "guides", "parity",
            "attribution")
_ADD_KINDS = ("rect", "oval", "text")


def _split_ids(value: str | list[str] | None) -> list[str]:
    if not value:
        return []
    if isinstance(value, list):
        return [str(v) for v in value]
    return [part.strip() for part in value.split(",") if part.strip()]


def _load(sources: list[str]) -> tuple[LayoutDocument, Path]:
    if not sources:
        raise ValueError("designcraft needs a source .designcraft file")
    path = Path(sources[0])
    if not path.is_file():
        raise ValueError(f"designcraft source not found: {path}")
    return parse_document(path.read_bytes()), path


def _save(doc: LayoutDocument, sources: list[str],
          output: str) -> Path:
    target = Path(output) if output else Path(sources[0])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(to_document_bytes(doc))
    return target


def _designcraft_run(action: str = "inspect",
                     sources: list[str] | None = None,
                     output: str = "", page: str = "",
                     kind: str = "rect", x: float = 0.0,
                     y: float = 0.0, width: float = 0.0,
                     height: float = 0.0, text: str = "",
                     fill: str = "", stroke: str = "",
                     opacity: float = -1.0, node: str = "",
                     nodes: str | list[str] | None = None,
                     name: str = "", axis: str = "vertical",
                     position: float = 0.0, title: str = "",
                     scale: float = 1.0) -> dict[str, Any]:
    """Exact organ the brain tool runs; query delegates here."""
    action = (action or "inspect").lower()
    if action not in _ACTIONS:
        raise ValueError(f"unknown designcraft action {action!r}; "
                         f"use one of {', '.join(_ACTIONS)}")
    sources = list(sources or [])
    if action == "inspect":
        doc, path = _load(sources)
        return {
            "title": doc.title, "pages": doc.page_count(),
            "items": doc.item_count(),
            "stories": doc.story_count(),
            "layers": [layer.name for layer in doc.layers],
            "swatches": [s.name for s in doc.swatches],
            "spreads": len(doc.spreads),
            "page_rows": [
                {"id": pg.id, "name": pg.name,
                 "width": pg.width, "height": pg.height,
                 "items": len(pg.items),
                 "guides": len(pg.guides)}
                for spread in doc.spreads for pg in spread.pages],
            "item_rows": [
                {"id": item.id, "name": item.name,
                 "shape": item.shape, "layer": item.layer,
                 "content_type": item.content_type(),
                 "story_id": item.story_id,
                 "opacity": item.opacity,
                 "hidden": item.hidden,
                 "locked": item.locked}
                for item in doc.all_items()],
            "layer_rows": [layer.to_dict()
                           for layer in doc.layers],
            "swatch_rows": [s.to_dict() for s in doc.swatches],
            "story_rows": [
                {"id": story.id, "paras": len(story.paras),
                 "text_chars": len(story.text())}
                for story in doc.stories.values()],
            "reply": (f"{path}: .designcraft, "
                      f"{doc.page_count()} page(s), "
                      f"{doc.item_count()} item(s), "
                      f"{doc.story_count()} stories.")}
    if action == "create":
        if bool(width) != bool(height):
            raise ValueError(
                "designcraft create needs width and height "
                "together, or neither for the default page size")
        doc = LayoutDocument.blank(title=title or "Untitled")
        if width and height:
            doc.spreads[0].pages[0].width = float(width)
            doc.spreads[0].pages[0].height = float(height)
        if not output:
            raise ValueError("designcraft create needs output=<path>")
        target = _save(doc, sources, output)
        return {"output": str(target), "pages": 1, "items": 0,
                "reply": f"created blank layout at {target}."}
    if action == "parity":
        result = run_layout_parity()
        result.setdefault("ok", not result.get("failed"))
        failed = result["failed"]
        result["reply"] = (
            f"designcraft parity: {result['passed']} passed, "
            f"{len(failed)} failed"
            + (f" ({', '.join(failed)})" if failed else "") + ".")
        return result
    if action == "attribution":
        result = verify_layout_attribution()
        result.setdefault("ok", not result.get("failed"))
        failed = result["failed"]
        result["reply"] = (
            f"designcraft attribution: {result['checked']} verified, "
            f"{len(failed)} failed, {len(result['skipped'])} skipped, "
            f"{result['noted']} noted.")
        return result
    doc, path = _load(sources)
    editor = LayoutEditor(doc)
    if action == "render":
        page_id = page or doc.spreads[0].pages[0].id
        if not output:
            raise ValueError("designcraft render needs output=<path>")
        png = render_page(doc, page_id, scale=scale or 1.0)
        target = Path(output)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(png)
        return {"output": str(target), "pages": doc.page_count(),
                "reply": f"rendered page {page_id} to {target}."}
    if action == "add":
        kind = (kind or "rect").strip().lower()
        if kind not in _ADD_KINDS:
            raise ValueError(
                f"unknown designcraft add kind {kind!r}; "
                f"use one of {', '.join(_ADD_KINDS)}")
        page_id = page or doc.spreads[0].pages[0].id
        if kind == "text":
            item = editor.add_text(page_id, x, y, width, height,
                                   text or "Text",
                                   name=name or "text")
        elif kind == "oval":
            item = editor.add_oval(page_id, x, y, width, height,
                                   fill=Fill(swatch=fill or "None"),
                                   name=name or "oval")
        else:
            item = editor.add_rect(page_id, x, y, width, height,
                                   fill=Fill(swatch=fill or "None"),
                                   name=name or "rectangle")
        target = _save(doc, sources, output)
        return {"item": item.id, "output": str(target),
                "reply": f"added {kind} {item.id} to {target}."}
    if action == "style":
        if not node:
            raise ValueError("designcraft style needs node=<id>")
        editor.restyle(node,
                       fill=Fill(swatch=fill) if fill else None,
                       stroke=(Stroke(color=stroke, width=1.0)
                               if stroke else None),
                       opacity=opacity if opacity >= 0 else None)
        target = _save(doc, sources, output)
        return {"item": node, "output": str(target),
                "reply": f"restyled {node} in {target}."}
    if action == "move":
        if not node:
            raise ValueError("designcraft move needs node=<id>")
        editor.move(node, x, y)
        target = _save(doc, sources, output)
        return {"item": node, "output": str(target),
                "reply": f"moved {node} to ({x:g}, {y:g}) in {target}."}
    if action == "resize":
        if not node:
            raise ValueError("designcraft resize needs node=<id>")
        editor.resize(node, width, height)
        target = _save(doc, sources, output)
        return {"item": node, "output": str(target),
                "reply": f"resized {node} to {width:g}x{height:g} in "
                         f"{target}."}
    if action == "group":
        ids = _split_ids(nodes)
        if len(ids) < 2:
            raise ValueError("designcraft group needs nodes=<id1,id2>")
        group = editor.group(ids, name=name or "group")
        target = _save(doc, sources, output)
        return {"item": group.id, "output": str(target),
                "reply": f"grouped {len(ids)} items as {group.id} in "
                         f"{target}."}
    if action == "layout":
        layout_all(doc.all_items())
        target = _save(doc, sources, output)
        return {"output": str(target),
                "reply": f"ran the flex layout on {target}."}
    if action == "guides":
        page_id = page or doc.spreads[0].pages[0].id
        try:
            guide = editor.add_guide(page_id, axis, position)
        except LayoutError as exc:
            raise ValueError(str(exc)) from exc
        target = _save(doc, sources, output)
        return {"guide": {"axis": guide.axis,
                          "position": guide.position},
                "output": str(target),
                "reply": f"added {axis} guide at {position:g} in "
                         f"{target}."}
    raise ValueError(f"unknown designcraft action {action!r}")


def register(registry: Any) -> None:
    """Attach the designcraft family to a registry."""
    @registry.register(
        "designcraft",
        description=(
            "Open, read, edit, lay out and render real page designs, "
            "local and uncapped — inspect spreads, pages, items, "
            "stories and styles; add rectangles, ovals and text; "
            "restyle fills and strokes; move, resize, group and "
            "align items; run the flex layout engine; snap to "
            "guides; render pages to real PNGs. Edits preserve the "
            "untouched items. DesignCraft actions (page/layout "
            "document model + fidelity-preserving edits + flex + "
            "renderer): inspect=<read the document inventory, "
            "sources=[path]>; create=<blank document, output=<path>, "
            "width=<w>, height=<h>, title=<t>>; add=<add a shape, "
            "kind=<rect|oval|text>, page=<id>, x=<n>, y=<n>, "
            "width=<n>, height=<n>, text=<t>, fill=<swatch>>; "
            "style=<restyle an item, node=<id>, fill=<swatch>, "
            "stroke=<color>, opacity=<0..1>>; move=<move an item, "
            "node=<id>, x=<n>, y=<n>>; resize=<resize an item, "
            "node=<id>, width=<n>, height=<n>>; group=<group items, "
            "nodes=<id1,id2>, name=<n>>; layout=<run the flex "
            "engine on the document>; render=<render to PNG, "
            "sources=[path], output=<path.png>, page=<id>, "
            "scale=<n>>; guides=<add a guide, page=<id>, "
            "axis=<vertical|horizontal>, position=<n>>; parity=<run "
            "the machine-checked parity TOML>; attribution=<verify "
            "the SHA-256 attribution DB>. action=<inspect|create|add|"
            "style|move|resize|group|layout|render|guides|parity|"
            "attribution>; sources=<list of .designcraft paths>; "
            "output=<path to write>."
        ),
        capability=Capability.FS_WRITE,
    )
    def designcraft_tool(action: str = "inspect",
                         sources: list[str] | None = None,
                         output: str = "", page: str = "",
                         kind: str = "rect", x: float = 0.0,
                         y: float = 0.0, width: float = 0.0,
                         height: float = 0.0, text: str = "",
                         fill: str = "", stroke: str = "",
                         opacity: float = -1.0, node: str = "",
                         nodes: str | list[str] | None = None,
                         name: str = "", axis: str = "vertical",
                         position: float = 0.0, title: str = "",
                         scale: float = 1.0
                         ) -> dict[str, Any]:
        return _designcraft_run(
            action=action, sources=sources, output=output,
            page=page, kind=kind, x=x, y=y, width=width,
            height=height, text=text, fill=fill, stroke=stroke,
            opacity=opacity, node=node, nodes=nodes, name=name,
            axis=axis, position=position, title=title, scale=scale)


# --- Wave 166: composed parity query -------------------------------------
# Same organ the brain tool runs (.designcraft codec + document
# model + flex engine + composer + renderer), composed into a
# paged, validated query + plain-words format so TG/WA/endpoint
# share one surface. No second layout editor, no second store.

DESIGNCRAFT_QUERY_ACTIONS = (
    "status", "home", "actions", "kinds", "axes", "inspect",
    "pages", "items", "layers", "swatches", "stories", "parity",
    "attribution", "create", "add", "style", "move", "resize",
    "group", "layout", "render", "guides",
)
_DC_CATALOGUE = (
    ("status", "actions/kinds/axes named, no file touch"),
    ("home", "same as status"),
    ("actions", "paged action catalogue"),
    ("kinds", "paged add-kind catalogue"),
    ("axes", "paged guide-axis catalogue"),
    ("inspect", ".designcraft inventory: pages/items/stories/"
                "layers/swatches/spreads"),
    ("pages", "paged page rows from a .designcraft"),
    ("items", "paged item rows from a .designcraft"),
    ("layers", "paged layer rows from a .designcraft"),
    ("swatches", "paged swatch rows from a .designcraft"),
    ("stories", "paged story rows (counts, no text dump)"),
    ("parity", "machine-checked parity TOML"),
    ("attribution", "verify SHA-256 attribution DB"),
    ("create", "blank .designcraft document (write)"),
    ("add", "add rect/oval/text to a page (write)"),
    ("style", "restyle fill/stroke/opacity on an item (write)"),
    ("move", "move an item to x/y (write)"),
    ("resize", "resize an item to width/height (write)"),
    ("group", "group two or more items (write)"),
    ("layout", "run the flex layout engine (write)"),
    ("render", "render a page to PNG (write)"),
    ("guides", "add a vertical/horizontal guide (write)"),
)
_DC_KINDS = (
    ("rect", "rectangle, x/y/width/height, fill swatch"),
    ("oval", "oval, x/y/width/height, fill swatch"),
    ("text", "text frame, x/y/width/height and text"),
)
_DC_AXES = (
    ("vertical", "vertical guide at an x position"),
    ("horizontal", "horizontal guide at a y position"),
)
_DC_ADD_KINDS = tuple(n for n, _ in _DC_KINDS)
_DC_GUIDE_AXES = tuple(n for n, _ in _DC_AXES)
_DC_PATH_ACTIONS = ("inspect", "pages", "items", "layers",
                    "swatches", "stories", "add", "style", "move",
                    "resize", "group", "layout", "render",
                    "guides")
_DC_WRITE_ACTIONS = ("create", "add", "style", "move", "resize",
                     "group", "layout", "render", "guides")
_DC_ROW_KEYS = {"pages": "page_rows", "items": "item_rows",
                "layers": "layer_rows", "swatches": "swatch_rows",
                "stories": "story_rows"}
_DC_PROVENANCE = ("local layout organ: .designcraft codec, "
                  "document model, flex engine, composer, "
                  "renderer; inventory as parsed, never invented")


def _dc_err(msg, kind="bad_input", action=""):
    return {"ok": False, "action": action, "error": msg,
            "error_kind": kind, "provenance": _DC_PROVENANCE}


def _dc_page(rows, limit, offset):
    total = len(rows)
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": total,
                  "has_more": offset + len(page) < total,
                  "limit": limit, "offset": offset}


def designcraft_query(action="status", *, home="", path="",
                      output="", page="", kind="", node="",
                      nodes="", name="", title="", text="",
                      fill="", stroke="", axis="vertical",
                      x=0.0, y=0.0, width=0.0, height=0.0,
                      opacity=-1.0, position=0.0, scale=0.0,
                      limit=20, offset=0, runner=None):
    """Composed designcraft surface; validation before any touch.

    ``home`` confines path/output to ``<home>/workspace`` (endpoint
    passes NM_HOME). ``runner(kwargs)`` injectable; default delegates
    to the exact brain-tool organ.
    """
    import math
    import os
    if not isinstance(action, str):
        return _dc_err("action must be a string")
    action = (action or "status").strip().lower()
    if action not in DESIGNCRAFT_QUERY_ACTIONS:
        return _dc_err(
            f"unknown designcraft action {action!r} — one of "
            f"{', '.join(DESIGNCRAFT_QUERY_ACTIONS)}", action=action)
    for nm, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _dc_err(f"{nm} must be an integer", action=action)
    if limit < 1 or offset < 0:
        return _dc_err("limit must be >= 1 and offset >= 0",
                       action=action)
    floats = {}
    for nm, val in (("x", x), ("y", y), ("width", width),
                    ("height", height), ("opacity", opacity),
                    ("position", position), ("scale", scale)):
        if isinstance(val, bool) \
                or not isinstance(val, (int, float)) \
                or not math.isfinite(val):
            return _dc_err(f"{nm} must be a finite number",
                           action=action)
        floats[nm] = float(val)
    if floats["opacity"] != -1.0 \
            and not 0.0 <= floats["opacity"] <= 1.0:
        return _dc_err("opacity must be 0..1", action=action)
    texts = {}
    for nm, val in (("home", home), ("path", path),
                    ("output", output), ("page", page),
                    ("kind", kind), ("node", node),
                    ("nodes", nodes), ("name", name),
                    ("title", title), ("text", text),
                    ("fill", fill), ("stroke", stroke),
                    ("axis", axis)):
        if val is not None and not isinstance(val, str):
            return _dc_err(f"{nm} must be a string", action=action)
        texts[nm] = (val or "").strip()
    kind = texts["kind"].lower() or "rect"
    axis = texts["axis"].lower() or "vertical"
    if action == "add" and kind not in _DC_ADD_KINDS:
        return _dc_err(f"add kind must be one of {_DC_ADD_KINDS}",
                       action=action)
    if action == "guides" and axis not in _DC_GUIDE_AXES:
        return _dc_err(
            f"guides axis must be one of {_DC_GUIDE_AXES}",
            action=action)
    if action in _DC_PATH_ACTIONS and not texts["path"]:
        return _dc_err(f"{action} needs a .designcraft path",
                       action=action)
    if action in _DC_WRITE_ACTIONS and not texts["output"]:
        return _dc_err(f"{action} needs an output path",
                       action=action)
    if action in _DC_PATH_ACTIONS \
            and not texts["path"].lower().endswith(".designcraft"):
        return _dc_err(f"{action} path must end .designcraft",
                       action=action)
    if action in _DC_WRITE_ACTIONS and action != "render" \
            and not texts["output"].lower().endswith(
                ".designcraft"):
        return _dc_err(f"{action} output must end .designcraft",
                       action=action)
    if action == "render" \
            and not texts["output"].lower().endswith(".png"):
        return _dc_err("render output must end .png",
                       action=action)
    if action == "create" and not (
            (floats["width"] == 0 and floats["height"] == 0)
            or (floats["width"] > 0 and floats["height"] > 0)):
        return _dc_err(
            "create width/height must be given together, both "
            "> 0, or neither for the default page size",
            action=action)
    if action == "add":
        if floats["width"] <= 0 or floats["height"] <= 0:
            return _dc_err(f"add {kind} needs width/height > 0",
                           action=action)
        if kind == "text" and not texts["text"]:
            return _dc_err("add text needs text", action=action)
    if action in ("style", "move", "resize") \
            and not texts["node"]:
        return _dc_err(f"{action} needs a node id", action=action)
    if action == "style" and not (texts["fill"] or texts["stroke"]
                                  or floats["opacity"] >= 0):
        return _dc_err(
            "style needs fill, stroke or opacity", action=action)
    if action == "resize" and (floats["width"] <= 0
                               or floats["height"] <= 0):
        return _dc_err("resize needs width/height > 0",
                       action=action)
    group_ids = _split_ids(texts["nodes"])
    if action == "group" and (len(group_ids) < 2
                              or len(set(group_ids)) != len(group_ids)):
        return _dc_err(
            "group needs two or more distinct node ids in nodes",
            action=action)
    if action == "render" and floats["scale"] < 0:
        return _dc_err("render scale must be >= 0", action=action)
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
                return _dc_err(f"{nm} path escapes the workspace",
                               action=action)
            texts[nm] = cand
    base_out = {"ok": True, "action": action,
                "provenance": _DC_PROVENANCE}
    if action in ("status", "home"):
        return {**base_out,
                "actions": list(DESIGNCRAFT_QUERY_ACTIONS),
                "kinds": list(_DC_ADD_KINDS),
                "axes": list(_DC_GUIDE_AXES),
                "note": "inspect/pages/items/layers/swatches/"
                        "stories read a .designcraft; create/add/"
                        "style/move/resize/group/layout/render/"
                        "guides write."}
    if action in ("actions", "kinds", "axes"):
        src = {"actions": _DC_CATALOGUE, "kinds": _DC_KINDS,
               "axes": _DC_AXES}[action]
        rows = [{"name": n, "detail": dt} for n, dt in src]
        page_rows, meta = _dc_page(rows, limit, offset)
        return {**base_out, "catalogue": page_rows, **meta}
    run = runner or (lambda kw: _designcraft_run(**kw))
    organ_action = "inspect" if action in _DC_ROW_KEYS else action
    kw = {"action": organ_action,
          "sources": [texts["path"]] if texts["path"] else [],
          "output": texts["output"], "page": texts["page"],
          "kind": kind, "x": floats["x"], "y": floats["y"],
          "width": floats["width"], "height": floats["height"],
          "text": texts["text"], "fill": texts["fill"],
          "stroke": texts["stroke"],
          "opacity": floats["opacity"], "node": texts["node"],
          "nodes": texts["nodes"], "name": texts["name"],
          "axis": axis, "position": floats["position"],
          "title": texts["title"], "scale": floats["scale"]}
    try:
        res = run(kw)
    except FileNotFoundError as exc:
        return _dc_err(f"designcraft {action}: {exc}",
                       kind="not_found", action=action)
    except ValueError as exc:
        msg = str(exc)
        low = msg.lower()
        return _dc_err(msg,
                       kind="not_found" if "not found" in low
                       or "no item" in low or "no page" in low
                       else "bad_input", action=action)
    except Exception as exc:  # noqa: BLE001 - honest mapping
        msg = str(exc)
        low = msg.lower()
        kind_err = getattr(exc, "kind", "")
        mapped = "not_found" if kind_err == "not_found" \
            or "not found" in low or "no item" in low \
            or "no page" in low else \
            "bad_input" if kind_err in ("parse",
                                        "invalid_argument",
                                        "unsupported") \
            or "unknown" in low else "upstream"
        return _dc_err(f"designcraft {action} failed: {exc}",
                       kind=mapped, action=action)
    if not isinstance(res, dict):
        return _dc_err(f"designcraft {action} returned no result",
                       kind="upstream", action=action)
    if not res.get("ok", True):
        return _dc_err(str(res.get("reply")
                           or f"designcraft {action} failed"),
                       kind="upstream", action=action)
    if action in _DC_ROW_KEYS:
        rows = [dict(r) if isinstance(r, dict) else {"name": str(r)}
                for r in res.get(_DC_ROW_KEYS[action]) or []]
        page_rows, meta = _dc_page(rows, limit, offset)
        return {**base_out, "items": page_rows, **meta,
                "title": res.get("title", ""),
                "text": str(res.get("reply") or "")}
    return {**base_out,
            **{k: v for k, v in res.items() if k != "reply"},
            "text": str(res.get("reply") or "")}


def format_designcraft_query(out):
    """Plain-words rendering, same on Telegram and WhatsApp."""
    if not out.get("ok"):
        return f"DesignCraft: {out.get('error', 'failed')}"
    action = out.get("action")
    if action in ("status", "home"):
        return ("DesignCraft: " + ", ".join(out["actions"])
                + ". Kinds: " + ", ".join(out["kinds"])
                + ". Guide axes: " + ", ".join(out["axes"])
                + ". " + out["note"])
    if action in ("actions", "kinds", "axes"):
        return "\n".join(f"{r['name']}: {r['detail']}"
                         for r in out["catalogue"]) \
            or "Nothing on this page."
    if action in _DC_ROW_KEYS:
        lines = []
        for r in out["items"]:
            if action == "pages":
                lines.append(
                    f"{r.get('id', '')} {r.get('name', '')}: "
                    f"{r.get('width', 0):g}x"
                    f"{r.get('height', 0):g}, "
                    f"{r.get('items', 0)} item(s), "
                    f"{r.get('guides', 0)} guide(s)")
            elif action == "items":
                lines.append(
                    f"{r.get('id', '')} {r.get('name', '')}: "
                    f"{r.get('shape', '')}, "
                    f"{r.get('content_type', '')}, "
                    f"layer {r.get('layer', '')}")
            elif action == "stories":
                lines.append(
                    f"{r.get('id', '')}: {r.get('paras', 0)} "
                    f"para(s), {r.get('text_chars', 0)} char(s)")
            elif action == "swatches":
                lines.append(
                    f"{r.get('name', '')}: {r.get('kind', '')}")
            else:
                lines.append(
                    f"{r.get('id', '')} {r.get('name', '')}")
        return "\n".join(lines) or f"No {action} on this page."
    return out.get("text") or f"DesignCraft {action}: ok"
