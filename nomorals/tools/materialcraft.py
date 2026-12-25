"""MaterialCraft: design, cook, preview and export node-based PBR
materials (MaterialCraft port of storytold/materialcraft — an
open-source clean-room node-based material designer in Rust).

A thin surface over :mod:`nomorals.media.material` — the organ owns
the ``.mcraft`` codec, the document model, the node library, the
topological cook + content-addressed cache, the PBR preview
renderer and the preset library; the tool only routes arguments
and shapes the reply. Pure local work, stdlib + numpy + PIL, no
upload, no retention. Writes output files, so FS_WRITE.
"""

from __future__ import annotations

import io
import math
from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..media.material import (
    MaterialDocument,
    by_id,
    catalog,
    MaterialEditor,
    MaterialError,
    build_preset,
    list_presets,
    search,
)
from ..media.material import (
    run_parity as run_material_parity,
)
from ..media.material import (
    verify_attribution as verify_material_attribution,
)
from ..media.material.eval import CookCache, cook
from ..media.material.model import CHANNELS
from ..media.material.pbr import render_preview

__all__ = ["register", "materialcraft_query",
           "format_materialcraft_query",
           "MATERIALCRAFT_QUERY_ACTIONS"]

_ACTIONS = ("inspect", "create", "add", "connect", "disconnect",
            "remove", "move", "set", "cook", "render", "library",
            "preset", "export", "import", "parity", "attribution")

_CACHE = CookCache()


def _load(sources: list[str]) -> tuple[MaterialDocument, Path]:
    if not sources:
        raise ValueError("materialcraft needs a source file")
    path = Path(sources[0])
    if not path.is_file():
        raise ValueError(f"materialcraft source not found: {path}")
    try:
        return MaterialDocument.parse(path.read_bytes()), path
    except MaterialError as exc:
        raise ValueError(str(exc)) from exc


def _save(doc: MaterialDocument, sources: list[str],
          output: str) -> Path:
    target = Path(output) if output else Path(sources[0])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(doc.to_bytes())
    return target


def _parse_params(params: dict | None) -> dict:
    if params is None:
        return {}
    if not isinstance(params, dict):
        raise ValueError("materialcraft params must be a dict")
    return dict(params)


def register(registry: Any) -> None:
    """Attach the materialcraft family to a registry."""
    @registry.register(
        "materialcraft",
        description=(
            "Design, cook, preview and export node-based PBR materials, "
            "local and uncapped — inspect materials, node graphs and "
            "channels; add nodes from the 26-node library (Perlin and "
            "cellular noise, Voronoi, bricks, tiles, gradients, blend, "
            "levels, blur, HSL, warp, normal-from-height); wire nodes "
            "into PBR channels (albedo, roughness, metallic, normal, "
            "height, ao, emissive); cook through the content-addressed "
            "cache (unchanged graphs return cached maps, edits re-cook "
            "only downstream); render a GGX material-ball preview; use "
            "the preset library (metal, wood, stone, fabric, glass, "
            "brick); export portable .mcmat materials. MaterialCraft "
            "actions (node-graph material designer + cook cache + PBR "
            "preview): inspect=<read the material inventory, "
            "sources=[path]>; create=<blank material, output=<path>, "
            "title=<t>>; add=<add a node, kind=<def id>, node=<id>, "
            "x=<n>, y=<n>, params=<dict>>; connect=<wire two nodes, disconnect=<unwire, node=<from>, nodes=<to>>; remove=<delete node+wires+outputs, node=<id>>; move=<move node, node=<id>, x=<n>, y=<n>>; "
            "node=<from>, nodes=<to>, value=<from-port>, "
            "command=<to-port>>; set=<set a parameter or output, "
            "node=<id>, kind=<param|output>, value=<v>, "
            "params=<dict>>; cook=<cook the graph, sources=[path], "
            "output=<path.png prefix>>; render=<render the PBR "
            "preview, sources=[path], output=<path.png>>; library=<"
            "list/search presets, value=<query>>; preset=<build a "
            "preset material, value=<id>, output=<path>>; export=<"
            "export a portable .mcmat, sources=[path], "
            "output=<path.mcmat>>; import=<import a .mcmat, "
            "sources=[path.mcmat], output=<path.mcraft>>; parity=<run "
            "the machine-checked parity TOML>; attribution=<verify the "
            "SHA-256 attribution DB>. action=<inspect|create|add|"
            "connect|disconnect|remove|move|set|cook|render|library|preset|export|import|"
            "parity|attribution>; sources=<list of .mcraft paths>; "
            "output=<path to write>."
        ),
        capability=Capability.FS_WRITE,
    )
    def materialcraft_tool(action: str = "inspect",
                           sources: list[str] | None = None,
                           output: str = "", kind: str = "",
                           node: str = "", nodes: str | list[str] | None = None,
                           x: float = 0.0, y: float = 0.0,
                           value: Any = None,
                           command: str = "",
                           params: dict | None = None,
                           title: str = "",
                           ) -> dict[str, Any]:
        return _materialcraft_run(
            action, sources, output, kind, node, nodes, x, y,
            value, command, params, title)


def _materialcraft_run(action="inspect", sources=None, output="",
                       kind="", node="", nodes=None, x=0.0, y=0.0,
                       value=None, command="", params=None,
                       title=""):
    """Shared organ runner: brain tool + composed query, exactly."""
    action = (action or "inspect").lower()
    if action not in _ACTIONS:
        raise ValueError(f"unknown materialcraft action {action!r}; "
                         f"use one of {', '.join(_ACTIONS)}")
    sources = list(sources or [])
    if action == "parity":
        result = run_material_parity()
        result.setdefault("ok", not result.get("failed"))
        result["reply"] = (
            f"materialcraft parity: {result['passed']} passed, "
            f"{result['failed']} failed.")
        return result
    if action == "attribution":
        result = verify_material_attribution()
        result.setdefault("ok", not result.get("failed"))
        result["reply"] = (
            f"materialcraft attribution: {result['verified']} verified, "
            f"{result['failed']} failed, {result['skipped']} skipped, "
            f"{result['noted']} noted.")
        return result
    if action == "library":
        query = str(value or "")
        presets = search(query) if query else list_presets()
        return {"presets": presets,
                "reply": f"{len(presets)} presets"
                         + (f" matching {query!r}." if query else ".")}
    if action == "preset":
        preset_id = str(value or "")
        if not preset_id:
            raise ValueError("materialcraft preset needs value=<id>")
        if not output:
            raise ValueError("materialcraft preset needs output=<path>")
        try:
            graph = build_preset(preset_id)
        except MaterialError as exc:
            raise ValueError(str(exc)) from exc
        doc = MaterialDocument(name=graph.name, graphs=[graph])
        doc.mark_dirty()
        target = _save(doc, sources, output)
        return {"preset": preset_id, "nodes": len(graph.nodes),
                "channels": sorted(graph.outputs.keys()),
                "output": str(target),
                "reply": (f"built preset {preset_id} "
                          f"({len(graph.nodes)} nodes) at {target}.")}
    if action == "create":
        if not output:
            raise ValueError("materialcraft create needs output=<path>")
        doc = MaterialDocument.blank(title or "Untitled")
        target = _save(doc, sources, output)
        return {"output": str(target), "nodes": 0,
                "reply": f"created blank material at {target}."}
    if action == "import":
        if not sources:
            raise ValueError("materialcraft import needs sources=[path.mcmat]")
        if not output:
            raise ValueError("materialcraft import needs output=<path>")
        path = Path(sources[0])
        if not path.is_file():
            raise ValueError(f"materialcraft source not found: {path}")
        try:
            doc, manifest = MaterialDocument.import_mcmat(path.read_bytes())
        except MaterialError as exc:
            raise ValueError(str(exc)) from exc
        target = _save(doc, sources, output)
        return {"output": str(target), "channels": manifest.get("channels", []),
                "reply": (f"imported {path} as {target} "
                          f"(channels: {', '.join(manifest.get('channels', []))}).")}
    doc, path = _load(sources)
    editor = MaterialEditor(doc)
    if action == "inspect":
        graph = doc.graph
        return {"title": doc.name, "nodes": len(graph.nodes),
                "connections": len(graph.connections),
                "outputs": sorted(graph.outputs.keys()),
                "size": graph.size,
                "fidelity": doc.fidelity_report(),
                "reply": (f"{path}: material {doc.name!r}, "
                          f"{len(graph.nodes)} nodes, "
                          f"{len(graph.connections)} wires, "
                          f"channels: {', '.join(sorted(graph.outputs.keys())) or 'none'}.")}
    if action == "add":
        for nm, val in (("x", x), ("y", y)):
            if isinstance(val, bool) or not isinstance(
                    val, (int, float)) or not math.isfinite(val):
                raise ValueError(
                    f"materialcraft add {nm} must be finite")
        if not kind:
            raise ValueError("materialcraft add needs kind=<node def id>")
        try:
            with editor.edit():
                item = editor.add_node(kind, node or None, x, y,
                                       _parse_params(params))
        except MaterialError as exc:
            raise ValueError(str(exc)) from exc
        target = _save(doc, sources, output)
        return {"node": item.id, "def": kind, "output": str(target),
                "reply": f"added {kind} node {item.id} to {target}."}
    if action == "connect":
        if not node or not nodes:
            raise ValueError("materialcraft connect needs node=<from> "
                             "and nodes=<to>")
        dst = nodes[0] if isinstance(nodes, list) else nodes
        if not isinstance(dst, str) or not dst:
            raise ValueError("materialcraft connect needs nodes=<to id>")
        try:
            with editor.edit():
                editor.connect(node, dst,
                               str(value or "output"),
                               command or "input")
        except MaterialError as exc:
            raise ValueError(str(exc)) from exc
        target = _save(doc, sources, output)
        return {"from": node, "to": dst, "output": str(target),
                "reply": f"wired {node} -> {dst} in {target}."}
    if action in ("disconnect", "remove", "move"):
        if not node:
            raise ValueError(f"materialcraft {action} needs node=<id>")
        try:
            with editor.edit():
                if action == "remove":
                    editor.remove_node(node)
                elif action == "move":
                    for nm, val in (("x", x), ("y", y)):
                        if isinstance(val, bool) or not isinstance(
                                val, (int, float)) or not math.isfinite(val):
                            raise ValueError(
                                f"materialcraft move {nm} must be finite")
                    editor.move_node(node, float(x), float(y))
                else:
                    if not nodes:
                        raise ValueError(
                            "materialcraft disconnect needs nodes=<to>")
                    dst = nodes[0] if isinstance(nodes, list) else nodes
                    if not isinstance(dst, str) or not dst:
                        raise ValueError(
                            "materialcraft disconnect needs nodes=<to id>")
                    editor.disconnect(node, dst,
                                      str(value or "output"),
                                      command or "input")
        except MaterialError as exc:
            raise ValueError(str(exc)) from exc
        target = _save(doc, sources, output)
        return {"node": node, "output": str(target),
                "nodes": len(doc.graph.nodes),
                "connections": len(doc.graph.connections),
                "reply": f"{action} {node} in {target}."}
    if action == "set":
        if not node:
            raise ValueError("materialcraft set needs node=<id>")
        try:
            with editor.edit():
                if kind == "output":
                    editor.set_output(str(value or ""), node)
                elif kind == "label":
                    editor.set_label(node, str(value or ""))
                elif kind in ("size", "seed"):
                    if isinstance(value, bool) or not isinstance(
                            value, int):
                        raise ValueError(
                            f"materialcraft set {kind} needs an integer")
                    if kind == "size":
                        editor.set_size(value)
                    else:
                        editor.set_seed(value)
                elif params:
                    for key, val in _parse_params(params).items():
                        editor.set_param(node, key, val)
                elif kind:
                    editor.set_param(node, kind, value)
                else:
                    raise ValueError("materialcraft set needs kind=<param> "
                                     "or params=<dict>")
        except MaterialError as exc:
            raise ValueError(str(exc)) from exc
        target = _save(doc, sources, output)
        return {"node": node, "output": str(target),
                "reply": f"set {node} in {target}."}
    if action == "cook":
        try:
            cooked = cook(doc.graph, _CACHE)
        except MaterialError as exc:
            raise ValueError(str(exc)) from exc
        result: dict[str, Any] = {
            "channels": sorted(cooked.outputs.keys()),
            "nodes_cooked": cooked.nodes_cooked,
            "cache_hits": cooked.cache_hits,
            "errors": cooked.errors,
            "size": list(cooked.size),
            "reply": (f"cooked {path}: channels "
                      f"{', '.join(sorted(cooked.outputs.keys())) or 'none'}, "
                      f"{cooked.nodes_cooked} nodes cooked, "
                      f"{cooked.cache_hits} cache hits."),
        }
        if output:
            written = []
            for channel, image in cooked.outputs.items():
                target = Path(f"{output}.{channel}.png")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(_png_bytes(image))
                written.append(str(target))
            result["maps"] = written
        return result
    if action == "render":
        if not output:
            raise ValueError("materialcraft render needs output=<path>")
        try:
            cooked = cook(doc.graph, _CACHE)
        except MaterialError as exc:
            raise ValueError(str(exc)) from exc
        image, report = render_preview(cooked.outputs)
        target = Path(output)
        target.parent.mkdir(parents=True, exist_ok=True)
        image.save(target)
        return {"output": str(target), "channels": report["channels_used"],
                "not_rendered": report["not_rendered"],
                "reply": (f"rendered preview of {path} to {target} "
                          f"(channels: {', '.join(report['channels_used'])}; "
                          f"not rendered: {', '.join(report['not_rendered'])}).")}
    if action == "export":
        if not output:
            raise ValueError("materialcraft export needs output=<path>")
        try:
            cooked = cook(doc.graph, _CACHE)
        except MaterialError as exc:
            raise ValueError(str(exc)) from exc
        maps = {channel: _png_bytes(image)
                for channel, image in cooked.outputs.items()}
        target = Path(output)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(doc.export_mcmat(maps))
        return {"output": str(target), "channels": sorted(maps.keys()),
                "reply": (f"exported {path} to portable material "
                          f"{target} ({', '.join(sorted(maps.keys()))}).")}
    raise ValueError(f"unknown materialcraft action {action!r}")


def _png_bytes(image) -> bytes:
    buf = io.BytesIO()
    image.to_8bit().save(buf, format="PNG")
    return buf.getvalue()


# ── Wave 171: composed parity query ───────────────────────────────
# One query surface over the same PBR material organ the brain
# tool routes to (shared _materialcraft_run for organ actions,
# direct organ reads for catalog/channels/nodes/connections/
# outputs) — no second store/codec/cache. Reads page rows;
# writes/cook/render delegate exactly, save to named output.
# With home, paths confine to <home>/workspace.

MATERIALCRAFT_QUERY_ACTIONS = (
    "status", "home", "actions", "catalog", "channels",
    "library", "inspect", "nodes", "connections", "outputs",
    "create", "preset", "add", "connect", "disconnect",
    "remove", "move", "set", "cook", "render", "export",
    "import", "parity", "attribution",
)
_MQ_READS = ("status", "home", "actions", "catalog", "channels",
             "library", "inspect", "nodes", "connections",
             "outputs", "parity", "attribution")
_MQ_WRITES = ("create", "preset", "add", "connect", "disconnect",
              "remove", "move", "set", "cook", "render",
              "export", "import")
_MQ_PROVENANCE = ("local PBR material organ "
                  "(nomorals.media.material, .mcraft package + "
                  "26-node graph + topological cook/cache + GGX "
                  "preview + preset library, offline, stdlib + "
                  "numpy + PIL); unedited packages round-trip "
                  "byte-for-byte")


def _mq_err(message, *, kind="bad_input", action=""):
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "provenance": _MQ_PROVENANCE}


def _mq_page(rows, limit, offset):
    page = rows[offset:offset + limit]
    return {"count": len(page), "total": len(rows),
            "has_more": offset + len(page) < len(rows),
            "limit": limit, "offset": offset}


def _mq_catalogue():
    detail = {
        "status": "organ + actions named, no file touched",
        "home": "same as status, plain-words entry",
        "actions": "paged action catalogue",
        "catalog": "paged 26-node library (kind=<category>)",
        "channels": "paged PBR channel catalogue",
        "library": "paged preset library (query=<search>)",
        "inspect": "material inventory: nodes/wires/channels",
        "nodes": "paged graph nodes (kind=<def id> filter)",
        "connections": "paged wires between ports",
        "outputs": "paged channel outputs + missing channels",
        "create": "blank material at output (.mcraft)",
        "preset": "build a preset (value=<id>) at output",
        "add": "add a catalog node, saved to output",
        "connect": "wire node -> nodes ports, saved to output",
        "disconnect": "unwire node -> nodes, saved to output",
        "remove": "delete node + its wires/outputs",
        "move": "move a node to x,y, saved to output",
        "set": "set param/output/label/size/seed, saved",
        "cook": "cook graph; maps to output.<channel>.png",
        "render": "GGX material-ball preview PNG at output",
        "export": "portable .mcmat at output",
        "import": "import .mcmat source to .mcraft output",
        "parity": "machine-checked parity cases, paged",
        "attribution": "SHA-256 attribution entries, paged",
    }
    return [{"name": n, "detail": detail[n],
             "write": n in _MQ_WRITES}
            for n in MATERIALCRAFT_QUERY_ACTIONS]


def _mq_resolve(raw, home, *, field, action):
    path = Path(raw).expanduser()
    if home:
        workspace = (Path(home).expanduser()
                     / "workspace").resolve()
        if not path.is_absolute():
            path = workspace / path
        path = path.resolve()
        if workspace not in path.parents and path != workspace:
            return None, _mq_err(
                f"{field} escapes the workspace: {raw!r}",
                action=action)
    return path, None


def _mq_organ_err(exc, action):
    """Map an organ refusal honestly; never fake a result."""
    if isinstance(exc, MaterialError):
        kind = {"not_found": "not_found"}.get(
            exc.kind.value,
            "bad_input" if exc.kind.value in (
                "invalid_argument", "bad_file", "bad_format",
                "unsupported", "cycle", "too_large")
            else "upstream")
        return _mq_err(str(exc), kind=kind, action=action)
    if isinstance(exc, FileNotFoundError):
        return _mq_err(str(exc), kind="not_found", action=action)
    if isinstance(exc, ValueError):
        text = str(exc)
        for prefix, kind in (("not_found:", "not_found"),
                             ("invalid_argument:", "bad_input"),
                             ("bad_format:", "bad_input"),
                             ("bad_file:", "bad_input"),
                             ("cycle:", "bad_input"),
                             ("unsupported:", "bad_input"),
                             ("too_large:", "bad_input")):
            if text.startswith(prefix):
                return _mq_err(text, kind=kind, action=action)
        return _mq_err(text, action=action)
    return _mq_err(f"{action} failed: {exc}", kind="upstream",
                   action=action)


def materialcraft_query(action="status", *, home="", source="",
                        output="", kind="", node="", nodes="",
                        from_port="output", to_port="input",
                        x=0.0, y=0.0, value=None, params=None,
                        title="", query="", limit=20, offset=0):
    """Composed materialcraft surface; validation before touch."""
    if not isinstance(action, str):
        return _mq_err("action must be a string")
    action = (action or "status").strip().lower()
    if action not in MATERIALCRAFT_QUERY_ACTIONS:
        return _mq_err(
            f"unknown materialcraft action {action!r} — one of "
            f"{', '.join(MATERIALCRAFT_QUERY_ACTIONS)}",
            action=action)
    for nm, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _mq_err(f"{nm} must be an integer",
                           action=action)
        if val < 0:
            return _mq_err(f"{nm} must be >= 0", action=action)
    if limit < 1:
        return _mq_err("limit must be >= 1", action=action)
    for nm, val in (("x", x), ("y", y)):
        if isinstance(val, bool) \
                or not isinstance(val, (int, float)) \
                or not math.isfinite(val):
            return _mq_err(f"{nm} must be a finite number",
                           action=action)
    if params is not None and not isinstance(params, dict):
        return _mq_err("params must be a dict", action=action)
    for nm, val in (("home", home), ("source", source),
                    ("output", output), ("kind", kind),
                    ("node", node), ("nodes", nodes),
                    ("from_port", from_port),
                    ("to_port", to_port), ("title", title),
                    ("query", query)):
        if val is not None and not isinstance(val, str):
            return _mq_err(f"{nm} must be a string", action=action)
    home = (home or "").strip(); source = (source or "").strip()
    output = (output or "").strip(); kind = (kind or "").strip()
    node = (node or "").strip(); nodes = (nodes or "").strip()
    from_port = (from_port or "output").strip()
    to_port = (to_port or "input").strip()
    title = title or ""; query = (query or "").strip()

    defs = catalog()
    def_ids = [d.id for d in defs]
    categories = sorted({d.category for d in defs})
    preset_ids = [p["id"] for p in list_presets()]
    if action == "catalog" and kind and kind not in categories:
        return _mq_err(
            f"unknown category {kind!r} — one of "
            f"{', '.join(categories)}", action=action)
    if action == "nodes" and kind and kind not in def_ids:
        return _mq_err(f"unknown node def {kind!r}",
                       action=action)
    needs_source = action in (
        "inspect", "nodes", "connections", "outputs", "add",
        "connect", "disconnect", "remove", "move", "set",
        "cook", "render", "export", "import")
    if needs_source and not source:
        return _mq_err(f"{action} needs source=<path>",
                       action=action)
    if source:
        want_src = ".mcmat" if action == "import" else ".mcraft"
        if not source.lower().endswith(want_src):
            return _mq_err(f"source must end in {want_src}",
                           action=action)
    needs_output = action in (
        "create", "preset", "add", "connect", "disconnect",
        "remove", "move", "set", "render", "export", "import")
    if needs_output and not output:
        return _mq_err(f"{action} needs output=<path>",
                       action=action)
    if output and action != "cook":
        want = {"render": ".png", "export": ".mcmat"}.get(
            action, ".mcraft")
        if not output.lower().endswith(want):
            return _mq_err(f"output must end in {want}",
                           action=action)
    if action == "add" and kind not in def_ids:
        return _mq_err(
            f"add needs kind=<node def> — one of "
            f"{', '.join(def_ids)}", action=action)
    if action == "preset" and value not in preset_ids:
        return _mq_err(
            f"preset needs value=<id> — one of "
            f"{', '.join(preset_ids)}", action=action)
    if action in ("connect", "disconnect") \
            and (not node or not nodes):
        return _mq_err(
            f"{action} needs node=<from> and nodes=<to>",
            action=action)
    if action in ("remove", "move", "set") and not node:
        return _mq_err(f"{action} needs node=<id>", action=action)
    if action == "set":
        if kind == "output" and value not in CHANNELS:
            return _mq_err(
                f"set output needs value=<channel> — one of "
                f"{', '.join(CHANNELS)}", action=action)
        if kind in ("size", "seed") and (
                isinstance(value, bool)
                or not isinstance(value, int)):
            return _mq_err(f"set {kind} needs an integer value",
                           action=action)
        if kind == "size" and not 1 <= value <= 8192:
            return _mq_err("set size must be 1..8192",
                           action=action)
        if not kind and not params:
            return _mq_err(
                "set needs kind=<param|output|label|size|seed> "
                "or params=<dict>", action=action)

    base = {"ok": True, "action": action,
            "actions": list(MATERIALCRAFT_QUERY_ACTIONS),
            "post_only": list(_MQ_WRITES),
            "provenance": _MQ_PROVENANCE}
    if action in ("status", "home"):
        return {**base, "nodes_in_library": len(defs),
                "presets": preset_ids,
                "channels": list(CHANNELS),
                "note": ("give a workspace .mcraft: inspect/"
                         "nodes/connections/outputs read it "
                         "paged; add/connect/set/remove/move "
                         "write named output; cook writes "
                         "channel maps; render makes the PBR "
                         "preview; preset builds metal/wood/"
                         "stone/fabric/glass/brick")}
    if action == "actions":
        cat = _mq_catalogue()
        return {**base, "catalogue": cat[offset:offset + limit],
                **_mq_page(cat, limit, offset)}
    if action == "catalog":
        rows = [{"id": d.id, "label": d.label,
                 "category": d.category,
                 "description": d.description,
                 "inputs": [{"id": p.id, "kind": p.kind}
                            for p in d.inputs],
                 "outputs": [{"id": p.id, "kind": p.kind}
                             for p in d.outputs],
                 "params": [p.id for p in d.params]}
                for d in defs if not kind or d.category == kind]
        return {**base, "catalog": rows[offset:offset + limit],
                **_mq_page(rows, limit, offset)}
    if action == "channels":
        rows = [{"channel": c} for c in CHANNELS]
        return {**base, "channels": rows[offset:offset + limit],
                **_mq_page(rows, limit, offset)}
    if action == "library":
        rows = search(query) if query else list_presets()
        return {**base, "presets": rows[offset:offset + limit],
                **_mq_page(rows, limit, offset)}
    if action == "parity":
        try:
            result = run_material_parity()
        except Exception as exc:  # noqa: BLE001 - named
            return _mq_err(f"parity failed: {exc}",
                           kind="upstream", action=action)
        rows = [{"id": c.get("id"), "ok": c.get("ok")}
                for c in result.get("cases") or []]
        return {**base, "passed": result.get("passed"),
                "failed": result.get("failed"),
                "cases": rows[offset:offset + limit],
                **_mq_page(rows, limit, offset)}
    if action == "attribution":
        try:
            result = verify_material_attribution()
        except Exception as exc:  # noqa: BLE001
            return _mq_err(f"attribution failed: {exc}",
                           kind="upstream", action=action)
        rows = [{"path": f.get("path"),
                 "reason": f.get("reason"), "status": "skipped"}
                for f in result.get("failures") or []]
        return {**base, "verified": result.get("verified"),
                "failed": result.get("failed"),
                "skipped": result.get("skipped"),
                "noted": result.get("noted"),
                "entries": rows[offset:offset + limit],
                **_mq_page(rows, limit, offset)}

    src_path = out_path = None
    if source:
        src_path, err = _mq_resolve(source, home, field="source",
                                    action=action)
        if err:
            return err
    if output:
        out_path, err = _mq_resolve(output, home, field="output",
                                    action=action)
        if err:
            return err
    if needs_source and not src_path.is_file():
        return _mq_err(f"no such material: {source!r}",
                       kind="not_found", action=action)

    if action in ("inspect", "nodes", "connections", "outputs"):
        try:
            original = src_path.read_bytes()
            doc = MaterialDocument.parse(original)
            graph = doc.graph
            if action == "inspect":
                kinds: dict[str, int] = {}
                for n in graph.nodes.values():
                    kinds[n.def_] = kinds.get(n.def_, 0) + 1
                return {**base, "source": str(src_path),
                        "title": doc.name, "graph": graph.id,
                        "graphs": len(doc.graphs),
                        "nodes": len(graph.nodes),
                        "connections": len(graph.connections),
                        "outputs": sorted(graph.outputs),
                        "missing_channels": [
                            c for c in CHANNELS
                            if c not in graph.outputs],
                        "size": graph.size, "seed": graph.seed,
                        "kinds": kinds,
                        "fidelity": doc.fidelity_report(),
                        "bytes": len(original)}
            if action == "nodes":
                rows = [{"id": n.id, "def": n.def_,
                         "label": n.label,
                         "x": n.pos[0], "y": n.pos[1],
                         "params": sorted(n.params),
                         "disabled": n.disabled}
                        for n in graph.nodes.values()
                        if not kind or n.def_ == kind]
                return {**base,
                        "nodes": rows[offset:offset + limit],
                        **_mq_page(rows, limit, offset)}
            if action == "connections":
                rows = [{"from_node": c.from_node,
                         "from_port": c.from_port,
                         "to_node": c.to_node,
                         "to_port": c.to_port}
                        for c in graph.connections]
                return {**base,
                        "connections": rows[offset:offset + limit],
                        **_mq_page(rows, limit, offset)}
            rows = [{"channel": c,
                     "node": graph.outputs[c].get("node"),
                     "port": graph.outputs[c].get("port")}
                    for c in CHANNELS if c in graph.outputs]
            return {**base,
                    "outputs": rows[offset:offset + limit],
                    "missing_channels": [
                        c for c in CHANNELS
                        if c not in graph.outputs],
                    **_mq_page(rows, limit, offset)}
        except Exception as exc:  # noqa: BLE001 - named honestly
            return _mq_organ_err(exc, action)

    if out_path is not None:
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return _mq_err(f"cannot write output: {exc}",
                           kind="upstream", action=action)
    try:
        result = _materialcraft_run(
            action=action,
            sources=[str(src_path)] if src_path else [],
            output=str(out_path) if out_path else "",
            kind=kind, node=node, nodes=nodes,
            x=float(x), y=float(y),
            value=from_port if action in (
                "connect", "disconnect") else value,
            command=to_port, params=params, title=title)
    except Exception as exc:  # noqa: BLE001 - organ refusal named
        return _mq_organ_err(exc, action)
    return {**base, **result, "ok": True}


def format_materialcraft_query(out):
    """Plain-words rendering for TG/WA parity."""
    if not isinstance(out, dict):
        return "Materialcraft: no result."
    if not out.get("ok"):
        return f"Materialcraft: {out.get('error') or 'failed'}"
    action = out.get("action") or "status"
    if action in ("status", "home"):
        return ("Materialcraft PBR organ — inspect/nodes/"
                "connections/outputs read a .mcraft paged; "
                "add/connect/set/remove/move write a named "
                "output; cook makes channel maps; render "
                "makes the material-ball preview; presets: "
                + ", ".join(out.get("presets") or []) + ".")
    if action == "inspect":
        return (f"Material {out.get('title')!r}: "
                f"{out.get('nodes')} node(s), "
                f"{out.get('connections')} wire(s), channels: "
                f"{', '.join(out.get('outputs') or []) or 'none'} "
                "(missing: "
                + ", ".join(out.get('missing_channels') or [])
                + ").")
    if action == "catalog":
        rows = out.get("catalog") or []
        return "\n".join(
            f"{r['id']} ({r['category']}): {r['label']}"
            for r in rows) or "No nodes."
    if action == "library":
        rows = out.get("presets") or []
        return "\n".join(
            f"{r['id']}: {r['name']} "
            f"({', '.join(r['channels'])})"
            for r in rows) or "No presets."
    if action == "nodes":
        rows = out.get("nodes") or []
        return "\n".join(
            f"{r['id']}: {r['def']} at {r['x']},{r['y']}"
            for r in rows) or "No nodes."
    if action == "connections":
        rows = out.get("connections") or []
        return "\n".join(
            f"{r['from_node']}.{r['from_port']} -> "
            f"{r['to_node']}.{r['to_port']}"
            for r in rows) or "No wires."
    if action == "outputs":
        rows = out.get("outputs") or []
        return "\n".join(
            f"{r['channel']}: {r['node']}.{r['port']}"
            for r in rows) or "No channel outputs."
    if out.get("reply"):
        return str(out["reply"])
    return f"Materialcraft {action}: done."
