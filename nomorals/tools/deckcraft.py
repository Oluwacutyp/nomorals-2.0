"""DeckCraft: open, read, edit, render and save real .pptx files
(DeckCraft port of storytold/deckcraft — a clean-room presentation
app).

A thin surface over :mod:`nomorals.documents.decks` — the organ
owns the OOXML package, the document model, the fidelity-preserving
editor and the slide renderer; the tool only routes arguments and
shapes the reply. Pure local work, stdlib + PIL only, no upload, no
retention. Writes output files, so FS_WRITE.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..documents.decks import (
    DeckDocument,
    DeckEditor,
)
from ..documents.decks import (
    render_slide as render_deck_slide,
)
from ..documents.decks import (
    run_parity as run_deckcraft_parity,
)
from ..documents.decks import (
    verify_attribution as verify_deckcraft_attribution,
)

__all__ = ["register", "deckcraft_query", "format_deckcraft_query",
           "DECKCRAFT_QUERY_ACTIONS"]

_ACTIONS = ("inspect", "create", "replace", "style", "add", "table",
            "image", "notes", "render", "reorder", "remove",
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
    """Attach the deckcraft family to a registry."""
    @registry.register(
        "deckcraft",
        description=(
            "Open, read, edit, render and save real .pptx "
            "presentations, local and uncapped — inspect slides, "
            "shapes, tables, charts, images, notes and transitions; "
            "replace text, restyle runs, add slides, text boxes and "
            "tables, embed pictures, set speaker notes and "
            "transitions, reorder or remove slides, set document "
            "metadata, render a slide to PNG, or create a blank deck. "
            "Edits preserve the untouched parts byte-for-byte. "
            "DeckCraft actions (presentation model + "
            "fidelity-preserving edits + slide renderer): "
            "inspect=<read the deck inventory, sources=[path]>; "
            "create=<blank deck, output=<path>, title=<t>, "
            "author=<a>>; replace=<replace text, text=<old>, "
            "new_text=<new>, first_only=<true|false>>; style=<restyle, "
            "slide=<n>, shape=<n>, para=<n>, run=<n>, bold=<true|false>, "
            "italic=<true|false>, color=<hex>, size=<half-points>>; "
            "add=<add a slide or text box, kind=<slide|textbox>, "
            "slide=<n>, text=<t>, layout=<content|title>>; "
            "table=<append a table to a slide, slide=<n>, "
            "headers=<a,b>, rows=<1|2;3|4>>; image=<embed a picture, "
            "slide=<n>, sources=[image path]>; notes=<set speaker "
            "notes, slide=<n>, text=<t>>; render=<render a slide to "
            "PNG, slide=<n>, output=<path>, width=<px>>; "
            "reorder=<move a slide, slide=<n>, to=<n>>; "
            "remove=<remove a slide, slide=<n>>; metadata=<set "
            "title/author, title=<t>, author=<a>>; parity=<run the "
            "machine-checked parity TOML>; attribution=<verify the "
            "SHA-256 attribution DB>. action=<inspect|create|replace|"
            "style|add|table|image|notes|render|reorder|remove|"
            "metadata|parity|attribution>; sources=<list of .pptx "
            "paths>; output=<path to write>."
        ),
        capability=Capability.FS_WRITE,
    )
    def deckcraft_tool(action: str = "inspect",
                       sources: list[str] | None = None,
                       output: str = "", text: str = "",
                       new_text: str = "", first_only: bool = False,
                       slide: int = 0, shape: int = 0, para: int = 0,
                       run: int = 0, bold: bool | None = None,
                       italic: bool | None = None,
                       color: str = "", size: int = 0,
                       kind: str = "slide", layout: str = "content",
                       headers: str | list[str] | None = None,
                       rows: str | list[Any] | None = None,
                       title: str = "", author: str = "",
                       to: int = 0, width: int = 960
                       ) -> dict[str, Any]:
        action = (action or "inspect").lower()
        if action not in _ACTIONS:
            raise ValueError(f"unknown deckcraft action {action!r}; use "
                             f"one of {', '.join(_ACTIONS)}")
        sources = list(sources or [])
        if action == "inspect":
            if not sources:
                raise ValueError("deckcraft inspect needs a source .pptx")
            summary = DeckDocument.from_bytes(
                Path(sources[0]).read_bytes()).to_dict()
            summary["reply"] = (
                f"{sources[0]}: .pptx, "
                f"{len(summary['slides'])} slide(s), "
                f"{sum(len(s['shapes']) for s in summary['slides'])} "
                f"shape(s), {len(summary['images'])} image(s), "
                f"{len(summary['layouts'])} layout(s).")
            return summary
        if action == "parity":
            result = run_deckcraft_parity()
            failed = [c["id"] for c in result["cases"]
                      if c["status"] == "fail"]
            result["reply"] = (
                f"deckcraft parity: {result['passed']} passed, "
                f"{result['failed']} failed"
                + (f" ({', '.join(failed)})" if failed else "") + ".")
            return result
        if action == "attribution":
            result = verify_deckcraft_attribution()
            result["reply"] = (
                f"deckcraft attribution: {result['checked']} verified, "
                f"{result['failed']} failed, "
                f"{result['skipped']} skipped (clone not on disk).")
            return result
        if action == "create":
            if not output:
                raise ValueError("deckcraft create needs output=<path>")
            editor = DeckEditor.create(title=title or None,
                                       author=author or None)
            saved = editor.save()
            out_path = Path(output).expanduser()
            out_path.write_bytes(saved)
            return {"ok": True, "output": str(out_path),
                    "slides": len(editor.document.slides),
                    "size_after": len(saved),
                    "reply": f"created blank .pptx at {out_path}."}
        if action == "render":
            if not sources:
                raise ValueError("deckcraft render needs a source .pptx")
            if not output:
                raise ValueError("deckcraft render needs output=<path>")
            doc = DeckDocument.from_bytes(Path(sources[0]).read_bytes())
            result = render_deck_slide(doc, slide, width=width)
            out_path = Path(output).expanduser()
            out_path.write_bytes(result["png"])
            return {"ok": True, "output": str(out_path),
                    "width": result["width"],
                    "height": result["height"],
                    "unrendered": result["unrendered"],
                    "reply": f"rendered slide {slide} to {out_path} "
                             f"({result['width']}x{result['height']})."}
        if not sources:
            raise ValueError(f"deckcraft {action} needs a source .pptx")
        if not output:
            raise ValueError(f"deckcraft {action} needs output=<path>")
        original = Path(sources[0]).read_bytes()
        editor = DeckEditor.from_bytes(original)
        if action == "replace":
            if not text:
                raise ValueError("deckcraft replace needs text=<old>")
            replaced = editor.replace_text(text, new_text,
                                           first_only=first_only)
            detail = f"replaced {replaced} occurrence(s) of " \
                     f"{text!r} with {new_text!r}"
        elif action == "style":
            editor.set_run_format(
                slide, shape, para, run, bold=bold, italic=italic,
                color=color or None, size_half_points=size or None)
            detail = (f"run {run} of paragraph {para} on shape "
                      f"{shape} of slide {slide} restyled")
        elif action == "add":
            kind = (kind or "slide").lower()
            if kind == "slide":
                index = editor.add_slide(layout=layout, title=text
                                         or None)
                detail = f"added slide {index} from layout {layout!r}"
            elif kind == "textbox":
                shape_id = editor.add_text_box(slide, text)
                detail = f"added text box {shape_id} to slide {slide}"
            else:
                raise ValueError(
                    f"deckcraft add kind {kind!r}; use slide or "
                    f"textbox")
        elif action == "table":
            head = _split_list(headers)
            body = _split_rows(rows)
            if not head:
                # Organ builds header row + body; rows-only used to
                # insert a silent empty header row.
                raise ValueError(
                    "deckcraft table needs headers=<a,b> "
                    "(rows=<1|2;3|4> optional)")
            shape_id = editor.add_table(slide, head, body)
            detail = (f"added table {shape_id} ({len(head)} column(s), "
                      f"{len(body)} row(s)) to slide {slide}")
        elif action == "image":
            if len(sources) < 2:
                raise ValueError(
                    "deckcraft image needs sources=[deck.pptx, "
                    "image.png]")
            image_bytes = Path(sources[1]).read_bytes()
            shape_id = editor.add_image(slide, image_bytes)
            detail = f"embedded picture {shape_id} on slide {slide}"
        elif action == "notes":
            editor.set_notes(slide, text)
            detail = f"speaker notes set on slide {slide}"
        elif action == "reorder":
            editor.move_slide(slide, to)
            detail = f"moved slide {slide} to position {to}"
        elif action == "remove":
            editor.remove_slide(slide)
            detail = f"removed slide {slide}"
        elif action == "metadata":
            fields: dict[str, str] = {}
            if title:
                fields["title"] = title
            if author:
                fields["author"] = author
            if not fields:
                raise ValueError(
                    "deckcraft metadata needs title=<t> and/or "
                    "author=<a>")
            editor.set_metadata(**fields)
            detail = "metadata set: " + ", ".join(
                f"{key}={value!r}" for key, value in fields.items())
        else:  # pragma: no cover - guarded by _ACTIONS above
            raise ValueError(f"unknown deckcraft action {action!r}")
        saved = editor.save()
        out_path = Path(output).expanduser()
        out_path.write_bytes(saved)
        result: dict[str, Any] = {
            "ok": True, "output": str(out_path),
            "slides": len(editor.document.slides),
            "size_before": len(original),
            "size_after": len(saved),
            "reply": f"{detail}; saved to {out_path}."}
        if action == "replace":
            result["replacements"] = replaced
        return result


# ── Wave 160: composed parity query ────────────────────────────────
# One query surface over the same DeckDocument/DeckEditor/renderer
# organ the brain tool routes to — no second parser/editor/store.
# Reads page their rows; writes delegate to the editor exactly and
# save to a named output. With a home, paths confine to
# <home>/workspace; without, explicit caller paths stand.

DECKCRAFT_QUERY_ACTIONS = (
    "status", "home", "actions", "kinds", "layouts", "inspect",
    "slides", "shapes", "notes", "tables", "images", "parts",
    "text", "create", "replace", "style", "add", "table", "image",
    "set_notes", "render", "reorder", "remove", "metadata",
    "parity", "attribution",
)
_DQ_READS = ("status", "home", "actions", "kinds", "inspect",
             "slides", "shapes", "notes", "tables", "images",
             "parts", "text", "parity", "attribution")
_DQ_WRITES = ("create", "replace", "style", "add", "table",
              "image", "set_notes", "render", "reorder", "remove",
              "metadata")
_DQ_KINDS = ("slide", "textbox")
_DQ_LAYOUTS = ("title", "content")
_DQ_PROVENANCE = ("local .pptx organ (nomorals.documents.decks, "
                  "stdlib OOXML + PIL renderer, offline); untouched "
                  "parts preserved byte-for-byte")


def _dq_err(message, *, kind="bad_input", action=""):
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "provenance": _DQ_PROVENANCE}


def _dq_page(rows, limit, offset):
    page = rows[offset:offset + limit]
    return {"count": len(page), "total": len(rows),
            "has_more": offset + len(page) < len(rows),
            "limit": limit, "offset": offset}


def _dq_catalogue():
    detail = {
        "status": "organ + actions named, no file touched",
        "home": "same as status, plain-words entry",
        "actions": "paged action catalogue",
        "kinds": "paged add kinds (slide/textbox)",
        "layouts": "paged layouts (deck's own when source given)",
        "inspect": "counts + core properties of a .pptx",
        "slides": "paged slides (notes/shapes summarised)",
        "shapes": "paged shapes across slides",
        "notes": "paged speaker notes",
        "tables": "paged tables as row text",
        "images": "paged image parts",
        "parts": "paged OOXML part names",
        "text": "paged plain-text lines",
        "create": "blank .pptx at output (title/author optional)",
        "replace": "replace text, saved to output",
        "style": "restyle a run, saved to output",
        "add": "add slide/textbox, saved to output",
        "table": "append table (headers required), saved to output",
        "image": "embed picture, saved to output",
        "set_notes": "set speaker notes, saved to output",
        "render": "render slide to PNG output",
        "reorder": "move slide, saved to output",
        "remove": "remove slide, saved to output",
        "metadata": "set title/author, saved to output",
        "parity": "machine-checked parity cases, paged",
        "attribution": "SHA-256 attribution entries, paged",
    }
    return [{"name": n, "detail": detail[n],
             "write": n in _DQ_WRITES}
            for n in DECKCRAFT_QUERY_ACTIONS]


def _dq_resolve(raw, home, *, field, action):
    path = Path(raw).expanduser()
    if home:
        workspace = (Path(home).expanduser() / "workspace").resolve()
        if not path.is_absolute():
            path = workspace / path
        path = path.resolve()
        if workspace not in path.parents and path != workspace:
            return None, _dq_err(
                f"{field} escapes the workspace: {raw!r}",
                action=action)
    return path, None


def deckcraft_query(action="status", *, home="", source="",
                    output="", image="", text="", new_text="",
                    first_only=False, slide=0, shape=0, para=0,
                    run=0, bold=None, italic=None, color="",
                    size=0, kind="slide", layout="content",
                    headers=None, rows=None, title="", author="",
                    to=0, width=960, limit=20, offset=0):
    """Composed deckcraft surface; validation before file touch."""
    if not isinstance(action, str):
        return _dq_err("action must be a string")
    action = (action or "status").strip().lower()
    if action not in DECKCRAFT_QUERY_ACTIONS:
        return _dq_err(
            f"unknown deckcraft action {action!r} — one of "
            f"{', '.join(DECKCRAFT_QUERY_ACTIONS)}", action=action)
    for name, value in (("limit", limit), ("offset", offset),
                        ("slide", slide), ("shape", shape),
                        ("para", para), ("run", run), ("size", size),
                        ("to", to), ("width", width)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _dq_err(f"{name} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _dq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if min(slide, shape, para, run, size, to) < 0:
        return _dq_err("slide/shape/para/run/size/to must be >= 0",
                       action=action)
    if width < 1:
        return _dq_err("width must be >= 1", action=action)
    for name, value in (("home", home), ("source", source),
                        ("output", output), ("image", image),
                        ("text", text), ("new_text", new_text),
                        ("color", color), ("kind", kind),
                        ("layout", layout), ("title", title),
                        ("author", author)):
        if value is not None and not isinstance(value, str):
            return _dq_err(f"{name} must be a string", action=action)
    if not isinstance(first_only, bool):
        return _dq_err("first_only must be a boolean", action=action)
    for name, value in (("bold", bold), ("italic", italic)):
        if value is not None and not isinstance(value, bool):
            return _dq_err(f"{name} must be a boolean or null",
                           action=action)
    if color and not (len(color) == 6 and all(
            c in "0123456789abcdefABCDEF" for c in color)):
        return _dq_err("color must be a 6-digit hex value",
                       action=action)
    kind = (kind or "slide").strip().lower()
    if kind not in _DQ_KINDS:
        return _dq_err(f"kind must be one of {', '.join(_DQ_KINDS)}",
                       action=action)
    layout = (layout or "content").strip().lower()
    if layout not in _DQ_LAYOUTS:
        return _dq_err(
            f"layout must be one of {', '.join(_DQ_LAYOUTS)}",
            action=action)
    if headers is not None and not isinstance(headers, (str, list)):
        return _dq_err("headers must be a string or list",
                       action=action)
    if isinstance(headers, list) and not all(
            isinstance(h, str) for h in headers):
        return _dq_err("headers entries must be strings",
                       action=action)
    if rows is not None and not isinstance(rows, (str, list)):
        return _dq_err("rows must be a string or list", action=action)
    if isinstance(rows, list) and not all(
            isinstance(r, list) for r in rows):
        return _dq_err("rows entries must be lists", action=action)
    home = (home or "").strip(); source = (source or "").strip()
    output = (output or "").strip(); image = (image or "").strip()
    needs_source = action not in (
        "status", "home", "actions", "kinds", "layouts", "create",
        "parity", "attribution")
    if needs_source and not source:
        return _dq_err(f"{action} needs source=<.pptx path>",
                       action=action)
    if action in _DQ_WRITES and not output:
        return _dq_err(f"{action} needs output=<path>", action=action)
    if action in _DQ_WRITES and action != "render" and \
            not output.lower().endswith(".pptx"):
        return _dq_err("output must end in .pptx", action=action)
    if action == "render" and not output.lower().endswith(".png"):
        return _dq_err("render output must end in .png",
                       action=action)
    if action == "replace" and not text:
        return _dq_err("replace needs text=<old>", action=action)
    if action == "add" and kind == "textbox" and not text:
        return _dq_err("add textbox needs text", action=action)
    if action == "table" and not _split_list(headers):
        return _dq_err("table needs headers=<a,b> (rows optional)",
                       action=action)
    if action == "image" and not image:
        return _dq_err("image needs image=<picture path>",
                       action=action)
    if action == "metadata" and not (title or author):
        return _dq_err("metadata needs title and/or author",
                       action=action)
    if action == "style" and not (bold is not None
                                  or italic is not None
                                  or color or size):
        return _dq_err("style needs bold, italic, color or size",
                       action=action)

    base = {"ok": True, "action": action,
            "actions": list(DECKCRAFT_QUERY_ACTIONS),
            "post_only": list(_DQ_WRITES),
            "provenance": _DQ_PROVENANCE}
    if action in ("status", "home"):
        return {**base, "kinds": list(_DQ_KINDS),
                "layouts": list(_DQ_LAYOUTS),
                "note": ("give a workspace .pptx: inspect/slides/"
                         "shapes/notes/tables/images/parts/text "
                         "read it paged; create/replace/style/add/"
                         "table/image/set_notes/render/reorder/"
                         "remove/metadata write a named output")}
    if action == "actions":
        cat = _dq_catalogue()
        return {**base, "catalogue": cat[offset:offset + limit],
                **_dq_page(cat, limit, offset)}
    if action == "kinds":
        rows_k = [{"kind": k} for k in _DQ_KINDS]
        return {**base, "kinds": rows_k[offset:offset + limit],
                **_dq_page(rows_k, limit, offset)}
    if action == "layouts" and not source:
        rows_l = [{"kind": k, "name": k} for k in _DQ_LAYOUTS]
        return {**base, "layouts": rows_l[offset:offset + limit],
                **_dq_page(rows_l, limit, offset)}
    if action == "parity":
        result = run_deckcraft_parity()
        cases = list(result.get("cases") or [])
        return {**base, "passed": result.get("passed"),
                "failed": result.get("failed"),
                "cases": cases[offset:offset + limit],
                **_dq_page(cases, limit, offset)}
    if action == "attribution":
        result = verify_deckcraft_attribution()
        entries = list(result.get("entries") or [])
        return {**base, "checked": result.get("checked"),
                "failed": result.get("failed"),
                "skipped": result.get("skipped"),
                "entries": entries[offset:offset + limit],
                **_dq_page(entries, limit, offset)}

    out_path = None
    if action in _DQ_WRITES:
        out_path, err = _dq_resolve(output, home, field="output",
                                    action=action)
        if err:
            return err
    if action == "create":
        editor = DeckEditor.create(title=title or None,
                                   author=author or None)
        saved = editor.save()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(saved)
        return {**base, "output": str(out_path),
                "slides": len(editor.document.slides),
                "size_after": len(saved),
                "title": title, "author": author}

    src_path, err = _dq_resolve(source, home, field="source",
                                action=action)
    if err:
        return err
    if not src_path.is_file():
        return _dq_err(f"no such file: {source}", kind="not_found",
                       action=action)
    original = src_path.read_bytes()
    try:
        document = DeckDocument.from_bytes(original)
    except Exception as exc:
        return _dq_err(f"not a readable .pptx: {exc}",
                       action=action)
    data = document.to_dict()
    if action in _DQ_READS or action == "layouts":
        common = {**base, "source": str(src_path),
                  "size_bytes": len(original),
                  "core_properties": data["core_properties"]}
        slides = data["slides"]
        if action == "inspect":
            return {**common, "slides": len(slides),
                    "shapes": sum(len(s["shapes"]) for s in slides),
                    "images": len(data["images"]),
                    "layouts": len(data["layouts"]),
                    "masters": len(data["masters"]),
                    "sections": len(data["sections"]),
                    "parts": len(data["part_names"]),
                    "slide_size": data["slide_size"],
                    "theme_colors": data["theme_colors"]}
        if action == "layouts":
            rows_l = data["layouts"]
            return {**common,
                    "layouts": rows_l[offset:offset + limit],
                    **_dq_page(rows_l, limit, offset)}
        if action == "slides":
            rows_s = [{k: v for k, v in s.items() if k != "shapes"}
                      | {"shapes": len(s["shapes"])}
                      for s in slides]
            return {**common,
                    "slides": rows_s[offset:offset + limit],
                    **_dq_page(rows_s, limit, offset)}
        if action == "shapes":
            rows_sh = [{"slide": s["index"], "shape": i, **sh}
                       for s in slides
                       for i, sh in enumerate(s["shapes"])]
            return {**common,
                    "shapes": rows_sh[offset:offset + limit],
                    **_dq_page(rows_sh, limit, offset)}
        if action == "notes":
            rows_n = [{"slide": s["index"], "notes": s["notes"]}
                      for s in slides]
            return {**common,
                    "notes": rows_n[offset:offset + limit],
                    **_dq_page(rows_n, limit, offset)}
        if action == "tables":
            rows_t = [{"slide": s["index"], "shape": i,
                       "rows": sh["table"]}
                      for s in slides
                      for i, sh in enumerate(s["shapes"])
                      if sh.get("table") is not None]
            return {**common,
                    "tables": rows_t[offset:offset + limit],
                    **_dq_page(rows_t, limit, offset)}
        if action == "images":
            rows_i = [{"image": im} if isinstance(im, str) else im
                      for im in data["images"]]
            return {**common,
                    "images": rows_i[offset:offset + limit],
                    **_dq_page(rows_i, limit, offset)}
        if action == "parts":
            rows_p = [{"part": p} for p in data["part_names"]]
            return {**common,
                    "parts": rows_p[offset:offset + limit],
                    **_dq_page(rows_p, limit, offset)}
        lines = []
        for s in slides:
            for sh in s["shapes"]:
                if sh.get("text"):
                    lines += sh["text"].splitlines()
        rows_l = [{"line": i, "text": line}
                  for i, line in enumerate(lines)]
        return {**common, "lines": rows_l[offset:offset + limit],
                **_dq_page(rows_l, limit, offset)}

    if action == "render":
        try:
            result = render_deck_slide(document, slide, width=width)
        except Exception as exc:
            return _dq_err(str(exc), action=action)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(result["png"])
        return {**base, "source": str(src_path),
                "output": str(out_path), "slide": slide,
                "width": result["width"],
                "height": result["height"],
                "unrendered": result["unrendered"],
                "size_after": len(result["png"])}

    try:
        editor = DeckEditor.from_bytes(original)
        detail = {}
        if action == "replace":
            detail["replacements"] = editor.replace_text(
                text, new_text, first_only=first_only)
        elif action == "style":
            editor.set_run_format(
                slide, shape, para, run, bold=bold, italic=italic,
                color=color or None, size_half_points=size or None)
            detail.update({"slide": slide, "shape": shape,
                           "para": para, "run": run})
        elif action == "add":
            if kind == "slide":
                detail["index"] = editor.add_slide(
                    layout=layout, title=text or None)
            else:
                detail["shape_id"] = editor.add_text_box(slide, text)
            detail["kind"] = kind
        elif action == "table":
            head = _split_list(headers); body = _split_rows(rows)
            detail["shape_id"] = editor.add_table(slide, head, body)
            detail.update({"columns": len(head),
                           "rows_added": len(body)})
        elif action == "image":
            img_path, err = _dq_resolve(image, home, field="image",
                                        action=action)
            if err:
                return err
            if not img_path.is_file():
                return _dq_err(f"no such file: {image}",
                               kind="not_found", action=action)
            detail["shape_id"] = editor.add_image(
                slide, img_path.read_bytes())
        elif action == "set_notes":
            editor.set_notes(slide, text)
            detail["slide"] = slide
        elif action == "reorder":
            editor.move_slide(slide, to)
            detail.update({"slide": slide, "to": to})
        elif action == "remove":
            editor.remove_slide(slide)
            detail["slide"] = slide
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
        return _dq_err(
            str(exc),
            kind=("bad_input" if kind_err in
                  ("invalid_argument", "parse")
                  or isinstance(exc, IndexError)
                  else "unavailable" if kind_err ==
                  "missing_dependency" else "upstream"),
            action=action)
    saved = editor.save()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(saved)
    return {**base, "source": str(src_path),
            "output": str(out_path),
            "slides": len(editor.document.slides),
            "size_before": len(original),
            "size_after": len(saved), **detail}


def format_deckcraft_query(out):
    """Plain-words rendering, same on Telegram and WhatsApp."""
    if not out.get("ok"):
        return f"Deckcraft: {out.get('error', 'failed')}"
    action = out.get("action")
    if action in ("status", "home"):
        return ("Deckcraft (.pptx): " + ", ".join(out["actions"])
                + ". " + out["note"])
    if action == "actions":
        return "\n".join(f"{r['name']}: {r['detail']}"
                         for r in out["catalogue"])
    if action == "kinds":
        return "Add kinds: " + ", ".join(r["kind"]
                                         for r in out["kinds"])
    if action == "layouts":
        return "\n".join(str(r.get("name") or r.get("kind") or r)
                         for r in out["layouts"]) or "No layouts."
    if action == "inspect":
        props = out.get("core_properties") or {}
        head = props.get("title") or out.get("source", "deck")
        return (f"{head}: {out['slides']} slide(s), "
                f"{out['shapes']} shape(s), {out['images']} "
                f"image(s), {out['layouts']} layout(s), "
                f"{out['parts']} part(s).")
    if action == "slides":
        return "\n".join(
            f"{r['index']}. {r.get('name') or 'slide'} "
            f"({r['shapes']} shape(s))"
            for r in out["slides"]) or "No slides on this page."
    if action == "shapes":
        return "\n".join(
            f"slide {r['slide']} shape {r['shape']}: "
            f"{r.get('kind')} {r.get('text', '')!r}"
            for r in out["shapes"]) or "No shapes on this page."
    if action == "notes":
        return "\n".join(f"slide {r['slide']}: {r['notes']}"
                         for r in out["notes"]) or "No notes."
    if action == "tables":
        lines = []
        for table in out["tables"]:
            lines.append(f"Slide {table['slide']} table:")
            lines += [" | ".join(row) for row in table["rows"]]
        return "\n".join(lines) or "No tables on this page."
    if action == "images":
        return "\n".join(str(r) for r in out["images"]) \
            or "No images."
    if action == "parts":
        return "\n".join(r["part"] for r in out["parts"]) \
            or "No parts on this page."
    if action == "text":
        return "\n".join(r["text"] for r in out["lines"]) \
            or "No text on this page."
    if action == "parity":
        return (f"Deckcraft parity: {out['passed']} passed, "
                f"{out['failed']} failed.")
    if action == "attribution":
        return (f"Deckcraft attribution: {out['checked']} "
                f"verified, {out['failed']} failed, "
                f"{out['skipped']} skipped.")
    if action == "create":
        return f"Created blank .pptx at {out['output']}."
    if action == "replace":
        return (f"Replaced {out['replacements']} occurrence(s); "
                f"saved to {out['output']}.")
    if action == "render":
        return (f"Rendered slide {out['slide']} to "
                f"{out['output']} ({out['width']}x"
                f"{out['height']}).")
    return (f"Deckcraft {action} done; saved to "
            f"{out.get('output', '')} "
            f"({out.get('size_before', 0)} → "
            f"{out.get('size_after', 0)} bytes).")
