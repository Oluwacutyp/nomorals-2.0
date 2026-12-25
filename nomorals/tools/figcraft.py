"""FigCraft: open, read, edit, prototype, render and save real
.figcraft interface designs — plus live two-editor collaboration
(FigCraft port of storytold/figcraft — a clean-room interface
design and prototyping app).

A thin surface over :mod:`nomorals.media.design` — the organ
owns the .figcraft package, the document model, the auto-layout
engine, the component system, the prototype flows, the
collaborative editing core and the frame renderer; the tool only
routes arguments and shapes the reply. Pure local work, stdlib +
PIL only, no upload, no retention. Writes output files, so
FS_WRITE.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..media.design import (
    DesignDocument,
    DesignEditor,
    DesignError,
    add_interaction,
    flows,
    render_frame,
    resolve_instance,
    run_parity,
    verify_attribution,
)
from ..media.design.session import SessionClient, SessionServer

__all__ = ["register", "figcraft_query",
           "format_figcraft_query", "FIGCRAFT_QUERY_ACTIONS"]

_ACTIONS = ("inspect", "create", "add", "set", "style", "text",
            "component", "instance", "prototype", "render", "collab",
            "parity", "attribution")


def register(registry: Any) -> None:
    """Attach the figcraft family to a registry."""
    @registry.register(
        "figcraft",
        description=(
            "Open, read, edit, prototype, render and save real "
            ".figcraft interface designs, local and uncapped — "
            "inspect frames, components, variants, instances, "
            "auto-layout, styles, tokens and prototype flows; add "
            "frames, rectangles and text, restyle fills and tokens, "
            "wire prototype interactions, resolve component "
            "instances, render a frame to PNG, or run a live "
            "two-editor collaboration session that merges "
            "concurrently. Edits preserve the untouched nodes "
            "byte-for-byte. FigCraft actions (design model + "
            "fidelity-preserving edits + frame renderer + collab "
            "core): inspect=<read the design inventory, "
            "sources=[path]>; create=<blank design, output=<path>, "
            "title=<t>>; add=<add a node, kind=<rect|text|frame>, "
            "parent=<id>, name=<n>, x=<px>, y=<px>, width=<px>, "
            "height=<px>, fill=<#hex>, text=<t>>; set=<set a text "
            "node's characters or a node's fill, node=<id>, "
            "text=<t>, fill=<#hex>>; style=<restyle a node, "
            "node=<id>, fill=<#hex>, opacity=<0-1>, name=<n>, "
            "corner_radius=<px>>; text=<set text, node=<id>, "
            "text=<t>>; component=<add a component or resolve an "
            "instance, kind=<component|instance|resolve>, "
            "parent=<id>, source=<id>, node=<id>>; instance=<add an "
            "instance of a component, parent=<id>, source=<id>>; "
            "prototype=<wire an interaction or list flows, "
            "kind=<interaction|flows>, node=<id>, trigger=<on_click>, "
            "action=<navigate>, destination=<id>, page=<id>>; "
            "render=<render a frame to PNG, node=<id>, output=<path>>; "
            "collab=<run a two-editor merge simulation on a design, "
            "sources=[path]>; parity=<run the machine-checked parity "
            "TOML>; attribution=<verify the SHA-256 attribution DB>. "
            "action=<inspect|create|add|set|style|text|component|"
            "instance|prototype|render|collab|parity|attribution>; "
            "sources=<list of .figcraft paths>; output=<path to write>."
        ),
        capability=Capability.FS_WRITE,
    )
    def figcraft_tool(action: str = "inspect",
                      sources: list[str] | None = None,
                      output: str = "", text: str = "",
                      node: int = 0, parent: int = 0, source: int = 0,
                      page: int = 0, kind: str = "",
                      name: str = "", x: float = 0.0, y: float = 0.0,
                      width: float = 0.0, height: float = 0.0,
                      fill: str = "", title: str = "",
                      trigger: str = "on-click", interaction: str = "navigate",
                      destination: int = 0, opacity: float = -1.0,
                      corner_radius: float = -1.0,
                      path: str = "", out: str = "",
                      ) -> dict[str, Any]:
        return _figcraft_run(
            action=action, sources=sources, output=output,
            text=text, node=node, parent=parent, source=source,
            page=page, kind=kind, name=name, x=x, y=y,
            width=width, height=height, fill=fill, title=title,
            trigger=trigger, interaction=interaction,
            destination=destination, opacity=opacity,
            corner_radius=corner_radius, path=path, out=out)


def _figcraft_run(action: str = "inspect",
                  sources: list[str] | None = None,
                  output: str = "", text: str = "",
                  node: int = 0, parent: int = 0, source: int = 0,
                  page: int = 0, kind: str = "",
                  name: str = "", x: float = 0.0, y: float = 0.0,
                  width: float = 0.0, height: float = 0.0,
                  fill: str = "", title: str = "",
                  trigger: str = "on-click", interaction: str = "navigate",
                  destination: int = 0, opacity: float = -1.0,
                  corner_radius: float = -1.0,
                  path: str = "", out: str = "",
                  ) -> dict[str, Any]:
    action = (action or "inspect").lower()
    if action not in _ACTIONS:
        raise ValueError(f"unknown figcraft action {action!r}; use "
                         f"one of {', '.join(_ACTIONS)}")
    sources = list(sources or [])
    if path and not sources:
        sources = [path]
    if out and not output:
        output = out
    if action == "parity":
        result = run_parity()
        failed_ids = list(result["failed"])
        return {"ok": not failed_ids, "passed": result["passed"],
                "failed": len(failed_ids),
                "failed_ids": failed_ids,
                "reply": f"figcraft parity: {result['passed']} "
                         f"passed, {len(failed_ids)} failed"
                         + (f" ({', '.join(failed_ids)})" if failed_ids else "")
                         + "."}
    if action == "attribution":
        result = verify_attribution()
        return {"ok": not result["failed"], "verified": result["verified"],
                "failed": len(result["failed"]),
                "skipped": len(result["skipped"]),
                "failed_items": result["failed"],
                "skipped_items": result["skipped"],
                "reply": f"figcraft attribution: {result['verified']} "
                         f"verified, {len(result['failed'])} failed, "
                         f"{len(result['skipped'])} skipped."}
    if action == "create":
        if not output:
            raise ValueError("figcraft create needs output=<path>")
        doc = DesignDocument.blank(title or "Untitled")
        saved = doc.to_bytes()
        out_path = Path(output).expanduser()
        out_path.write_bytes(saved)
        return {"ok": True, "output": str(out_path),
                "nodes": len(doc.nodes), "size_after": len(saved),
                "reply": f"created blank .figcraft at {out_path}."}
    if action == "collab":
        if not sources:
            raise ValueError("figcraft collab needs a source .figcraft")
        doc = DesignDocument.from_bytes(Path(sources[0]).read_bytes())
        server = SessionServer(doc)
        alice = SessionClient(server, "alice")
        bob = SessionClient(server, "bob")
        alice.connect()
        bob.connect()
        text_nodes = [nid for nid, n in doc.nodes.items()
                      if n.get("type") == "text"]
        rect_nodes = [nid for nid, n in doc.nodes.items()
                      if n.get("type") == "rectangle"]
        if text_nodes:
            alice.set_text(text_nodes[0], "Alice text")
        if rect_nodes:
            bob.set_fill(rect_nodes[0], "#ff0000")
        alice.receive()
        bob.receive()
        alice.receive()
        bob.receive()
        assert alice.doc is not None and bob.doc is not None
        converged = alice.doc.to_dict() == bob.doc.to_dict()
        return {"ok": True, "converged": converged,
                "alice_nodes": len(alice.doc.nodes),
                "bob_nodes": len(bob.doc.nodes),
                "reply": "two-editor simulation: "
                         + ("both editors converged."
                            if converged else
                            "editors DIVERGED — merge is broken.")}
    if action == "inspect":
        if not sources:
            raise ValueError("figcraft inspect needs a source .figcraft")
        doc = DesignDocument.from_bytes(Path(sources[0]).read_bytes())
        summary = doc.to_dict()
        kinds: dict[str, int] = {}
        for n in doc.nodes.values():
            kinds[str(n.get("type"))] = kinds.get(str(n.get("type")), 0) + 1
        summary["kinds"] = kinds
        summary["reply"] = (
            f"{sources[0]}: .figcraft, {len(doc.nodes)} node(s), "
            f"{len(doc.pages)} page(s), {len(doc.images)} image(s), "
            f"{len(doc.styles)} style(s).")
        return summary
    if action == "render":
        if not sources:
            raise ValueError("figcraft render needs a source .figcraft")
        if not output:
            raise ValueError("figcraft render needs output=<path>")
        doc = DesignDocument.from_bytes(Path(sources[0]).read_bytes())
        png, info = render_frame(doc, node)
        out_path = Path(output).expanduser()
        out_path.write_bytes(png)
        return {"ok": True, "output": str(out_path),
                "width": info["width"], "height": info["height"],
                "unrendered": info["unrendered"],
                "reply": f"rendered frame {node} to {out_path} "
                         f"({info['width']}x{info['height']})."}
    if not sources:
        raise ValueError(f"figcraft {action} needs a source .figcraft")
    # Resolve/flows are reads inside write families: no output.
    read_only_kind = (action == "component"
                      and (kind or "").lower() == "resolve") or \
        (action == "prototype"
         and (kind or "").lower() == "flows")
    if not output and not read_only_kind:
        raise ValueError(f"figcraft {action} needs output=<path>")
    original = Path(sources[0]).read_bytes()
    doc = DesignDocument.from_bytes(original)
    editor = DesignEditor(doc)
    if action == "add":
        kind = (kind or "rect").lower()
        if kind == "rect":
            nid = editor.add_rect(parent, name or "Rectangle", x, y,
                                  width, height, fill or "#4472c4")
        elif kind == "text":
            nid = editor.add_text(parent, name or "Text", text, x, y,
                                  width or 200.0)
        elif kind == "frame":
            nid = editor.add_frame(parent, name or "Frame", x, y,
                                   width, height,
                                   fill or None)
        else:
            raise ValueError(
                f"figcraft add kind {kind!r}; use rect, text or frame")
        detail = f"added {kind} {nid} to parent {parent}"
    elif action in ("set", "text"):
        if text:
            editor.set_text(node, text)
            detail = f"set text of node {node} to {text!r}"
        elif fill:
            editor.set_fill(node, fill)
            detail = f"set fill of node {node} to {fill}"
        else:
            raise ValueError(
                "figcraft set needs text=<t> or fill=<#hex>")
    elif action == "style":
        kwargs: dict[str, Any] = {}
        if fill:
            kwargs["fill"] = fill
        if opacity >= 0.0:
            kwargs["opacity"] = opacity
        if name:
            kwargs["name"] = name
        if corner_radius >= 0.0:
            kwargs["corner_radius"] = corner_radius
        if not kwargs:
            raise ValueError(
                "figcraft style needs fill, opacity, name or "
                "corner_radius")
        editor.restyle(node, **kwargs)
        detail = f"restyled node {node}"
    elif action == "component":
        kind = (kind or "component").lower()
        if kind == "component":
            nid = editor.add_component(parent, name or "Component",
                                       width, height)
            detail = f"added component {nid} to parent {parent}"
        elif kind == "instance":
            nid = editor.add_instance(parent, source)
            detail = f"added instance {nid} of component {source}"
        elif kind == "resolve":
            resolved = resolve_instance(doc, node)
            tree = resolved["tree"] or []
            root = tree[0].get("name") if tree else None
            return {"ok": True, "exact": resolved["exact"],
                    "component": resolved["component"],
                    "props": resolved.get("props") or {},
                    "root": root, "tree_nodes": len(tree),
                    "reply": f"instance {node} resolves to "
                             f"{root!r} "
                             f"(exact={resolved['exact']})."}
        else:
            raise ValueError(
                f"figcraft component kind {kind!r}; use component, "
                f"instance or resolve")
    elif action == "instance":
        nid = editor.add_instance(parent, source)
        detail = f"added instance {nid} of component {source}"
    elif action == "prototype":
        kind = (kind or "interaction").lower()
        if kind == "interaction":
            entry = add_interaction(doc, node, trigger, interaction,
                                    destination or None)
            detail = (f"wired {trigger} on node {node} to "
                      f"{interaction} -> {destination}")
            _ = entry
        elif kind == "flows":
            result = flows(doc, page)
            return {"ok": True, "flows": result,
                    "reply": f"page {page} has flows from {result}."}
        else:
            raise ValueError(
                f"figcraft prototype kind {kind!r}; use interaction "
                f"or flows")
    else:  # pragma: no cover - guarded by _ACTIONS above
        raise ValueError(f"unknown figcraft action {action!r}")
    saved = editor.to_bytes()
    out_path = Path(output).expanduser()
    out_path.write_bytes(saved)
    report = editor.fidelity_report(original)
    return {"ok": True, "output": str(out_path),
            "node": locals().get("nid"),
            "nodes": len(doc.nodes),
            "size_before": len(original), "size_after": len(saved),
            "changed": report["changed_ids"],
            "added": report["added"],
            "untouched_changed": report["untouched_changed"],
            "reply": f"{detail}; saved to {out_path}."}


# ── Wave 170: composed parity query ───────────────────────────────
# One query surface over the same design organ the brain tool
# routes to (shared _figcraft_run for organ actions, direct organ
# reads for pages/nodes/flows) — no second store/codec. Reads page
# rows; writes/render/collab delegate exactly, save to named
# output. With home, paths confine to <home>/workspace.

FIGCRAFT_QUERY_ACTIONS = (
    "status", "home", "actions", "inspect", "pages", "nodes",
    "flows", "create", "add", "set", "style", "text",
    "component", "instance", "prototype", "render", "collab",
    "parity", "attribution",
)
_FQ_READS = ("status", "home", "actions", "inspect", "pages",
             "nodes", "flows", "parity", "attribution")
_FQ_WRITES = ("create", "add", "set", "style", "text",
              "component", "instance", "prototype", "render",
              "collab")
_FQ_PROVENANCE = ("local interface-design organ "
                  "(nomorals.media.design, .figcraft package + "
                  "document model + auto-layout + components + "
                  "prototype flows + collab core + frame "
                  "renderer, offline, stdlib + PIL); untouched "
                  "nodes preserved byte-for-byte")
_FQ_HEX = re.compile(r"^#?[0-9A-Fa-f]{6}$")
_FQ_KINDS = {"add": ("rect", "text", "frame"),
             "component": ("component", "instance", "resolve"),
             "prototype": ("interaction", "flows")}
_FQ_TRIGGERS = ("on-click", "on-drag", "on-hover", "on-press",
                "on-key", "after-delay", "mouse-enter",
                "mouse-leave", "on-tap")
_FQ_INTERACTIONS = ("navigate", "back", "close", "overlay",
                    "swap", "scroll-to", "open-url",
                    "set-variable")
_FQ_NEEDS_DEST = ("navigate", "overlay", "swap", "scroll-to")


def _fq_err(message, *, kind="bad_input", action=""):
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "provenance": _FQ_PROVENANCE}


def _fq_page(rows, limit, offset):
    page = rows[offset:offset + limit]
    return {"count": len(page), "total": len(rows),
            "has_more": offset + len(page) < len(rows),
            "limit": limit, "offset": offset}


def _fq_catalogue():
    detail = {
        "status": "organ + actions named, no file touched",
        "home": "same as status, plain-words entry",
        "actions": "paged action catalogue",
        "inspect": "design inventory: pages/nodes/kinds/styles",
        "pages": "paged pages with child/flow counts",
        "nodes": "paged nodes (kind=<type> filter optional)",
        "flows": "paged screens reachable from node/page",
        "create": "blank design at output (.figcraft)",
        "add": "add rect/text/frame node, saved to output",
        "set": "set a node's text or fill, saved to output",
        "style": "restyle fill/opacity/name/corner radius",
        "text": "set a text node's characters, saved to output",
        "component": "add component/instance or resolve instance",
        "instance": "add an instance of a component",
        "prototype": "wire an interaction or list page flows",
        "render": "render a frame node to PNG at output",
        "collab": "live two-editor merge simulation",
        "parity": "machine-checked parity cases, paged",
        "attribution": "SHA-256 attribution entries, paged",
    }
    return [{"name": n, "detail": detail[n],
             "write": n in _FQ_WRITES}
            for n in FIGCRAFT_QUERY_ACTIONS]


def _fq_resolve(raw, home, *, field, action):
    path = Path(raw).expanduser()
    if home:
        workspace = (Path(home).expanduser()
                     / "workspace").resolve()
        if not path.is_absolute():
            path = workspace / path
        path = path.resolve()
        if workspace not in path.parents and path != workspace:
            return None, _fq_err(
                f"{field} escapes the workspace: {raw!r}",
                action=action)
    return path, None


def _fq_organ_err(exc, action):
    """Map an organ refusal honestly; never fake a result."""
    if isinstance(exc, DesignError):
        kind = {"not_found": "not_found"}.get(
            exc.kind,
            "bad_input" if exc.kind in (
                "invalid_argument", "bad_file", "bad_format",
                "unsupported", "cycle") else "upstream")
        return _fq_err(str(exc), kind=kind, action=action)
    if isinstance(exc, FileNotFoundError):
        return _fq_err(str(exc), kind="not_found", action=action)
    if isinstance(exc, ValueError):
        return _fq_err(str(exc), action=action)
    return _fq_err(f"{action} failed: {exc}", kind="upstream",
                   action=action)


def _fq_node_row(nid, node):
    transform = node.get("transform") or []
    row = {"id": int(nid), "name": node.get("name"),
           "type": node.get("type"),
           "parent": node.get("parent"),
           "x": transform[4] if len(transform) > 4 else None,
           "y": transform[5] if len(transform) > 5 else None,
           "width": node.get("width"),
           "height": node.get("height"),
           "children": len(node.get("children") or []),
           "interactions": len(node.get("interactions") or [])}
    if node.get("characters") is not None:
        row["characters"] = node["characters"]
    if node.get("component") is not None:
        row["component"] = node["component"]
    if node.get("source") is not None:
        row["source"] = node["source"]
    return row


def figcraft_query(action="status", *, home="", source="",
                   output="", node=0, parent=0, source_id=0,
                   page=0, destination=0, kind="", name="",
                   text="", fill="", title="",
                   trigger="on-click", interaction="navigate",
                   x=0.0, y=0.0, width=0.0, height=0.0,
                   opacity=None, corner_radius=None,
                   limit=20, offset=0):
    """Composed figcraft surface; validation before file touch."""
    if not isinstance(action, str):
        return _fq_err("action must be a string")
    action = (action or "status").strip().lower()
    if action not in FIGCRAFT_QUERY_ACTIONS:
        return _fq_err(
            f"unknown figcraft action {action!r} — one of "
            f"{', '.join(FIGCRAFT_QUERY_ACTIONS)}", action=action)
    for nm, val in (("limit", limit), ("offset", offset),
                    ("node", node), ("parent", parent),
                    ("source_id", source_id), ("page", page),
                    ("destination", destination)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _fq_err(f"{nm} must be an integer",
                           action=action)
        if val < 0:
            return _fq_err(f"{nm} must be >= 0", action=action)
    if limit < 1:
        return _fq_err("limit must be >= 1", action=action)
    for nm, val in (("x", x), ("y", y), ("width", width),
                    ("height", height), ("opacity", opacity),
                    ("corner_radius", corner_radius)):
        if val is None and nm in ("opacity", "corner_radius"):
            continue
        if isinstance(val, bool) \
                or not isinstance(val, (int, float)) \
                or not math.isfinite(val):
            return _fq_err(f"{nm} must be a finite number",
                           action=action)
    if width < 0 or height < 0:
        return _fq_err("width and height must be >= 0",
                       action=action)
    if opacity is not None and not 0.0 <= opacity <= 1.0:
        return _fq_err("opacity must be between 0 and 1",
                       action=action)
    if corner_radius is not None and corner_radius < 0:
        return _fq_err("corner_radius must be >= 0",
                       action=action)
    for nm, val in (("home", home), ("source", source),
                    ("output", output), ("kind", kind),
                    ("name", name), ("text", text),
                    ("fill", fill), ("title", title),
                    ("trigger", trigger),
                    ("interaction", interaction)):
        if val is not None and not isinstance(val, str):
            return _fq_err(f"{nm} must be a string", action=action)
    home = (home or "").strip(); source = (source or "").strip()
    output = (output or "").strip(); kind = (kind or "").strip()
    name = (name or "").strip(); text = text or ""
    fill = (fill or "").strip(); title = title or ""
    trigger = (trigger or "on-click").strip().lower() \
        .replace("_", "-")
    interaction = (interaction or "navigate").strip().lower() \
        .replace("_", "-")
    if fill and not _FQ_HEX.match(fill):
        return _fq_err("fill must be a hex colour like #4472c4",
                       action=action)
    needs_source = action not in (
        "status", "home", "actions", "create", "parity",
        "attribution")
    if needs_source and not source:
        return _fq_err(f"{action} needs source=<.figcraft path>",
                       action=action)
    if source and not source.lower().endswith(".figcraft"):
        return _fq_err("source must end in .figcraft",
                       action=action)
    kind = kind.lower()
    if action in _FQ_KINDS:
        kind = kind or _FQ_KINDS[action][0] \
            if action != "add" else kind or "rect"
        if kind not in _FQ_KINDS[action]:
            return _fq_err(
                f"unknown {action} kind {kind!r} — one of "
                f"{', '.join(_FQ_KINDS[action])}", action=action)
    no_output = action in _FQ_READS or action == "collab" \
        or (action == "component" and kind == "resolve") \
        or (action == "prototype" and kind == "flows")
    if not no_output and not output:
        return _fq_err(f"{action} needs output=<path>",
                       action=action)
    if output:
        want = ".png" if action == "render" else ".figcraft"
        if not output.lower().endswith(want):
            return _fq_err(f"output must end in {want}",
                           action=action)
    if action in ("set", "style", "text", "render") and not node:
        return _fq_err(f"{action} needs node=<id>", action=action)
    if action == "component" and kind == "resolve" and not node:
        return _fq_err("component resolve needs node=<id>",
                       action=action)
    if action in ("add", "instance") and not parent:
        return _fq_err(f"{action} needs parent=<id>",
                       action=action)
    if action == "component" and kind in ("component",
                                          "instance") \
            and not parent:
        return _fq_err(f"component {kind} needs parent=<id>",
                       action=action)
    if (action == "instance"
            or (action == "component" and kind == "instance")) \
            and not source_id:
        return _fq_err(f"{action} needs source_id=<component id>",
                       action=action)
    if action in ("set", "text") and not text and not fill:
        return _fq_err(f"{action} needs text=<t> or fill=<#hex>",
                       action=action)
    if action == "style" and not fill and opacity is None \
            and not name and corner_radius is None:
        return _fq_err(
            "style needs fill, opacity, name or corner_radius",
            action=action)
    if action == "prototype" and kind == "interaction":
        if not node:
            return _fq_err("prototype needs node=<id>",
                           action=action)
        if trigger not in _FQ_TRIGGERS:
            return _fq_err(
                f"unknown trigger {trigger!r} — one of "
                f"{', '.join(_FQ_TRIGGERS)}", action=action)
        if interaction not in _FQ_INTERACTIONS:
            return _fq_err(
                f"unknown interaction {interaction!r} — one of "
                f"{', '.join(_FQ_INTERACTIONS)}", action=action)
        if interaction in _FQ_NEEDS_DEST and not destination:
            return _fq_err(
                f"interaction {interaction!r} needs "
                f"destination=<id>", action=action)
    if action == "flows" and not node and not page:
        return _fq_err("flows needs node=<id> or page=<id>",
                       action=action)

    base = {"ok": True, "action": action,
            "actions": list(FIGCRAFT_QUERY_ACTIONS),
            "post_only": list(_FQ_WRITES),
            "provenance": _FQ_PROVENANCE}
    if action in ("status", "home"):
        return {**base, "note": (
            "give a workspace .figcraft: inspect/pages/nodes/"
            "flows read it paged; create/add/set/style/text/"
            "component/instance/prototype write named output; "
            "render writes a PNG; collab runs two editors")}
    if action == "actions":
        cat = _fq_catalogue()
        return {**base, "catalogue": cat[offset:offset + limit],
                **_fq_page(cat, limit, offset)}
    if action == "parity":
        try:
            result = run_parity()
        except Exception as exc:  # noqa: BLE001 - named, not faked
            return _fq_err(f"parity failed: {exc}",
                           kind="upstream", action=action)
        rows = ([{"id": cid, "status": "passed"}
                 for cid in result.get("passed_ids") or []]
                + [{"id": f.get("id"), "status": "failed",
                    "reason": f.get("reason")}
                   for f in result.get("failures") or []])
        return {**base, "passed": result.get("passed"),
                "failed": list(result.get("failed") or []),
                "cases": rows[offset:offset + limit],
                **_fq_page(rows, limit, offset)}
    if action == "attribution":
        try:
            result = verify_attribution()
        except Exception as exc:  # noqa: BLE001
            return _fq_err(f"attribution failed: {exc}",
                           kind="upstream", action=action)
        rows = ([{**f, "status": "failed"}
                 for f in result.get("failed") or []]
                + [{**s, "status": "skipped"}
                   for s in result.get("skipped") or []])
        checked = (result.get("verified") or 0) + len(rows)
        return {**base, "verified": result.get("verified"),
                "checked": checked,
                "failed": list(result.get("failed") or []),
                "skipped": list(result.get("skipped") or []),
                "entries": rows[offset:offset + limit],
                **_fq_page(rows, limit, offset)}

    src_path = out_path = None
    if source:
        src_path, err = _fq_resolve(source, home, field="source",
                                    action=action)
        if err:
            return err
    if output:
        out_path, err = _fq_resolve(output, home, field="output",
                                    action=action)
        if err:
            return err
    if needs_source and not src_path.is_file():
        return _fq_err(f"no such design: {source!r}",
                       kind="not_found", action=action)

    if action in ("inspect", "pages", "nodes", "flows"):
        try:
            original = src_path.read_bytes()
            doc = DesignDocument.from_bytes(original)
            if action == "inspect":
                kinds: dict[str, int] = {}
                for n in doc.nodes.values():
                    kinds[str(n.get("type"))] = \
                        kinds.get(str(n.get("type")), 0) + 1
                return {**base, "source": str(src_path),
                        "name": doc.name, "format": doc.format,
                        "version": doc.version,
                        "current_page": doc.current_page,
                        "pages": list(doc.pages),
                        "nodes": len(doc.nodes), "kinds": kinds,
                        "images": len(doc.images),
                        "styles": len(doc.styles),
                        "comments": len(doc.comments),
                        "size": len(original)}
            if action == "pages":
                rows = []
                for pid in doc.pages:
                    n = doc.node(pid)
                    rows.append({
                        "id": int(pid), "name": n.get("name"),
                        "type": n.get("type"),
                        "children": len(n.get("children") or []),
                        "flows": n.get("flows") or [],
                        "current": pid == doc.current_page})
                return {**base,
                        "pages": rows[offset:offset + limit],
                        **_fq_page(rows, limit, offset)}
            if action == "nodes":
                rows = [_fq_node_row(nid, n)
                        for nid, n in sorted(doc.nodes.items())
                        if not kind or str(n.get("type")).lower() == kind]
                return {**base,
                        "nodes": rows[offset:offset + limit],
                        **_fq_page(rows, limit, offset)}
            start = node or page
            ids = flows(doc, start)
            rows = [_fq_node_row(i, doc.node(i)) for i in ids]
            return {**base, "start": start,
                    "flow_ids": ids,
                    "flows": rows[offset:offset + limit],
                    **_fq_page(rows, limit, offset)}
        except Exception as exc:  # noqa: BLE001 - named honestly
            return _fq_organ_err(exc, action)

    # Organ actions: delegate to the shared brain-tool runner
    # exactly, with workspace-resolved paths.
    if out_path is not None:
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return _fq_err(f"cannot write output: {exc}",
                           kind="upstream", action=action)
    try:
        result = _figcraft_run(
            action=action,
            sources=[str(src_path)] if src_path else [],
            output=str(out_path) if out_path else "",
            text=text, node=node, parent=parent,
            source=source_id, page=page, kind=kind, name=name,
            x=float(x), y=float(y), width=float(width),
            height=float(height), fill=fill, title=title,
            trigger=trigger, interaction=interaction,
            destination=destination,
            opacity=-1.0 if opacity is None else float(opacity),
            corner_radius=-1.0 if corner_radius is None
            else float(corner_radius))
    except Exception as exc:  # noqa: BLE001 - organ refusal named
        return _fq_organ_err(exc, action)
    return {**base, **result}


def format_figcraft_query(out):
    """Plain-words rendering for TG/WA parity."""
    if not isinstance(out, dict):
        return "Figcraft: no result."
    if not out.get("ok"):
        return f"Figcraft: {out.get('error') or 'failed'}"
    action = out.get("action") or "status"
    if action in ("status", "home"):
        return ("Figcraft design organ — inspect/pages/nodes/"
                "flows read a .figcraft paged; add/set/style/"
                "text/component/instance/prototype write a named "
                "output; render makes a PNG; collab merges two "
                "editors live.")
    if action == "inspect":
        return (f"Design {out.get('name')!r}: "
                f"{out.get('nodes')} node(s), "
                f"{len(out.get('pages') or [])} page(s), "
                f"{out.get('images')} image(s), "
                f"{out.get('styles')} style(s).")
    if action == "pages":
        rows = out.get("pages") or []
        return "\n".join(
            f"Page {r['id']} {r['name']!r}: "
            f"{r['children']} child(ren)"
            for r in rows) or "No pages."
    if action == "nodes":
        rows = out.get("nodes") or []
        lines = [f"Node {r['id']} {r['name']!r} ({r['type']})"
                 + (f" {r['characters']!r}"
                    if r.get("characters") else "")
                 for r in rows]
        return (f"nodes: {out.get('count')} of "
                f"{out.get('total')}\n" + "\n".join(lines))
    if action == "flows":
        return (f"Flows from {out.get('start')}: "
                f"{out.get('flow_ids')} "
                f"({out.get('count')} of {out.get('total')} "
                f"shown).")
    if action == "render":
        return (f"Rendered frame to {out.get('output')} "
                f"({out.get('width')}x{out.get('height')}).")
    if action == "collab":
        return ("Two-editor simulation: "
                + ("both editors converged."
                   if out.get("converged")
                   else "editors DIVERGED — merge is broken."))
    if action in _FQ_WRITES:
        return out.get("reply") or f"{action} done."
    if action == "parity":
        return (f"Figcraft parity: {out.get('passed')} passed, "
                f"{len(out.get('failed') or [])} failed.")
    if action == "attribution":
        return (f"Figcraft attribution: {out.get('verified')} "
                f"verified, {len(out.get('failed') or [])} "
                f"failed, {len(out.get('skipped') or [])} "
                f"skipped.")
    total = out.get("total")
    if total is not None:
        return (f"Figcraft {action}: {out.get('count')} of "
                f"{total} shown.")
    return f"Figcraft {action}: done."
