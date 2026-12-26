"""FaceMocap: ARKit LiveLink CSV facial capture, as face takes
(bevy-facial-mocap pattern port).

A thin surface over :mod:`nomorals.media.facemcap` — the organ
owns the CSV parse, the mapping, the take and the player; the
tool only routes arguments and shapes the reply.

One take is one recording, direct, no hub: a LiveLink CSV
(SMPTE timecode, blendshape count, one float column per ARKit
morph) plus a mapping (morph rename, bone rotations) becomes a
face take — per-frame rig blendshape weights and bone
rotations — drivable through a rig session, attachable to a
show, exportable as a face-take JSON or a driven BVH. Writes
output files, so FS_WRITE.

Wave 213 parity composition: ``facemcap_query`` composes the
same organ exactly — no second registry, parser or player —
behind status/home/actions/takes/take/frames/frame/morphs/
unmapped/latest reads (paged, creating nothing) and load/
drive/export/render/attach/drop (POST-only, so a recording
path, a mapping path and an output path never ride a query
string). The brain tool, ``nm facemcap`` CLI and
``/facemcap`` chat verb delegate to the same query, legacy
shapes kept.
"""

from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..media.facemcap import (
    FaceMocapError,
    drive_take,
    drop_take,
    export_take_json,
    load_take,
    peek_take,
    render_frame,
    takes_snapshot,
)

__all__ = [
    "FACEMCAP_QUERY_ACTIONS",
    "facemcap_is_write",
    "facemcap_query",
    "format_facemcap_query",
    "register",
]

FACEMCAP_QUERY_ACTIONS = (
    "status", "home", "actions", "takes", "take", "frames",
    "frame", "morphs", "unmapped", "latest",
    "load", "drive", "export", "render", "attach", "drop")
_FC_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "list": "takes", "show": "take",
               "remove": "drop", "delete": "drop"}
_FC_WRITE_ACTIONS = frozenset(
    ("load", "drive", "export", "render", "attach", "drop"))
_FC_SOURCE = (
    "Devon facemcap organ (nomorals.media.facemcap — an ARKit "
    "LiveLink CSV, a .morph_anim.json manifest or a face-take "
    "JSON becomes a face take of per-frame rig blendshape "
    "weights and bone rotations in (z, x, y) degrees, in the "
    "shared process take registry; provenance the owner's own "
    "recording, unmapped morphs named, never silently "
    "dropped)")
_FC_RELEVANCE = {
    "query": ("actions", "takes", "frames", "morphs",
              "unmapped"),
    "name": ("status", "take", "frames", "frame", "morphs",
             "unmapped", "load", "drive", "export", "render",
             "attach", "drop"),
    "path": ("load",),
    "mapping": ("load",),
    "root": ("load",),
    "fps": ("load",),
    "rig": ("drive", "render"),
    "render_dir": ("drive",),
    "export": ("drive",),
    "output": ("export", "render"),
    "show": ("attach",),
    "index": ("frame", "render"),
}


def facemcap_is_write(action: Any) -> bool:
    """True when the action mutates the registry/a show or
    carries a path (POST-only): load/drive/attach/drop mutate
    state, export/render write files."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _FC_ALIASES.get(act, act) in _FC_WRITE_ACTIONS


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
    """Explicit home, then the context's, then a non-blank
    NM_HOME, then ~/.nomorals (via the shared home_dir seam).
    A blank NM_HOME is no home at all, never a relative
    folder named spaces (wave 213 blank-NM_HOME fix)."""
    from ..core.failure_store import home_dir

    if isinstance(home, (str, os.PathLike)) and str(home).strip():
        return str(home_dir(os.fspath(home).strip()))
    from_context = _home_from_context(context)
    if from_context:
        return str(home_dir(from_context))
    env = (os.environ.get("NM_HOME") or "").strip()
    if env:
        return str(home_dir(env))
    return str(home_dir("~/.nomorals"))


def _fc_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _FC_SOURCE, **extra}
    out["reply"] = format_facemcap_query(out)
    return out


def _fc_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _classify(exc: Exception) -> str:
    kind = str(getattr(exc, "kind", "") or "")
    if kind in ("unknown_take", "unknown_session",
                "unknown_show", "missing_take", "missing_csv",
                "missing_manifest", "missing_mapping",
                "missing_file", "bad_frame"):
        return "not_found"
    if kind in ("bad_input", "bad_output", "bad_output_path",
                "bad_rig", "bad_face_take"):
        return "bad_input"
    if kind in ("symlink_file", "symlink_mapping",
                "symlink_output", "bad_take", "bad_csv",
                "invalid_csv", "empty_csv", "no_morphs",
                "no_frames", "bad_timecode", "bad_morph",
                "bad_manifest", "bad_mapping"):
        return "refused"
    if kind in ("missing_pil", "unwritable_output",
                "write_failed"):
        return "unavailable"
    return "upstream"


def _scrub(message: str, secrets: list[str]) -> str:
    """Organ messages are already path-free; this is the belt
    to that braces — a query error never echoes the caller's
    path back."""
    text = str(message or "facemcap failed")
    for secret in secrets:
        if secret:
            text = text.replace(secret, "that path").replace(
                os.path.expanduser(secret), "that path")
    return text


def _rig_session(rig_name: str) -> Any:
    """The named rig session, or None. The default rig is
    materialised on a write verb, as it always has been; a
    named unknown rig is refused, never created."""
    from ..media.rig import get_session, peek_session
    session = peek_session(rig_name)
    if session is None and rig_name == "default":
        session = get_session("default")
    return session


def facemcap_query(action: str = "status", *, query: str = "",
                   name: str = "", path: str = "",
                   mapping: str = "", root: str = "",
                   fps: Any = None, rig: str = "",
                   render_dir: str = "", export: str = "",
                   output: str = "", show: str = "",
                   index: Any = None,
                   limit: Any = 20, offset: Any = 0,
                   home: Any = None,
                   context: Any = None) -> dict[str, Any]:
    """Compose the facemcap organ exactly. ``limit``/``offset``
    page every list with count/total/has_more and no repeat
    or skip. Validation runs before any take, file, rig or
    show is touched; reads create nothing."""
    if action is not None and not isinstance(action, str):
        return _fc_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _FC_ALIASES.get(raw, raw)
    if action not in FACEMCAP_QUERY_ACTIONS:
        return _fc_err(
            "unknown facemcap action — one of "
            f"{', '.join(FACEMCAP_QUERY_ACTIONS)}", action=action)
    for fname, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _fc_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _fc_err("limit must be >= 1 and offset >= 0",
                       action=action)
    fields = {"query": query, "name": name, "path": path,
              "mapping": mapping, "root": root, "rig": rig,
              "render_dir": render_dir, "export": export,
              "output": output, "show": show}
    for fname, value in fields.items():
        if value is not None and not isinstance(value, str):
            return _fc_err(f"{fname} must be a string",
                           action=action)
        fields[fname] = (value or "").strip()
    if home is not None and not (
            isinstance(home, (str, os.PathLike))
            and str(home).strip()):
        return _fc_err("home must be a path string", action=action)
    if fps is not None and (
            isinstance(fps, bool)
            or not isinstance(fps, (int, float))
            or not math.isfinite(fps) or fps <= 0):
        return _fc_err(
            "fps must be a positive finite number "
            "(0 is refused, never widened)", action=action)
    if index is not None and (
            isinstance(index, bool)
            or not isinstance(index, int) or index < 0):
        return _fc_err(
            "index must be an integer >= 0 "
            "(0 is the first frame, kept real)", action=action)
    given = {fname: bool(fields[fname]) for fname in fields}
    given["fps"] = fps is not None
    given["index"] = index is not None
    for fname, actions in _FC_RELEVANCE.items():
        if given[fname] and action not in actions:
            return _fc_err(
                f"{fname} belongs to {'/'.join(actions)}; "
                f"{action} does not take it", action=action)
    take_name = fields["name"] or "default"
    for label, value in (("name", take_name),
                         ("rig", fields["rig"]),
                         ("show", fields["show"])):
        if value and ("/" in value or "\\" in value
                      or "\x00" in value
                      or value in (".", "..")):
            return _fc_err(
                f"{label} must be a plain name (no path "
                "separators)", action=action)
    for fname in ("path", "mapping", "render_dir", "export",
                  "output"):
        if "\x00" in fields[fname]:
            return _fc_err(f"{fname} must be plain text",
                           action=action)
    if fields["mapping"].lower() == "false":
        return _fc_err(
            "mapping must be 'arkit', a mapping file path, "
            "or omitted for identity", action=action)
    if action == "load":
        if not fields["path"]:
            return _fc_err(
                "load needs path=<take.morph_anim.json|"
                "take.json|take.csv>", action=action)
        suffix = Path(fields["path"]).suffix.lower()
        if suffix not in (".json", ".csv"):
            return _fc_err(
                "load takes a .morph_anim.json manifest, a "
                "face-take .json or a .csv recording",
                action=action)
        if suffix == ".json" and (
                fields["mapping"] or fields["root"]
                or fps is not None):
            return _fc_err(
                "mapping/root/fps belong to a .csv load; a "
                ".json take carries its own", action=action)
    if action in ("export", "render"):
        if not fields["output"]:
            need = "path.json" if action == "export" else "path.png"
            return _fc_err(f"{action} needs output=<{need}>",
                           action=action)
        want = ".json" if action == "export" else ".png"
        if Path(fields["output"]).suffix.lower() != want:
            return _fc_err(
                f"{action} output must end in {want}",
                action=action)
    if action == "drive" and fields["export"] \
            and Path(fields["export"]).suffix.lower() != ".bvh":
        return _fc_err("drive export must end in .bvh",
                       action=action)
    if action == "attach" and not fields["show"]:
        return _fc_err("attach needs show=<show>", action=action)
    frame_index = 0 if index is None else index
    rig_name = fields["rig"] or "default"

    home_path = _resolve_home(context, home)
    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(FACEMCAP_QUERY_ACTIONS),
        "post_only": [a for a in FACEMCAP_QUERY_ACTIONS
                      if facemcap_is_write(a)],
        "source": _FC_SOURCE}
    q = fields["query"].lower()
    secrets = [fields["path"], fields["mapping"],
               fields["output"], fields["render_dir"],
               fields["export"]]

    def _finish(out: dict[str, Any]) -> dict[str, Any]:
        out["reply"] = format_facemcap_query(out)
        return out

    def _catalogue(rows: list[dict[str, Any]], key: str):
        rows = [r for r in rows if not q or q in " ".join(
            str(r.get(k, "")) for k in r).lower()]
        page, meta = _fc_page(rows, limit, offset)
        return _finish({**base, key: page, **meta})

    def _missing(what: str = "take") -> dict[str, Any]:
        return _fc_err(
            f"no face {what} by that name — load it first"
            if what == "take" else
            f"no {what} by that name — create it first",
            kind="not_found", action=action)

    # Catalogue / registry reads create nothing.
    if action == "actions":
        return _catalogue(
            [{"name": a, "write": facemcap_is_write(a)}
             for a in FACEMCAP_QUERY_ACTIONS], "catalogue")
    if action == "home":
        return _finish({**base, "home": home_path})
    if action == "takes":
        return _catalogue(takes_snapshot(), "takes")
    if action == "latest":
        rows = takes_snapshot()
        if not rows:
            return _fc_err(
                "no face takes yet — load one first",
                kind="not_found", action=action)
        return _finish({**base, "latest": rows[-1]})
    if action == "status" and not fields["name"]:
        rows = takes_snapshot()
        return _finish({
            **base, "home": home_path,
            "takes": len(rows),
            "frames": sum(r.get("frames", 0) for r in rows
                          if not r.get("damaged")),
            "default_loaded": any(
                r["name"] == "default" for r in rows)})
    if action == "load":
        try:
            take = load_take(
                take_name, fields["path"],
                mapping=fields["mapping"] or None,
                root_name=fields["root"] or None,
                fps=float(fps) if fps is not None else None)
        except Exception as exc:  # noqa: BLE001 - named
            return _fc_err(_scrub(str(exc), secrets),
                           kind=_classify(exc), action=action)
        return _finish({**base, "take": take.to_dict(),
                        "loaded": True})
    if action == "drop":
        if peek_take(take_name) is None:
            return _missing()
        try:
            dropped = drop_take(take_name)
        except Exception as exc:  # noqa: BLE001 - named
            return _fc_err(_scrub(str(exc), secrets),
                           kind=_classify(exc), action=action)
        return _finish({**base, "dropped": dropped["take"],
                        "frames": dropped["frames"]})

    take = peek_take(take_name)
    if take is None:
        return _missing()
    if action in ("status", "take"):
        return _finish({**base, "take": take.to_dict()})
    if action == "frames":
        rows = [dict(frame.to_dict(), index=i)
                for i, frame in enumerate(take.frames)]
        if q:
            rows = [r for r in rows if q in " ".join(
                list(r["blendshapes"]) + list(r["bones"])
            ).lower()]
        page, meta = _fc_page(rows, limit, offset)
        return _finish({**base, "name": take_name,
                        "frames": page, **meta})
    if action == "frame":
        if frame_index >= take.total:
            return _fc_err(
                f"that take has frames 0..{take.total - 1}, "
                f"got {frame_index}",
                kind="not_found", action=action,
                name=take_name, index=frame_index,
                total=take.total)
        return _finish({**base, "name": take_name,
                        "index": frame_index,
                        "total": take.total,
                        "frame": take.frames[
                            frame_index].to_dict()})
    if action == "morphs":
        unmapped = set(take.unmapped)
        return _catalogue(
            [{"name": m, "mapped": m not in unmapped}
             for m in take.morph_names], "morphs")
    if action == "unmapped":
        return _catalogue(
            [{"name": m} for m in take.unmapped], "unmapped")
    try:
        if action == "export":
            result = export_take_json(take, fields["output"])
            return _finish({**base, "export": result,
                            "name": take_name,
                            "frames": take.total})
        if action == "attach":
            from ..media.show import get_show
            try:
                show = get_show(fields["show"])
            except Exception as exc:  # noqa: BLE001 - named
                return _fc_err(_scrub(str(exc), secrets),
                               kind=_classify(exc),
                               action=action)
            result = show.attach_face_take(take.player())
            return _finish({**base, "attach": result,
                            "name": take_name,
                            "show": fields["show"]})
        # drive / render go through a rig session.
        session = _rig_session(rig_name)
        if session is None:
            return _missing("rig session")
        if action == "render":
            result = render_frame(
                session, take, frame_index, fields["output"])
            return _finish({**base, "render": result,
                            "name": take_name})
        posed = drive_take(session, take)
        result = {
            "take": take.name, "frames": len(posed),
            "fps": take.fps,
            "duration_s": round(take.duration_s, 3),
            "rig_session": rig_name,
            "rig": session.rig.name}
        if fields["render_dir"]:
            result["rendered"] = session.render_take(
                posed, out_dir=fields["render_dir"])
        if fields["export"]:
            result["export"] = session.export_bvh(
                posed, fields["export"])
        return _finish({**base, "drive": result,
                        "name": take_name})
    except Exception as exc:  # noqa: BLE001 - named
        return _fc_err(_scrub(str(exc), secrets),
                       kind=_classify(exc), action=action)


def format_facemcap_query(out: dict[str, Any]) -> str:
    """The plain-words reply (TG/WA parity): one honest
    summary, frames and unmapped morphs counted."""
    if not out.get("ok"):
        return f"facemcap: {out.get('error') or 'failed'}"
    action = out.get("action")
    if action == "status" and "takes" in out:
        return (f"facemcap: {out.get('takes', 0)} take(s), "
                f"{out.get('frames', 0)} frame(s) loaded")
    if action in ("status", "take", "latest", "load"):
        row = out.get("take") or out.get("latest") or {}
        verb = "loaded" if action == "load" else "is"
        text = (f"facemcap {row.get('name')} {verb}: "
                f"{row.get('frames', 0)} frames, "
                f"{row.get('fps')}fps, "
                f"{row.get('duration_s')}s, root "
                f"{row.get('root') or '(none)'}, "
                f"{len(row.get('morphs') or [])} morphs")
        if row.get("unmapped"):
            text += (f", {len(row['unmapped'])} unmapped: "
                     + ", ".join(row["unmapped"]))
        return text
    if action == "home":
        return f"facemcap home is {out.get('home')}"
    if action == "actions":
        names = [r["name"] for r in out.get("catalogue") or []]
        return (f"facemcap actions ({out.get('total', 0)}): "
                + ", ".join(names))
    if action == "takes":
        rows = out.get("takes") or []
        if not rows:
            return "no face takes yet — load one first"
        lines = [f"{out.get('total', 0)} face take(s):"]
        for row in rows:
            if row.get("damaged"):
                lines.append(f"  {row['name']}: damaged")
                continue
            lines.append(
                f"  {row['name']}: {row['frames']} frames, "
                f"{row['fps']}fps, {row['duration_s']}s, root "
                f"{row['root'] or '(none)'}, "
                f"{len(row['morphs'])} morphs"
                + (f", {len(row['unmapped'])} unmapped"
                   if row["unmapped"] else ""))
        return "\n".join(lines)
    if action == "frames":
        return (f"{out.get('total', 0)} frame(s) in "
                f"{out.get('name')}")
    if action == "frame":
        frame = out.get("frame") or {}
        return (f"{out.get('name')} frame {out.get('index')} "
                f"of {out.get('total')}: "
                f"{len(frame.get('blendshapes') or {})} "
                f"blendshapes, "
                f"{len(frame.get('bones') or {})} bones")
    if action == "morphs":
        names = [r["name"] for r in out.get("morphs") or []]
        return (f"morphs ({out.get('total', 0)}): "
                + ", ".join(names))
    if action == "unmapped":
        names = [r["name"] for r in out.get("unmapped") or []]
        if not names:
            return "every morph is mapped"
        return (f"unmapped morphs ({out.get('total', 0)}): "
                + ", ".join(names))
    if action == "drive":
        result = out.get("drive") or {}
        return (f"facemcap {result.get('take')} driven "
                f"through rig {result.get('rig')}: "
                f"{result.get('frames')} frames, "
                f"{result.get('fps')}fps")
    if action == "export":
        result = out.get("export") or {}
        return (f"exported {result.get('frames')} frames to "
                f"{result.get('path')}")
    if action == "render":
        result = out.get("render") or {}
        return (f"rendered frame {result.get('frame')} to "
                f"{result.get('path')}")
    if action == "attach":
        return (f"facemcap {out.get('name')} attached to "
                f"show {out.get('show')}")
    if action == "drop":
        return (f"dropped face take {out.get('dropped')} "
                f"({out.get('frames', 0)} frames)")
    return "facemcap: done"


def register(registry: Any) -> None:
    """Attach the facemcap family to a registry."""
    context = registry.context

    @registry.register(
        "facemcap",
        description=(
            "ARKit LiveLink CSV facial capture — a recording "
            "becomes a face take (bevy-facial-mocap pattern, "
            "pattern only). A LiveLink CSV (SMPTE timecode, "
            "blendshape count, one float column per ARKit morph) "
            "plus a mapping (morph rename, bone rotations with "
            "axis/offset/scale) loads as a take: per-frame rig "
            "blendshape weights and bone rotations in (z, x, y) "
            "degrees, drivable through a rig session, attachable "
            "to a show, exportable as a face-take JSON or a "
            "driven BVH. Facemcap actions: load=<load a take "
            "from a .morph_anim.json manifest, a face-take .json "
            "or a .csv, node=<name>, sources=[path], params=<{"
            "mapping: path|'arkit', root_name, fps}>>; list=<"
            "loaded takes>; status=<one take's state, node=<"
            "name>>; drive=<drive the whole take through a rig "
            "session, node=<take>, value=<rig session>, params=<{"
            "render_dir, export: path.bvh}>>; frame=<one frame "
            "as data, node=<take>, params=<{index}>>; export=<"
            "write the take as a face-take JSON, node=<take>, "
            "output=<path.json>>; render=<render one frame as a "
            "PNG, node=<take>, value=<rig session>, output=<"
            "path.png>, params=<{index}>>; drop=<drop a take, "
            "node=<name>>; attach=<attach a take to a show, node="
            "<take>, value=<show>>; takes/take/frames/morphs/"
            "unmapped/latest/home/actions=<paged reads over the "
            "registry and catalogues, creating nothing>. "
            "action=<load|list|status|drive|frame|export|render|"
            "drop|attach|takes|take|frames|morphs|unmapped|"
            "latest|home|actions>; sources=<list of paths>; "
            "output=<path to write>."
        ),
        capability=Capability.FS_WRITE,
        # Per-action narrowing: reads are pure reads of take
        # state; load/drive/attach/drop mutate only in-memory
        # registry/show state; export/render write files and
        # keep the fs.write maximum. Unknown actions fall
        # through to the maximum, so a typo is refused by the
        # capability gate before dispatch.
        action_capabilities={
            "status": Capability.FS_READ,
            "list": Capability.FS_READ,
            "home": Capability.FS_READ,
            "actions": Capability.FS_READ,
            "takes": Capability.FS_READ,
            "take": Capability.FS_READ,
            "frames": Capability.FS_READ,
            "frame": Capability.FS_READ,
            "morphs": Capability.FS_READ,
            "unmapped": Capability.FS_READ,
            "latest": Capability.FS_READ,
        },
    )
    def facemcap_tool(action: str = "status",
                      sources: list[str] | None = None,
                      output: str = "", kind: str = "",
                      node: str = "", value: Any = None,
                      command: str = "",
                      params: dict | None = None,
                      title: str = "",
                      ) -> dict[str, Any]:
        # Legacy brain shape over the composed query: garbage
        # types refused by name (a bare-string sources is one
        # path, never char-split; "false"/0 never laundered),
        # errors raised as before.
        if action is not None and not isinstance(action, str):
            raise ValueError("facemcap action must be a string")
        verb = str(action or "status").strip().lower()
        if params is not None and not isinstance(params, dict):
            raise ValueError("facemcap params must be an object")
        args = dict(params or {})
        unknown = sorted(set(args) - {
            "mapping", "root_name", "fps", "index",
            "render_dir", "export"})
        if unknown:
            raise ValueError(
                f"unknown facemcap param(s): {', '.join(unknown)}")
        if isinstance(sources, (str, os.PathLike)):
            source_list = [os.fspath(sources)]
        elif sources is None:
            source_list = []
        elif isinstance(sources, (list, tuple)):
            source_list = list(sources)
        else:
            raise ValueError(
                "facemcap sources must be a list of paths")
        if len(source_list) > 1:
            raise ValueError(
                "facemcap takes one recording at a time — "
                f"got {len(source_list)} sources")
        if source_list and not isinstance(source_list[0], str):
            raise ValueError("facemcap sources must be paths")
        if node is not None and not isinstance(node, str):
            raise ValueError("facemcap node must be a string")
        if output is not None and not isinstance(output, str):
            raise ValueError("facemcap output must be a string")
        if value is not None and not isinstance(value, str):
            raise ValueError(
                "facemcap value must be a rig/show name")
        # Falsy-but-present params ("false", 0, False) are
        # passed through to be refused by name, never
        # laundered into a default.
        def _param(key):
            value_ = args.get(key)
            return "" if value_ is None else value_

        path = source_list[0] if source_list else ""
        if verb == "load" and not path:
            raise ValueError(
                "load needs sources=[path.morph_anim.json|"
                "path.json|path.csv]")
        if verb in ("export", "render") and not output:
            need = "path.json" if verb == "export" else "path.png"
            raise ValueError(f"{verb} needs output=<{need}>")
        if verb == "attach" and not (value or "").strip():
            raise ValueError("attach needs value=<show>")
        name = "" if verb in ("list", "takes") else (
            (node or "").strip() or "default")
        result = facemcap_query(
            verb, name=name, path=path,
            mapping=_param("mapping"),
            root=_param("root_name"),
            fps=args.get("fps"),
            rig=(value or "") if verb in ("drive", "render")
            else "",
            render_dir=_param("render_dir"),
            export=_param("export"),
            output=output or "",
            show=(value or "") if verb == "attach" else "",
            index=args.get("index"),
            limit=1_000_000, context=context)
        if not result.get("ok"):
            if verb not in FACEMCAP_QUERY_ACTIONS \
                    and verb not in _FC_ALIASES:
                raise ValueError(
                    f"unknown facemcap action {action!r}; "
                    f"use one of {', '.join(FACEMCAP_QUERY_ACTIONS)}")
            if result.get("error_kind") == "not_found" \
                    and verb not in ("latest", "frame") \
                    and "face take" in str(result.get("error")):
                raise FaceMocapError(
                    "no face take by that name — load it first "
                    "(facemcap load / nm facemcap load)",
                    kind="unknown_take")
            if verb == "frame" \
                    and result.get("error_kind") == "not_found":
                take = peek_take(name)
                total = take.total if take is not None else 0
                raise FaceMocapError(
                    f"take {name!r} has frames 0..{total - 1}, "
                    f"got {args.get('index') or 0}",
                    kind="bad_frame")
            raise ValueError(result.get("error")
                             or "facemcap failed")
        if verb in ("list", "takes"):
            return {"takes": result["takes"]}
        if verb in ("status", "take"):
            return dict(result["take"])
        if verb == "load":
            return dict(result["take"], ok=True)
        if verb == "drive":
            return dict(result["drive"])
        if verb == "frame":
            return dict(result["frame"], take=result["name"],
                        index=result["index"],
                        total=result["total"])
        if verb == "export":
            return dict(result["export"])
        if verb == "render":
            return dict(result["render"])
        if verb == "drop":
            return {"ok": True, "take": result["dropped"],
                    "frames": result["frames"]}
        if verb == "attach":
            return dict(result["attach"])
        return {key: value_ for key, value_ in result.items()
                if key not in ("reply", "actions", "post_only",
                               "source")}
