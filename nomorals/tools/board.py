"""Board tool: the whiteboard organ for the brain.

Devon draws on a board the way she draws a scene — she composes
shapes, binds them with arrows, moves them, undoes, and renders the
result to a PNG or a live page she can keep drawing on. One tool,
action-dispatched, over :mod:`nomorals.media.edit_engine.board`:
the organ owns the model, the store, the render and the page; this
module is only the surface.

``action=create`` makes a board (optionally from a diagram spec —
``diagram`` carries the scene organ's diagram dict, nodes + edges).
``add``/``move``/``update``/``remove``/``bind``/``unbind`` edit it,
``undo``/``redo`` step the op history, ``show``/``list``/``delete``
read and manage it, ``render`` writes the PNG, ``page`` writes the
editable live page. Boards persist under ``<home>/boards/``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..media.edit_engine.board import (
    BoardDocument,
    BoardError,
    BoardStore,
    board_from_diagram,
    render_board,
    write_board_page,
)

__all__ = ["register"]


def _home_of(context: Any) -> str | None:
    settings = (getattr(context, "settings", None)
                if context is not None else None)
    home = (getattr(settings, "home", None)
            if settings is not None else None)
    return str(home) if home else None


def _store(context: Any) -> BoardStore:
    return BoardStore(home=_home_of(context))


def _load(store: BoardStore, board_id: str) -> BoardDocument:
    ref = (board_id or "").strip()
    if not ref:
        raise ValueError("board needs a board id")
    found = store.matches(ref)
    if not found:
        raise ValueError(f"no board {ref!r}")
    if len(found) > 1:
        raise ValueError(
            f"board {ref!r} is ambiguous: {len(found)} boards match "
            f"({', '.join(f[:8] for f in found)}) — use the full id")
    doc = store.load(found[0])
    if doc is None:
        raise ValueError(f"board {ref!r} could not be read")
    return doc


def _summary(doc: BoardDocument) -> dict[str, Any]:
    return {
        "id": doc.id,
        "title": doc.title,
        "theme": doc.theme,
        "shapes": len(doc.shapes),
        "bindings": len(doc.bindings),
        "version": doc.version,
        "hash": doc.doc_hash[:12],
        "shape_list": [s.to_dict() for s in doc.shapes],
        "binding_list": [b.to_dict() for b in doc.bindings],
    }


def register(registry: Any) -> None:
    """Attach the ``board`` tool."""
    context = registry.context

    @registry.register(
        "board",
        description=(
            "The whiteboard: create and edit a board of shapes, "
            "arrows, text, sticky notes and freehand strokes, and "
            "render it to a PNG or a live editable page. "
            "action=create makes a board (title, theme=clean|sketch, "
            "or diagram=<diagram spec dict> to build it from nodes + "
            "edges). action=add adds a shape (shape dict with id/type/"
            "x/y/w/h/props). action=move moves a shape (shape_id, x, "
            "y). action=update changes a shape (shape_id, changes "
            "dict — props merge). action=remove deletes a shape (its "
            "bindings drop with it). action=bind connects two shapes "
            "with an arrow (from_shape, to_shape, label). "
            "action=unbind drops a binding (binding_id). "
            "action=undo|redo steps the op history. action=show "
            "reports a board; action=list lists boards; action=delete "
            "removes one. action=render writes the PNG (theme, size); "
            "action=page writes the editable live page. Boards persist "
            "under <home>/boards/."
        ),
        capability=Capability.MEDIA,
    )
    def board_tool(action: str = "create", board_id: str = "",
                   title: str = "", theme: str = "",
                   diagram: dict | None = None,
                   shape: dict | None = None, shape_id: str = "",
                   x: float | None = None, y: float | None = None,
                   changes: dict | None = None,
                   from_shape: str = "", to_shape: str = "",
                   label: str = "", binding_id: str = "",
                   size: str = "", out: str = "") -> dict[str, Any]:
        store = _store(context)
        verb = (action or "create").strip().lower()
        if verb == "create":
            use_theme = (theme or "clean").strip().lower()
            if diagram is not None:
                doc = board_from_diagram(diagram, title=title,
                                         theme=use_theme)
            else:
                doc = BoardDocument.create(title, theme=use_theme)
            store.save(doc)
            result = _summary(doc)
            result["ok"] = True
            result["action"] = "create"
            return result
        if verb == "list":
            return {"ok": True, "action": "list",
                    "boards": store.list_boards()}
        if verb == "add":
            if not isinstance(shape, dict) or not shape:
                raise ValueError("board add needs a shape dict")
            doc = _load(store, board_id)
            created = doc.add_shape(shape)
            store.save(doc)
            return {"ok": True, "action": "add", "board_id": doc.id,
                    "shape": created.to_dict(),
                    "shapes": len(doc.shapes)}
        if verb == "move":
            if x is None or y is None:
                raise ValueError("board move needs x and y")
            doc = _load(store, board_id)
            moved = doc.update_shape(shape_id, x=float(x), y=float(y))
            store.save(doc)
            return {"ok": True, "action": "move", "board_id": doc.id,
                    "x": moved.x, "y": moved.y}
        if verb == "update":
            if not isinstance(changes, dict) or not changes:
                raise ValueError("board update needs a changes dict")
            doc = _load(store, board_id)
            updated = doc.update_shape(shape_id, **changes)
            store.save(doc)
            return {"ok": True, "action": "update",
                    "board_id": doc.id,
                    "shape": updated.to_dict()}
        if verb == "remove":
            doc = _load(store, board_id)
            result = doc.remove_shape(shape_id)
            store.save(doc)
            return {"ok": True, "action": "remove",
                    "board_id": doc.id,
                    "removed_bindings": result["removed_bindings"],
                    "shapes": len(doc.shapes)}
        if verb == "bind":
            doc = _load(store, board_id)
            binding = doc.bind(from_shape, to_shape, label=label)
            store.save(doc)
            return {"ok": True, "action": "bind", "board_id": doc.id,
                    "binding": binding.to_dict(),
                    "bindings": len(doc.bindings)}
        if verb == "unbind":
            doc = _load(store, board_id)
            doc.unbind(binding_id)
            store.save(doc)
            return {"ok": True, "action": "unbind",
                    "board_id": doc.id,
                    "bindings": len(doc.bindings)}
        if verb == "undo":
            doc = _load(store, board_id)
            try:
                doc.undo()
            except BoardError as exc:
                raise ValueError(str(exc)) from None
            store.save(doc)
            return {"ok": True, "action": "undo", "board_id": doc.id,
                    "shapes": len(doc.shapes),
                    "can_undo": doc.can_undo,
                    "can_redo": doc.can_redo}
        if verb == "redo":
            doc = _load(store, board_id)
            try:
                doc.redo()
            except BoardError as exc:
                raise ValueError(str(exc)) from None
            store.save(doc)
            return {"ok": True, "action": "redo", "board_id": doc.id,
                    "shapes": len(doc.shapes),
                    "can_undo": doc.can_undo,
                    "can_redo": doc.can_redo}
        if verb == "show":
            doc = _load(store, board_id)
            result = _summary(doc)
            result["ok"] = True
            result["action"] = "show"
            return result
        if verb == "delete":
            doc = _load(store, board_id)
            store.delete(doc.id)
            return {"ok": True, "action": "delete",
                    "board_id": doc.id}
        if verb == "render":
            doc = _load(store, board_id)
            dims = (1280, 720)
            if size:
                try:
                    wide, tall = size.lower().split("x")
                    dims = (int(wide), int(tall))
                except ValueError:
                    raise ValueError(
                        "board render size must be WxH, got "
                        f"{size!r}") from None
            out_dir = None
            if out:
                out_path = Path(out)
                if out_path.suffix.lower() == ".png":
                    record = render_board(
                        doc, theme=theme or None, size=dims,
                        path=str(out_path))
                else:
                    out_dir = str(out_path)
                    record = render_board(
                        doc, theme=theme or None, size=dims,
                        out_dir=out_dir)
            else:
                home = _home_of(context)
                out_dir = (str(Path(home) / "boards")
                           if home else None)
                record = render_board(doc, theme=theme or None,
                                      size=dims, out_dir=out_dir)
            record["ok"] = True
            record["action"] = "render"
            record["board_id"] = doc.id
            return record
        if verb == "page":
            doc = _load(store, board_id)
            home = _home_of(context)
            out_dir = (str(Path(home) / "boards")
                       if home else None)
            target = Path(out_dir) / f"board-{doc.id[:8]}.html" \
                if out_dir else Path(f"board-{doc.id[:8]}.html")
            path = write_board_page(doc, target, theme=theme or None)
            return {"ok": True, "action": "page", "board_id": doc.id,
                    "path": path}
        raise ValueError(f"unknown board action {action!r}")


# --- board_query: composed parity surface (wave 128) ---
_QUERY_ACTIONS = (
    "status", "home", "themes", "shapes", "create", "list", "show",
    "add", "move", "update", "remove", "bind", "unbind", "undo",
    "redo", "delete", "render", "page",
)
_QUERY_SOURCE = ("Devon whiteboard organ (typed shapes/bindings, "
                 "op history, PNG render, live editable page; "
                 "boards persist under <home>/boards/)")
_QUERY_NEEDS_BOARD = ("show", "add", "move", "update", "remove",
                      "bind", "unbind", "undo", "redo", "delete",
                      "render", "page")


def _qbad(msg):
    return {"ok": False, "error_kind": "bad_input", "error": msg,
            "source": _QUERY_SOURCE}


def _qpage(rows, limit, offset):
    rows = list(rows or [])
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _qcontext(home, context):
    if context is not None:
        return context
    if not home:
        return None
    from types import SimpleNamespace
    return SimpleNamespace(settings=SimpleNamespace(home=str(home)))


def board_query(action="status", *, board_id="", title="", theme="",
                diagram=None, shape=None, shape_id="", x=None,
                y=None, changes=None, from_shape="", to_shape="",
                label="", binding_id="", size="", out="", home="",
                limit=20, offset=0, context=None):
    """Composed whiteboard surface: paged boards/shapes/bindings/
    themes/shape-types, validation before any store/render touch,
    provenance named, honest not_found/bad_input/upstream — never
    a faked board. Mutations delegate to the board organ exactly;
    ``home`` isolates boards per tenant/chat."""
    from ..media.edit_engine.board import SHAPE_TYPES, THEMES
    action = str(action or "status").strip().lower()
    if action not in _QUERY_ACTIONS:
        return _qbad(f"unknown board action {action!r}")
    for name, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _qbad(f"{name} must be an integer")
    if limit < 1 or offset < 0:
        return _qbad("limit >= 1, offset >= 0")
    theme = str(theme or "").strip().lower()
    if theme and theme not in THEMES:
        return _qbad(f"theme must be one of {THEMES}")
    if action in _QUERY_NEEDS_BOARD and not str(board_id or "").strip():
        return _qbad(f"board {action} needs a board id")
    if action == "add" and (not isinstance(shape, dict) or not shape):
        return _qbad("board add needs a shape dict")
    if action == "add" and shape.get("type") not in SHAPE_TYPES:
        return _qbad(f"shape type must be one of {SHAPE_TYPES}")
    if action in ("move", "update", "remove") \
            and not str(shape_id or "").strip():
        return _qbad(f"board {action} needs a shape_id")
    if action == "move":
        for name, val in (("x", x), ("y", y)):
            if isinstance(val, bool) \
                    or not isinstance(val, (int, float)) \
                    or val != val or val in (float("inf"),
                                             float("-inf")):
                return _qbad(f"board move needs finite {name}")
    if action == "update" and (not isinstance(changes, dict)
                                or not changes):
        return _qbad("board update needs a changes dict")
    if action == "bind" and (not str(from_shape or "").strip()
                              or not str(to_shape or "").strip()):
        return _qbad("board bind needs from_shape and to_shape")
    if action == "unbind" and not str(binding_id or "").strip():
        return _qbad("board unbind needs a binding_id")
    if action == "create" and diagram is not None \
            and not isinstance(diagram, dict):
        return _qbad("board diagram must be a dict")
    dims = (1280, 720)
    if action == "render" and size:
        try:
            wide, tall = str(size).lower().split("x")
            dims = (int(wide), int(tall))
            if dims[0] < 1 or dims[1] < 1:
                raise ValueError
        except ValueError:
            return _qbad(f"board render size must be WxH, got {size!r}")
    ctx = _qcontext(home, context)
    try:
        if action in ("status", "home"):
            return {"ok": True, "action": action,
                    "actions": list(_QUERY_ACTIONS),
                    "themes": list(THEMES),
                    "shape_types": list(SHAPE_TYPES),
                    "source": _QUERY_SOURCE,
                    "note": "create/add/move/update/remove/bind/"
                            "unbind/undo/redo/delete/render/page "
                            "run the board organ; list/show/themes/"
                            "shapes are reads"}
        if action == "themes":
            page, meta = _qpage(
                [{"theme": t} for t in THEMES], limit, offset)
            return {"ok": True, "action": action, "themes": page,
                    **meta, "source": _QUERY_SOURCE}
        if action == "shapes":
            page, meta = _qpage(
                [{"shape_type": s} for s in SHAPE_TYPES],
                limit, offset)
            return {"ok": True, "action": action,
                    "shape_types": page, **meta,
                    "source": _QUERY_SOURCE}
        store = _store(ctx)
        if action == "create":
            use_theme = theme or "clean"
            doc = (board_from_diagram(diagram, title=title,
                                      theme=use_theme)
                   if diagram is not None
                   else BoardDocument.create(title, theme=use_theme))
            store.save(doc)
            result = _summary(doc)
            shapes_page, meta = _qpage(result.pop("shape_list"),
                                       limit, offset)
            result.pop("binding_list", None)
            return {"ok": True, "action": action, **result,
                    "shape_list": shapes_page, **meta,
                    "source": _QUERY_SOURCE}
        if action == "list":
            page, meta = _qpage(store.list_boards(), limit, offset)
            return {"ok": True, "action": action, "boards": page,
                    **meta, "source": _QUERY_SOURCE}
        doc = _load(store, str(board_id))
        if action == "show":
            result = _summary(doc)
            shapes_page, meta = _qpage(result.pop("shape_list"),
                                       limit, offset)
            bindings_page, bmeta = _qpage(
                result.pop("binding_list"), limit, offset)
            return {"ok": True, "action": action, **result,
                    "shape_list": shapes_page, **meta,
                    "binding_list": bindings_page,
                    "bindings_count": bmeta["count"],
                    "bindings_total": bmeta["total"],
                    "bindings_has_more": bmeta["has_more"],
                    "can_undo": doc.can_undo,
                    "can_redo": doc.can_redo,
                    "source": _QUERY_SOURCE}
        if action == "delete":
            store.delete(doc.id)
            return {"ok": True, "action": action,
                    "board_id": doc.id, "source": _QUERY_SOURCE}
        if action == "render":
            if out and Path(str(out)).suffix.lower() == ".png":
                record = render_board(doc, theme=theme or None,
                                      size=dims, path=str(out))
            else:
                out_dir = str(out) if out else (
                    str(Path(_home_of(ctx)) / "boards")
                    if _home_of(ctx) else None)
                record = render_board(doc, theme=theme or None,
                                      size=dims, out_dir=out_dir)
            return {"ok": True, "action": action,
                    "board_id": doc.id, **record,
                    "source": _QUERY_SOURCE}
        if action == "page":
            home_dir = _home_of(ctx)
            out_dir = (str(Path(home_dir) / "boards")
                       if home_dir else None)
            target = Path(out_dir) / f"board-{doc.id[:8]}.html" \
                if out_dir else Path(f"board-{doc.id[:8]}.html")
            path = write_board_page(doc, target,
                                    theme=theme or None)
            return {"ok": True, "action": action,
                    "board_id": doc.id, "path": path,
                    "source": _QUERY_SOURCE}
        # mutations: one organ op, then persist
        extra: dict[str, Any] = {}
        if action == "add":
            extra["shape"] = doc.add_shape(shape).to_dict()
        elif action == "move":
            moved = doc.update_shape(shape_id, x=float(x),
                                     y=float(y))
            extra = {"x": moved.x, "y": moved.y}
        elif action == "update":
            extra["shape"] = doc.update_shape(
                shape_id, **changes).to_dict()
        elif action == "remove":
            extra["removed_bindings"] = doc.remove_shape(
                shape_id)["removed_bindings"]
        elif action == "bind":
            extra["binding"] = doc.bind(
                from_shape, to_shape, label=label).to_dict()
        elif action == "unbind":
            doc.unbind(binding_id)
        elif action == "undo":
            doc.undo()
        elif action == "redo":
            doc.redo()
        store.save(doc)
        return {"ok": True, "action": action, "board_id": doc.id,
                "shapes": len(doc.shapes),
                "bindings": len(doc.bindings),
                "can_undo": doc.can_undo, "can_redo": doc.can_redo,
                **extra, "source": _QUERY_SOURCE}
    except ValueError as exc:
        msg = str(exc)
        kind = "not_found" if msg.startswith("no board") \
            else "bad_input"
        return {"ok": False, "action": action, "error_kind": kind,
                "error": msg[:400], "source": _QUERY_SOURCE}
    except BoardError as exc:
        return {"ok": False, "action": action,
                "error_kind": "bad_input",
                "error": str(exc)[:400], "source": _QUERY_SOURCE}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "action": action,
                "error_kind": "upstream",
                "error": str(exc)[:400], "source": _QUERY_SOURCE}


def format_board_query(out):
    """Plain-words rendering for TG/WA parity."""
    if not isinstance(out, dict):
        return str(out)
    if not out.get("ok"):
        return f"board: {out.get('error') or 'failed'}"
    action = out.get("action", "")
    if action in ("status", "home"):
        return ("Board ready — create/list/show/add/move/bind/"
                "undo/render/page; themes "
                + ", ".join(out.get("themes") or [])
                + "; shapes "
                + ", ".join(out.get("shape_types") or []))
    if action == "list":
        rows = out.get("boards") or []
        lines = [f"boards ({out.get('total', len(rows))}):"]
        lines += [f"- {b.get('title') or 'untitled'} "
                  f"[{str(b.get('id', ''))[:8]}] "
                  f"{b.get('shapes', '?')} shapes"
                  for b in rows] or ["(none yet)"]
        return "\n".join(lines)
    if action in ("create", "show"):
        return (f"board {out.get('title') or 'untitled'} "
                f"[{str(out.get('id', ''))[:8]}] "
                f"{out.get('theme')} · {out.get('shapes')} shapes · "
                f"{out.get('bindings')} bindings")
    if action == "themes":
        return "themes: " + ", ".join(
            r["theme"] for r in out.get("themes") or [])
    if action == "shapes":
        return "shape types: " + ", ".join(
            r["shape_type"] for r in out.get("shape_types") or [])
    if action == "render":
        return f"rendered board [{str(out.get('board_id',''))[:8]}] → {out.get('path')}"
    if action == "page":
        return f"live board page → {out.get('path')}"
    return (f"board {action} ok "
            f"[{str(out.get('board_id', ''))[:8]}] "
            f"{out.get('shapes', '')} shapes".strip())
