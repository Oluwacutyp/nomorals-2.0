"""Photo-editor tool: ``photo_editor`` — the brain's answer to
"open this photo" / "edit this photo".

One tool, action-dispatched, over
:mod:`nomorals.media.photo_editor`; the organ owns the document,
the PSD format and the store — this module is only the surface.

``action=open`` opens a PSD file (``path``) into the Studio
store and reports its layers. ``action=edit`` applies one ladder
edit (``op`` = crop / enhance / develop, ``params``) to the open
document. ``action=undo`` / ``action=redo`` step the history.
``action=show`` reports a document; ``action=list`` lists the open
ones; ``action=save`` writes the document back as PSD (``path``,
or the store copy when omitted); ``action=render`` writes the
current composite PNG; ``action=page`` writes the Studio page
(plain HTML, no scripts) and reports its path.

Wave 206 composes the organ into one validated query surface —
``photo_editor_query`` + ``format_photo_editor_query`` — for
endpoint / brain / plain-words parity: status/home/actions/ops/
documents/document/layers/info/history/latest reads paged, and
open/edit/layer/undo/redo/save/render/page/delete POST-only so
paths and edit params never ride a query string. Validation runs
before the store or any file is touched; catalogue reads touch
nothing and store reads create nothing. No such photo/layer/
latest is not_found, an ambiguous prefix or garbage field is
bad_input, a damaged PSD or symlinked store/folder is refused, a
corrupt/unwritable store is unavailable, and caller input is
never echoed back in an error. Edits checkpoint through the
store, so undo/redo work after a reload — they used to crash on
the empty in-memory snapshot stack. Home is explicit > context
(home_path/home) > NM_HOME > ~/.nomorals; home_path and NM_HOME
used to be ignored on this surface.
"""

from __future__ import annotations

import math
import os
import re
from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..media.photo_editor.document import (
    EDIT_OPS,
    PhotoDocument,
    PhotoEditorError,
)
from ..media.photo_editor.page import photo_page_html
from ..media.photo_editor.store import PhotoStore, default_photo_dir

__all__ = [
    "PHOTO_EDITOR_QUERY_ACTIONS", "format_photo_editor_query",
    "parse_photo_request", "photo_editor_is_write",
    "photo_editor_query", "register",
]


_PSD_RE = re.compile(r"([^\s\"']+\.psd)", re.IGNORECASE)


def parse_photo_request(
        text: str, known: list[tuple[str, str]]
        ) -> tuple[str, str] | None:
    """Natural phrasing -> (verb, ref) for the photo editor, or None.

    Matches only when the text names a ``.psd`` path (``open``) or
    an already-open document by id or title (``show`` / ``edit``) —
    a bare "open this photo" with nothing to open it from is not a
    match, so the hook never steals an unrelated question.
    Garbage types refuse as no-match instead of crashing or
    char-splitting a bare string of known documents.
    """
    if not isinstance(text, str) or not isinstance(known, (list, tuple)):
        return None
    low = text.lower()
    if "photo" not in low and "psd" not in low:
        return None
    match = _PSD_RE.search(text)
    if match is not None and ("open" in low or "edit" in low):
        return ("open", match.group(1))
    for pair in known:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            continue
        ident, title = pair
        if not isinstance(ident, str):
            continue
        for name in (title, ident):
            if isinstance(name, str) and name \
                    and name.lower() in low:
                if "edit" in low:
                    return ("edit", ident)
                if "show" in low or "open" in low:
                    return ("show", ident)
    return None


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    if settings is None:
        return None
    home = getattr(settings, "home_path", None) or getattr(
        settings, "home", None)
    if isinstance(home, (str, os.PathLike)) and str(home).strip():
        return os.path.expanduser(os.fspath(home))
    return None


def _resolve_home(context: Any, home: Any = None) -> str:
    """Explicit home, then the context's, then NM_HOME, then
    ~/.nomorals (via the organ's own default_photo_dir seam)."""
    if isinstance(home, (str, os.PathLike)) and str(home).strip():
        return os.path.expanduser(os.fspath(home))
    from_context = _home_from_context(context)
    if from_context:
        return from_context
    return str(Path(default_photo_dir()).parent.parent)


def _store(context: Any, home: Any = None, *,
           create: bool = False) -> PhotoStore:
    return PhotoStore(home=_resolve_home(context, home),
                      create=create)


# ── photo_editor_query: parity composition (Wave 206) ─────────
# Composes the photo organ exactly — the same PhotoDocument /
# PhotoStore / photo_page_html the brain tool and chat /photo
# drive. No second document model, PSD parser or store.

PHOTO_EDITOR_QUERY_ACTIONS = (
    "status", "home", "actions", "ops", "documents", "document",
    "layers", "info", "history", "latest",
    "open", "edit", "layer", "undo", "redo", "save", "render",
    "page", "delete")
_PE_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "list": "documents", "show": "document",
               "last": "latest", "remove": "delete",
               "edits": "history"}
_PE_WRITE_ACTIONS = frozenset(
    ("open", "edit", "layer", "undo", "redo", "save", "render",
     "page", "delete"))
_PE_SOURCE = (
    "Devon photo editor organ (nomorals.media.photo_editor — "
    "native layered PSD documents in <home>/data/photo_editor, "
    "crop/enhance/develop through the existing image ladder, "
    "layer visibility/opacity, checkpoint undo/redo, composite "
    "PNG render and Studio page; provenance the owner's own PSD "
    "files, nothing faked)")
_PE_OPS = (
    {"name": "crop", "kind": "edit",
     "params": "box=[l, t, r, b] in canvas coordinates",
     "description": "Crop the canvas and every layer to the box"},
    {"name": "enhance", "kind": "edit",
     "params": "brightness/contrast/sharpness/color, "
               "layer=<index> (default topmost visible)",
     "description": "Enhance one layer through the image ladder"},
    {"name": "develop", "kind": "edit",
     "params": "legacy sliders or dotted LightCraft controls "
               "(light.exposure, wb.temp, curve.master, "
               "geometry.rotate, profile.id) or settings={...}, "
               "layer=<index>",
     "description": "Develop one layer through the develop stage"},
    {"name": "layer", "kind": "layer-state",
     "params": "layer=<index|name>, visible=true|false, "
               "opacity=0..255",
     "description": "Toggle a layer's visibility / opacity, "
                    "journaled and undoable"},
)
_PE_RELEVANCE = {
    "query": ("actions", "ops", "documents", "layers", "info",
              "history"),
    "doc_id": ("document", "layers", "info", "history", "edit",
               "layer", "undo", "redo", "save", "render", "page",
               "delete"),
    "path": ("open", "save"),
    "op": ("edit",),
    "params": ("edit", "layer"),
    "out": ("render", "page"),
    "layer": ("edit", "layer"),
    "visible": ("layer",),
    "opacity": ("layer",),
    "title": ("open",),
}
_PE_REQUIRED = {
    "document": ("doc_id",), "layers": ("doc_id",),
    "info": ("doc_id",), "history": ("doc_id",),
    "open": ("path",), "edit": ("doc_id", "op"),
    "layer": ("doc_id",), "undo": ("doc_id",),
    "redo": ("doc_id",), "save": ("doc_id",),
    "render": ("doc_id", "out"), "page": ("doc_id", "out"),
    "delete": ("doc_id",),
}
_SECRET_KEY = re.compile(
    r"token|secret|password|passwd|api[_-]?key|credential|auth",
    re.IGNORECASE)


def photo_editor_is_write(action: Any) -> bool:
    """True when the action carries paths/params or writes
    (POST-only): open/edit/layer/undo/redo/save/render/page/
    delete change the store or write a file."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _PE_ALIASES.get(act, act) in _PE_WRITE_ACTIONS


def _pe_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _PE_SOURCE, **extra}
    out["reply"] = format_photo_editor_query(out)
    return out


def _pe_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _pe_scrub(value: Any) -> Any:
    """History params never echo a secret-shaped value."""
    if isinstance(value, dict):
        return {key: ("[redacted]" if _SECRET_KEY.search(str(key))
                      else _pe_scrub(item))
                for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_pe_scrub(item) for item in value]
    return value


def _pe_check_value(value: Any, field: str) -> None:
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{field} must be a finite number")
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            _pe_check_value(item, field)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str) or not key.strip():
                raise ValueError(
                    f"{field} keys must be non-empty strings")
            _pe_check_value(item, field)
        return
    raise ValueError(
        f"{field} values must be JSON values (string, number, "
        "bool, list or object)")


def _pe_bool(value: Any, field: str) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in (
            "true", "false"):
        return value.strip().lower() == "true"
    raise ValueError(f"{field} must be true or false")


def _pe_opacity(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError("opacity must be an integer 0..255")
    if isinstance(value, str):
        if not value.strip().lstrip("-+").isdigit():
            raise ValueError("opacity must be an integer 0..255")
        value = int(value.strip())
    if not isinstance(value, int) or not 0 <= value <= 255:
        raise ValueError("opacity must be an integer 0..255")
    return value


def _summary(doc: PhotoDocument, doc_id: str) -> dict[str, Any]:
    return {
        "id": doc_id,
        "title": doc.title,
        "size": [doc.width, doc.height],
        "layers": len(doc.layers),
        "pixel_layers": sum(
            1 for layer in doc.layers if layer.kind == "pixels"),
        "layer_list": [layer.to_dict() for layer in doc.layers],
        "history": _pe_scrub(list(doc.history)),
        "notes": list(doc.notes),
    }


def _doc_row(row: dict[str, Any]) -> dict[str, Any]:
    layers = row.get("layers")
    return {
        "id": row.get("id"),
        "title": row.get("title") or "",
        "width": row.get("width"),
        "height": row.get("height"),
        "layers": len(layers) if isinstance(layers, list) else 0,
        "updated_at": row.get("updated_at"),
        "damaged": bool(row.get("damaged")),
        **({"error": row.get("error")} if row.get("damaged")
           else {}),
    }


def _atomic_write(target: Path, data: bytes) -> int:
    """Write via tmp+replace: a symlinked target is swapped
    itself, never followed into its target file."""
    if target.is_dir():
        raise PhotoEditorError(
            "that output path is a directory", kind="refused")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, target)
    except OSError as exc:
        raise PhotoEditorError(
            f"that output cannot be written: "
            f"{exc.strerror or exc}", kind="unavailable") from exc
    return len(data)


def photo_editor_query(action: str = "status", *, query: str = "",
                       doc_id: str = "", path: str = "",
                       op: str = "", params: Any = None,
                       out: str = "", layer: Any = None,
                       visible: Any = None, opacity: Any = None,
                       title: str = "", limit: Any = 20,
                       offset: Any = 0, home: Any = None,
                       context: Any = None) -> dict[str, Any]:
    """Compose the photo organ exactly. ``limit``/``offset`` page
    every list with count/total/has_more and no repeat or skip."""
    if action is not None and not isinstance(action, str):
        return _pe_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _PE_ALIASES.get(raw, raw)
    if action not in PHOTO_EDITOR_QUERY_ACTIONS:
        return _pe_err(
            "unknown photo editor action — one of "
            f"{', '.join(PHOTO_EDITOR_QUERY_ACTIONS)}",
            action=action)
    for fname, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _pe_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _pe_err("limit must be >= 1 and offset >= 0",
                       action=action)
    fields = {"query": query, "doc_id": doc_id, "path": path,
              "op": op, "out": out, "title": title}
    for fname, value in fields.items():
        if value is not None and not isinstance(value, str):
            return _pe_err(f"{fname} must be a string",
                           action=action)
        fields[fname] = (value or "").strip()
    if home is not None and not (
            isinstance(home, (str, os.PathLike))
            and str(home).strip()):
        return _pe_err("home must be a path string", action=action)
    # Typed params validate before anything is touched.
    try:
        if params is not None and not isinstance(params, dict):
            raise ValueError(
                "params must be an object of edit settings")
        clean_params: dict[str, Any] = dict(params or {})
        _pe_check_value(clean_params, "params")
        visible_flag = _pe_bool(visible, "visible")
        opacity_level = _pe_opacity(opacity)
        if layer is not None and (
                isinstance(layer, bool)
                or not isinstance(layer, (str, int))
                or (isinstance(layer, str) and not layer.strip())):
            raise ValueError("layer must be an index or a name")
    except ValueError as exc:
        return _pe_err(str(exc), action=action)
    given = {"query": bool(fields["query"]),
             "doc_id": bool(fields["doc_id"]),
             "path": bool(fields["path"]),
             "op": bool(fields["op"]),
             "params": params is not None,
             "out": bool(fields["out"]),
             "layer": layer is not None,
             "visible": visible is not None,
             "opacity": opacity is not None,
             "title": bool(fields["title"])}
    for fname, actions in _PE_RELEVANCE.items():
        if given[fname] and action not in actions:
            return _pe_err(
                f"{fname} belongs to {'/'.join(actions)}; "
                f"{action} does not take it", action=action)
    for fname in _PE_REQUIRED.get(action, ()):
        if not fields[fname]:
            return _pe_err(f"{action} needs {fname}=",
                           action=action)
    for fname in ("path", "out"):
        if "\x00" in fields[fname]:
            return _pe_err(f"{fname} must be a plain path",
                           action=action)
    edit_op = fields["op"].lower()
    if action == "edit":
        if edit_op not in EDIT_OPS:
            return _pe_err(
                "edit op must be one of "
                f"{', '.join(EDIT_OPS)}", action=action)
        if layer is not None:
            if "layer" in clean_params:
                return _pe_err(
                    "layer given twice — params or layer=, "
                    "not both", action=action)
            if isinstance(layer, str) and not layer.strip() \
                    .lstrip("-+").isdigit():
                return _pe_err(
                    "edit layer must be a layer index",
                    action=action)
            clean_params["layer"] = layer
        if edit_op == "crop":
            box = clean_params.get("box")
            if isinstance(box, (str, bytes)) or not isinstance(
                    box, (list, tuple)) or len(box) != 4 or any(
                    isinstance(v, bool)
                    or not isinstance(v, int) for v in box):
                return _pe_err(
                    "crop needs params box=[l, t, r, b] integers",
                    action=action)
            extra = sorted(set(clean_params) - {"box"})
            if extra:
                return _pe_err(
                    "crop does not take params "
                    f"{', '.join(extra)}", action=action)
        else:
            for key, value in clean_params.items():
                if key == "layer":
                    if isinstance(value, bool) or not isinstance(
                            value, int) or value < 0:
                        return _pe_err(
                            "params layer must be a layer index "
                            ">= 0", action=action)
                elif key == "settings":
                    if not isinstance(value, dict):
                        return _pe_err(
                            "params settings must be an object",
                            action=action)
                elif not isinstance(value, (int, float, str, bool)):
                    return _pe_err(
                        f"params {key} must be a number or a name",
                        action=action)
    if action == "layer":
        ref = layer if layer is not None else clean_params.get(
            "layer")
        if ref is None or (isinstance(ref, str)
                           and not ref.strip()):
            return _pe_err(
                "layer needs layer= (an index or a name)",
                action=action)
        if isinstance(ref, bool) or not isinstance(ref, (str, int)):
            return _pe_err(
                "layer must be an index or a name", action=action)
        try:
            if visible_flag is None and "visible" in clean_params:
                visible_flag = _pe_bool(
                    clean_params["visible"], "visible")
            if opacity_level is None and "opacity" in clean_params:
                opacity_level = _pe_opacity(clean_params["opacity"])
        except ValueError as exc:
            return _pe_err(str(exc), action=action)
        extra = sorted(set(clean_params)
                       - {"layer", "visible", "opacity"})
        if extra:
            return _pe_err(
                f"layer does not take params {', '.join(extra)}",
                action=action)
        if visible_flag is None and opacity_level is None:
            return _pe_err(
                "layer needs visible= and/or opacity= "
                "(opacity 0 is a real value)", action=action)

    home_path = _resolve_home(context, home)
    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(PHOTO_EDITOR_QUERY_ACTIONS),
        "post_only": [a for a in PHOTO_EDITOR_QUERY_ACTIONS
                      if photo_editor_is_write(a)],
        "source": _PE_SOURCE}
    q = fields["query"].lower()

    def _finish(out: dict[str, Any]) -> dict[str, Any]:
        out["reply"] = format_photo_editor_query(out)
        return out

    def _catalogue(rows: list[dict[str, Any]], key: str):
        rows = [r for r in rows if not q or q in " ".join(
            str(r.get(k, "")) for k in r).lower()]
        page, meta = _pe_page(rows, limit, offset)
        return _finish({**base, key: page, **meta})

    # Catalogue reads touch no store and no file.
    if action == "actions":
        return _catalogue(
            [{"name": a, "write": photo_editor_is_write(a)}
             for a in PHOTO_EDITOR_QUERY_ACTIONS], "catalogue")
    if action == "ops":
        return _catalogue([dict(row) for row in _PE_OPS], "ops")
    if action == "home":
        return _finish({**base, "home": home_path,
                        "store": default_photo_dir(home_path)})

    store = _store(context, home)
    try:
        if action in ("status", "documents", "latest"):
            rows = [_doc_row(row) for row in store.list_docs()]
            if action == "status":
                return _finish({
                    **base, "home": home_path,
                    "store": default_photo_dir(home_path),
                    "documents": len(rows),
                    "damaged": sum(1 for r in rows if r["damaged"]),
                    "ops": [row["name"] for row in _PE_OPS]})
            if action == "documents":
                return _catalogue(rows, "documents")
            healthy = [r for r in rows if not r["damaged"]]
            if not healthy:
                return _pe_err(
                    "no photos open yet — open a PSD first",
                    kind="not_found", action=action)
            latest = max(
                healthy,
                key=lambda r: (r["updated_at"] or 0, r["id"]))
            doc = store.load(str(latest["id"]))
            if doc is None:
                return _pe_err("no such open photo",
                               kind="not_found", action=action)
            return _finish({**base, "latest": _summary(
                doc, str(latest["id"]))})

        if action == "open":
            src = Path(fields["path"]).expanduser()
            if not src.exists():
                return _pe_err("no such PSD file",
                               kind="not_found", action=action)
            doc = PhotoDocument.open_psd(
                src, title=fields["title"])
            write_store = _store(context, home, create=True)
            ident = write_store.save(doc)
            out = {**base, **_summary(doc, ident),
                   "written": True}
            if write_store.last_quarantine:
                out["quarantined"] = write_store.last_quarantine
            return _finish(out)

        # Everything below names one stored document.
        ident = store.resolve(fields["doc_id"])
        if ident is None:
            return _pe_err("no such open photo",
                           kind="not_found", action=action)
        if action == "delete":
            write_store = _store(context, home, create=True)
            if not write_store.delete(ident):
                return _pe_err("no such open photo",
                               kind="not_found", action=action)
            return _finish({**base, "id": ident, "deleted": True,
                            "written": True})

        if action in ("undo", "redo"):
            write_store = _store(context, home, create=True)
            before = write_store.load(ident)
            history = list(before.history) if before else []
            stepped = (write_store.undo(ident) if action == "undo"
                       else write_store.redo(ident))
            if stepped is None:
                doc = before
                out = {**base, **_summary(doc, ident),
                       "undone" if action == "undo" else "redone":
                       None,
                       "note": f"nothing to {action}"}
                return _finish(out)
            entry = None
            if action == "undo" and history:
                entry = history[-1]
            elif action == "redo" and stepped.history:
                entry = stepped.history[-1]
            out = {**base, **_summary(stepped, ident),
                   "undone" if action == "undo" else "redone":
                   _pe_scrub(entry), "written": True}
            return _finish(out)

        doc = store.load(ident)
        if doc is None:
            return _pe_err("no such open photo",
                           kind="not_found", action=action)

        if action == "document":
            summary = _summary(doc, ident)
            page, meta = _pe_page(
                [r for r in summary["layer_list"]
                 if not q or q in str(r.get("name", "")).lower()],
                limit, offset)
            summary["layer_list"] = page
            return _finish({**base, **summary, **meta,
                            "can_undo": store.can_undo(ident),
                            "can_redo": store.can_redo(ident)})
        if action == "layers":
            rows = [{"index": i, **row} for i, row in enumerate(
                layer.to_dict() for layer in doc.layers)]
            rows = [r for r in rows if not q or q in str(
                r.get("name", "")).lower()]
            page, meta = _pe_page(rows, limit, offset)
            summary = _summary(doc, ident)
            summary["layer_list"] = page
            return _finish({**base, **summary, **meta})
        if action == "info":
            features = []
            for layer_obj in doc.layers:
                row = layer_obj.to_dict()
                features.append({
                    "name": row["name"], "kind": row["kind"],
                    "visible": row["visible"],
                    "opacity": row["opacity"],
                    "adjustment": row.get("adjustment"),
                    "fill": row.get("fill"),
                    "effects": row.get("effects"),
                    "text": row.get("text"),
                    "smart_filters": row.get("smart_filters")})
            summary = _summary(doc, ident)
            page, meta = _pe_page(
                [r for r in features
                 if not q or q in str(r.get("name", "")).lower()],
                limit, offset)
            return _finish({**base, **summary, "features": page,
                            **meta})
        if action == "history":
            rows = [{"index": i, **_pe_scrub(entry)}
                    for i, entry in enumerate(doc.history)]
            rows = [r for r in rows if not q or q in str(
                r.get("op", "")).lower()]
            page, meta = _pe_page(rows, limit, offset)
            summary = _summary(doc, ident)
            summary["history"] = page
            return _finish({**base, **summary, **meta})

        if action in ("edit", "layer"):
            # Apply in memory first: a refused edit checkpoints
            # nothing and writes nothing.
            if action == "edit":
                edit_params = dict(clean_params)
                if isinstance(edit_params.get("box"), list):
                    edit_params["box"] = tuple(edit_params["box"])
                doc.apply_edit(edit_op, **edit_params)
            else:
                doc.set_layer_state(
                    layer if layer is not None
                    else clean_params.get("layer"),
                    visible=visible_flag, opacity=opacity_level)
            write_store = _store(context, home, create=True)
            write_store.checkpoint(ident)
            write_store.save(doc, doc_id=ident)
            out = {**base, **_summary(doc, ident),
                   "written": True, "can_undo": True,
                   "can_redo": False}
            if action == "edit":
                out["edit"] = edit_op
            else:
                out["layer"] = (layer if layer is not None
                                else clean_params.get("layer"))
            if write_store.last_quarantine:
                out["quarantined"] = write_store.last_quarantine
            return _finish(out)

        if action == "save":
            if fields["path"]:
                saved = doc.save_psd(
                    Path(fields["path"]).expanduser())
            else:
                write_store = _store(context, home, create=True)
                write_store.save(doc, doc_id=ident)
                saved = str(write_store.psd_path(ident))
            return _finish({**base, **_summary(doc, ident),
                            "saved": saved, "written": True})
        if action == "render":
            target = Path(fields["out"]).expanduser()
            size = _atomic_write(target, doc.render_png_bytes())
            return _finish({**base, **_summary(doc, ident),
                            "rendered": str(target),
                            "bytes": size, "written": True})
        if action == "page":
            target = Path(fields["out"]).expanduser()
            size = _atomic_write(
                target,
                photo_page_html(doc, doc_id=ident).encode("utf-8"))
            return _finish({**base, **_summary(doc, ident),
                            "page": str(target), "bytes": size,
                            "written": True})
    except PhotoEditorError as exc:
        return _pe_err(str(exc), kind=exc.kind or "refused",
                       action=action)
    except OSError as exc:
        return _pe_err(
            f"photo store is unavailable: {exc.strerror or exc}",
            kind="unavailable", action=action)
    return _pe_err("unknown photo editor action", action=action)


def format_photo_editor_query(out: dict[str, Any]) -> str:
    """Plain-words reply, identical on Telegram and WhatsApp."""
    if not isinstance(out, dict):
        return "photo editor: no answer"
    if not out.get("ok"):
        return f"photo editor: {out.get('error') or 'failed'}"
    action = out.get("action") or "status"
    if action == "status":
        return (f"photos: {out.get('documents', 0)} open"
                + (f", {out['damaged']} damaged"
                   if out.get("damaged") else "")
                + f" — ops: {', '.join(out.get('ops') or [])}")
    if action == "home":
        return f"photo store: {out.get('store')}"
    if action in ("actions", "ops"):
        key = "catalogue" if action == "actions" else "ops"
        rows = out.get(key) or []
        lines = [f"photo {action} ({out.get('total', len(rows))}):"]
        lines += [f"  {row.get('name')}"
                  + (" (write)" if row.get("write") else "")
                  for row in rows]
        return "\n".join(lines)
    if action == "documents":
        rows = out.get("documents") or []
        if not rows:
            return "no photos open yet — /photo open <path.psd>"
        lines = [f"photos ({out.get('total', len(rows))}):"]
        for row in rows:
            if row.get("damaged"):
                lines.append(
                    f"  {str(row.get('id'))[:8]} — damaged: "
                    f"{row.get('error')}")
            else:
                lines.append(
                    f"  {str(row.get('id'))[:8]} — "
                    f"{row.get('title') or 'untitled'} "
                    f"{row.get('width')}x{row.get('height')}, "
                    f"{row.get('layers')} layer(s)")
        return "\n".join(lines)
    if action == "delete":
        return f"photo {str(out.get('id'))[:8]} deleted."
    doc = out.get("latest") if action == "latest" else out
    if isinstance(doc, dict) and doc.get("id"):
        size = doc.get("size") or []
        head = f"photo {str(doc.get('id'))[:8]}"
        if len(size) == 2:
            head += (f" — {doc.get('title') or 'untitled'} "
                     f"{size[0]}x{size[1]}")
        lines = [head, f"  {doc.get('layers', 0)} layer(s)"]
        for row in doc.get("layer_list") or []:
            lines.append(
                f"  {row.get('name')} — {row.get('kind')} "
                f"{row.get('width')}x{row.get('height')}"
                + ("" if row.get("visible", True)
                   else " (hidden)"))
        if action == "history":
            lines = [head,
                     f"  {out.get('total', 0)} edit(s)"]
            for entry in out.get("history") or []:
                lines.append(f"  edit: {entry.get('op')}")
        else:
            for entry in doc.get("history") or []:
                if isinstance(entry, dict):
                    lines.append(f"  edit: {entry.get('op')}")
        for note in doc.get("notes") or []:
            lines.append(f"  note: {note}")
        if out.get("saved"):
            lines.append(f"saved as PSD: {out['saved']}")
        if out.get("rendered"):
            lines.append(f"rendered PNG: {out['rendered']}")
        if out.get("page"):
            lines.append(f"studio page: {out['page']}")
        if out.get("note"):
            lines.append(str(out["note"]))
        return "\n".join(lines)
    return "photo editor: done"


_LEGACY_KEYS = (
    "ok", "id", "title", "size", "layers", "pixel_layers",
    "layer_list", "history", "notes", "documents", "count",
    "features", "edit", "layer", "undone", "redone", "note",
    "saved", "rendered", "page", "deleted")


def register(registry: Any) -> None:
    """Attach the ``photo_editor`` tool. The brain delegates to
    the same photo_editor_query the endpoint and plain words use;
    legacy result shapes are preserved."""
    context = registry.context

    @registry.register(
        "photo_editor",
        description=(
            "Devon Studio's native photo editor (the PhotoCraft "
            "port): open a PSD file as a layered document, edit it "
            "through the image ladder, and save it back as PSD. "
            "action=open opens a PSD (path) into the Studio store. "
            "action=edit applies one edit (op=crop with "
            "box=[l,t,r,b], op=enhance with brightness/contrast/"
            "sharpness/color, op=develop with the legacy sliders "
            "brightness/contrast/exposure/shadows/highlights/"
            "saturation or the full LightCraft controls as dotted "
            "keys — light.exposure, wb.temp/tint, curve.master, "
            "mixer.red.hue, grading.shadows.hue, geometry.rotate, "
            "profile.id — or a whole settings dict under "
            "'settings'; layer=<index> picks the layer, default "
            "the topmost visible one). "
            "action=undo|redo steps the op history (checkpointed, "
            "survives reload). action=layer "
            "toggles a layer (layer=<index|name>, visible=<bool>, "
            "opacity=<0-255>). action=info reports each layer's "
            "adjustments, effects, text and smart filters. "
            "action=show reports a document; action=list lists "
            "open documents. action=save writes the document as "
            "PSD (path, or the store copy when omitted). action="
            "render writes the current composite PNG. action=page "
            "writes the Studio photo page (plain HTML). "
            "action=delete removes an open document. Documents "
            "persist under <home>/data/photo_editor/."
        ),
        capability=Capability.MEDIA,
    )
    def photo_editor_tool(action: str = "open", doc_id: str = "",
                          path: str = "", op: str = "",
                          params: dict | None = None,
                          out: str = "") -> dict[str, Any]:
        verb = (action or "open").strip().lower() \
            if isinstance(action, str) else action
        result = photo_editor_query(
            verb, doc_id=doc_id, path=path, op=op, params=params,
            out=out, limit=100000, context=context)
        if not result.get("ok"):
            raise ValueError(str(result.get("error")
                                 or "photo editor failed"))
        legacy = {key: result[key] for key in _LEGACY_KEYS
                  if key in result}
        if result.get("action") == "documents":
            # Legacy list rows are the raw meta rows.
            store = _store(context)
            legacy["documents"] = store.list_docs()
            legacy["count"] = len(legacy["documents"])
        return legacy
