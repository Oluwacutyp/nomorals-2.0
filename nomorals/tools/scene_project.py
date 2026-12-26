"""Scene project: one directory tying scenes, takes, rigs and
assets together (StreamTwo's UE project shape, pattern only, no
upstream code).

A thin surface over :mod:`nomorals.media.project` — the organ
owns the manifest, the config, the content index, validation and
the show seam; the tool only routes arguments and shapes the
reply.

One project is one directory, direct, no hub: it holds its own
scenes, takes, rigs and assets, and a show bound to it runs the
project's content. Writes project files, so FS_WRITE.

Wave 219 parity composition: ``scene_project_query`` composes the
same organ exactly — no second manifest, registry or store —
behind status/home/actions/kinds/asset_kinds/modules/plugins/
projects/project/entries/entry/validate/config/open_scene reads
(paged, creating and loading nothing) and create/open/
import_uproject/add_scene/add_take/add_rig/add_asset/remove/
set_default/export/bind_show/drop/save (POST-only, so file paths
never ride a query string). The brain tool delegates to the same
query, legacy shapes kept. Validation runs before any project,
file or registry entry is touched; a missing project/entry/file
is not_found, a corrupt manifest/config or symlinked source is
refused by name, and no filesystem path is ever echoed in an
error or a read (the home action names the home, as every
department's does). Create/import default under
``<NM_HOME>/projects`` — never silently into the process cwd.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..core.policy import Capability

__all__ = [
    "SCENE_PROJECT_QUERY_ACTIONS",
    "format_scene_project_query",
    "register",
    "scene_project_is_write",
    "scene_project_query",
]

SCENE_PROJECT_QUERY_ACTIONS = (
    "status", "home", "actions", "kinds", "asset_kinds",
    "modules", "plugins", "projects", "project", "entries",
    "entry", "validate", "config", "open_scene",
    "create", "open", "import_uproject", "add_scene",
    "add_take", "add_rig", "add_asset", "remove", "set_default",
    "export", "bind_show", "drop", "save")
_SP_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "list": "projects", "show": "project",
               "import": "import_uproject",
               "problems": "validate"}
_SP_WRITE_ACTIONS = frozenset((
    "create", "open", "import_uproject", "add_scene", "add_take",
    "add_rig", "add_asset", "remove", "set_default", "export",
    "bind_show", "drop", "save"))
_SP_SOURCE = (
    "Devon scene-project organ (nomorals.media.project — sealed "
    ".dvproject manifest with modules/plugins/targets/content "
    "index, Config/DefaultProject.ini, Content/Scenes|Takes|"
    "Rigs|Assets validated by actually loading/parsing each "
    "entry, show seam over the mocap store; provenance the "
    "owner's own project directory, entries recorded copy-vs-"
    "link and never invented)")
_SP_KINDS = ("scenes", "takes", "rigs", "assets")
_SP_KIND_ALIASES = {"scene": "scenes", "take": "takes",
                    "rig": "rigs", "asset": "assets"}
_SP_NEEDS_PROJECT = frozenset((
    "project", "entries", "entry", "validate", "config",
    "open_scene", "add_scene", "add_take", "add_rig",
    "add_asset", "remove", "set_default", "export", "bind_show",
    "drop", "save"))
_SP_RELEVANCE = {
    "query": ("actions", "kinds", "asset_kinds", "modules",
              "plugins", "projects", "entries"),
    "name": tuple(sorted(_SP_NEEDS_PROJECT | {"create"})),
    "kind": ("entries", "entry", "remove"),
    "entry": ("entry", "add_scene", "add_take", "add_rig",
              "add_asset", "remove"),
    "scene": ("set_default", "open_scene"),
    "take": ("bind_show",),
    "show": ("bind_show",),
    "description": ("create",),
    "category": ("create",),
    "root": ("create", "import_uproject"),
    "path": ("open", "import_uproject", "add_scene", "add_take",
             "add_rig", "add_asset"),
    "output": ("export",),
    "copy": ("add_scene", "add_take", "add_rig", "add_asset"),
    "delete_file": ("remove",),
    "asset_kind": ("add_asset",),
}


def scene_project_is_write(action: Any) -> bool:
    """True when the action writes, loads or carries a path
    (POST-only)."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _SP_ALIASES.get(act, act) in _SP_WRITE_ACTIONS


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    if settings is None:
        return None
    for attr in ("home_path", "home"):
        home = getattr(settings, attr, None)
        if isinstance(home, (str, os.PathLike)) and str(home).strip():
            return os.path.expanduser(os.fspath(home).strip())
    return None


def _resolve_home(context: Any, home: Any = None) -> str:
    """Explicit home, then the context's, then a non-blank
    NM_HOME, then ~/.nomorals (wave 219 blank-NM_HOME fix)."""
    if isinstance(home, (str, os.PathLike)) and str(home).strip():
        return os.path.expanduser(os.fspath(home).strip())
    from_context = _home_from_context(context)
    if from_context:
        return from_context
    env = (os.environ.get("NM_HOME") or "").strip()
    if env:
        return os.path.expanduser(env)
    return os.path.expanduser("~/.nomorals")


def _sp_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _SP_SOURCE, **extra}
    out["reply"] = format_scene_project_query(out)
    return out


def _sp_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _scrub_status(status: dict[str, Any]) -> dict[str, Any]:
    """A status row without the filesystem root: the project is
    named, the path that reached it is not echoed."""
    out = dict(status)
    root = str(out.pop("root", "") or "")
    out["root_name"] = Path(root).name if root else ""
    return out


def _entry_row(kind: str, entry: str,
               rec: dict[str, Any], root: Path) -> dict[str, Any]:
    raw = str(rec.get("path") or "")
    target = Path(raw) if rec.get("kind") == "link" \
        else root / raw
    row = {"kind": kind, "entry": entry,
           "stored": rec.get("kind"),
           "file": Path(raw).name,
           "exists": target.is_file()}
    if kind == "assets":
        row["asset_kind"] = rec.get("asset_kind", "file")
    return row


def _project_error(exc: Any, action: str) -> dict[str, Any]:
    """Map an organ refusal to a named, path-free error. The
    organ's messages carry paths; the query never echoes them."""
    kind = str(getattr(exc, "kind", "") or "")
    table = {
        "unknown_entry": ("not_found",
                          "no such project or entry"),
        "missing_file": ("not_found", "no such file"),
        "not_a_project": ("not_found",
                          "that is not a Devon project"),
        "already_exists": ("refused",
                           "that project or export already "
                           "exists"),
        "duplicate_entry": ("refused",
                            "that entry already exists"),
        "bad_seal": ("refused",
                     "project manifest seal mismatch — edited "
                     "or corrupted after it was written"),
        "bad_manifest": ("refused",
                         "project manifest is damaged or "
                         "refused"),
        "bad_config": ("refused",
                       "project config is damaged or refused"),
        "bad_name": ("bad_input", "invalid project/entry name"),
        "bad_entry": ("refused", "entry refused"),
        "bad_scene": ("refused",
                      "that file is not a loadable scene"),
        "bad_take": ("refused",
                     "that file is not a parseable take"),
        "bad_rig": ("refused",
                    "that file is not a valid rig definition"),
        "unknown_module": ("refused", "unknown project module"),
        "unknown_plugin": ("refused", "unknown project plugin"),
        "bad_target": ("refused", "bad project target"),
    }
    error_kind, message = table.get(
        kind, ("refused", "scene project request refused"))
    return _sp_err(message, kind=error_kind, action=action)


def scene_project_query(action: str = "status", *, query: str = "",
                        name: str = "", kind: str = "",
                        entry: str = "", scene: str = "",
                        take: str = "", show: str = "",
                        description: str = "", category: str = "",
                        root: Any = None, path: Any = None,
                        output: Any = None, copy: Any = None,
                        delete_file: Any = None,
                        asset_kind: str = "",
                        limit: Any = 20, offset: Any = 0,
                        home: Any = None,
                        context: Any = None) -> dict[str, Any]:
    """Compose the scene-project organ exactly. ``limit``/
    ``offset`` page every list with count/total/has_more and no
    repeat or skip. Validation runs before any project, file or
    registry entry is touched; reads create and load nothing."""
    from ..media.project import (
        ASSET_KINDS, CONTENT_DIRS, KNOWN_MODULES, KNOWN_PLUGINS,
        Project, drop_project, get_project, list_projects,
        load_project)
    from ..media.project.errors import ProjectError
    from ..media.project.manifest import (
        default_modules, default_plugins, default_targets)

    if action is not None and not isinstance(action, str):
        return _sp_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _SP_ALIASES.get(raw, raw)
    if action not in SCENE_PROJECT_QUERY_ACTIONS:
        return _sp_err(
            "unknown scene_project action — one of "
            f"{', '.join(SCENE_PROJECT_QUERY_ACTIONS)}")
    for fname, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _sp_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _sp_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if home is not None and (not isinstance(
            home, (str, os.PathLike)) or not str(home).strip()):
        return _sp_err("home must be a non-blank path",
                       action=action)
    fields: dict[str, Any] = {
        "query": query, "name": name, "kind": kind,
        "entry": entry, "scene": scene, "take": take,
        "show": show, "description": description,
        "category": category, "root": root, "path": path,
        "output": output, "copy": copy,
        "delete_file": delete_file, "asset_kind": asset_kind}
    for fname in ("query", "name", "kind", "entry", "scene",
                  "take", "show", "description", "category",
                  "asset_kind"):
        value = fields[fname]
        if value is not None and not isinstance(value, str):
            return _sp_err(f"{fname} must be a string",
                           action=action)
        fields[fname] = (value or "").strip()
    for fname in ("root", "path", "output"):
        value = fields[fname]
        if value is not None and (
                not isinstance(value, (str, os.PathLike))
                or not str(value).strip()):
            return _sp_err(f"{fname} must be a non-blank path",
                           action=action)
        fields[fname] = (os.fspath(value).strip()
                         if value is not None else None)
    for fname in ("copy", "delete_file"):
        if fields[fname] is not None and not isinstance(
                fields[fname], bool):
            return _sp_err(f"{fname} must be a boolean",
                           action=action)
    # Silent-ignore fix: a field that does not belong to the
    # action refuses instead of being quietly dropped. Falsy
    # values count as present: copy=False and delete_file=False
    # are real choices, never widened to the default.
    for fname, actions in _SP_RELEVANCE.items():
        value = fields[fname]
        present = value not in (None, "")
        if present and action not in actions:
            return _sp_err(
                f"{fname} does not belong to scene_project "
                f"{action}", action=action)
    kind_norm = _SP_KIND_ALIASES.get(
        fields["kind"].lower(), fields["kind"].lower())
    if fields["kind"] and kind_norm not in _SP_KINDS:
        return _sp_err(
            "unknown entry kind — one of "
            f"{', '.join(_SP_KINDS)}", action=action)
    fields["kind"] = kind_norm
    if action in _SP_NEEDS_PROJECT and not fields["name"]:
        fields["name"] = "default"
    if action == "create" and not fields["name"]:
        return _sp_err("create needs a project name",
                       action=action)
    if action in ("open", "import_uproject", "add_scene",
                  "add_take", "add_rig", "add_asset") \
            and not fields["path"]:
        return _sp_err(f"{action} needs a path", action=action)
    if action == "export" and not fields["output"]:
        return _sp_err("export needs an output directory",
                       action=action)
    if action == "entry" and not fields["entry"]:
        return _sp_err("entry needs an entry name", action=action)
    if action == "remove" and (
            not fields["kind"] or not fields["entry"]):
        return _sp_err("remove needs kind and entry",
                       action=action)
    if action in ("set_default", "open_scene") \
            and not fields["scene"]:
        return _sp_err(f"{action} needs a scene name",
                       action=action)

    resolved_home = _resolve_home(context, home)
    needle = fields["query"].lower()

    def base(**extra: Any) -> dict[str, Any]:
        out = {"ok": True, "action": action,
               "source": _SP_SOURCE, **extra}
        out["reply"] = format_scene_project_query(out)
        return out

    def entry_name() -> str:
        return fields["entry"] or Path(fields["path"]).stem

    try:
        if action == "home":
            return base(home=resolved_home,
                        home_exists=Path(resolved_home).is_dir(),
                        projects_root=str(
                            Path(resolved_home) / "projects"))
        if action == "actions":
            rows = [{"name": act,
                     "write": act in _SP_WRITE_ACTIONS}
                    for act in SCENE_PROJECT_QUERY_ACTIONS
                    if needle in act]
            page, paging = _sp_page(rows, limit, offset)
            return base(catalogue=page, post_only=sorted(
                _SP_WRITE_ACTIONS), **paging)
        if action == "kinds":
            rows = [{"kind": k, "content_dir": CONTENT_DIRS[k]}
                    for k in _SP_KINDS if needle in k]
            page, paging = _sp_page(rows, limit, offset)
            return base(kinds=page, **paging)
        if action == "asset_kinds":
            rows = [{"suffix": suffix, "asset_kind": akind}
                    for suffix, akind in sorted(ASSET_KINDS.items())
                    if needle in suffix or needle in akind]
            page, paging = _sp_page(rows, limit, offset)
            return base(asset_kinds=page, **paging)
        if action == "modules":
            rows = [dict(m) for m in default_modules()
                    if needle in m["name"]]
            page, paging = _sp_page(rows, limit, offset)
            return base(modules=page,
                        known=sorted(KNOWN_MODULES), **paging)
        if action == "plugins":
            rows = [dict(p) for p in default_plugins()
                    if needle in p["name"]]
            page, paging = _sp_page(rows, limit, offset)
            return base(plugins=page,
                        known=sorted(KNOWN_PLUGINS), **paging)
        if action == "status":
            rows = [_scrub_status(r) for r in list_projects()]
            return base(
                home=resolved_home,
                loaded=len(rows),
                projects=[r["name"] for r in rows],
                scenes=sum(len(r["scenes"]) for r in rows),
                takes=sum(len(r["takes"]) for r in rows),
                rigs=sum(len(r["rigs"]) for r in rows),
                assets=sum(len(r["assets"]) for r in rows),
                kinds=list(_SP_KINDS),
                targets=[t["name"] for t in default_targets()])
        if action == "projects":
            rows = [_scrub_status(r) for r in list_projects()
                    if needle in r["name"].lower()
                    or needle in (r["description"] or "").lower()
                    or needle in (r["category"] or "").lower()]
            page, paging = _sp_page(rows, limit, offset)
            return base(projects=page, **paging)
        if action == "create":
            root_dir = fields["root"] or str(
                Path(resolved_home) / "projects")
            project = Project.create(
                fields["name"], root_dir,
                description=fields["description"],
                category=fields["category"])
            load_project(project.manifest_path)
            return base(project=_scrub_status(project.status()),
                        created=True)
        if action == "open":
            project = load_project(fields["path"])
            return base(project=_scrub_status(project.status()),
                        opened=True)
        if action == "import_uproject":
            root_dir = fields["root"] or str(
                Path(resolved_home) / "projects")
            project, receipt = Project.from_uproject(
                fields["path"], root_dir)
            load_project(project.manifest_path)
            return base(project=_scrub_status(project.status()),
                        import_receipt=receipt, imported=True)

        # Everything left works on one loaded project.
        project = get_project(fields["name"])
        if action == "project":
            return base(project=_scrub_status(project.status()))
        if action == "entries":
            rows = []
            for k in _SP_KINDS:
                if fields["kind"] and k != fields["kind"]:
                    continue
                for entry_name_, rec in sorted(
                        project.entries[k].items()):
                    if needle and needle not in entry_name_.lower():
                        continue
                    rows.append(_entry_row(
                        k, entry_name_, rec, project.root))
            page, paging = _sp_page(rows, limit, offset)
            return base(name=project.name, entries=page,
                        **paging)
        if action == "entry":
            kinds = (fields["kind"],) if fields["kind"] \
                else _SP_KINDS
            found = [(k, project.entries[k][fields["entry"]])
                     for k in kinds
                     if fields["entry"] in project.entries[k]]
            if not found:
                return _sp_err("no such entry", kind="not_found",
                               action=action)
            if len(found) > 1:
                return _sp_err(
                    "entry name is ambiguous across kinds — "
                    "name the kind", action=action)
            k, rec = found[0]
            return base(name=project.name,
                        entry=_entry_row(k, fields["entry"],
                                         rec, project.root))
        if action == "validate":
            problems = []
            for problem in project.validate():
                # Organ problems name entry files; scrub any
                # absolute path tail before it reaches a reply.
                text = problem
                if ": /" in text:
                    text = text.split(": /", 1)[0] + \
                        ": file missing"
                problems.append(text)
            page, paging = _sp_page(
                [{"problem": p} for p in problems], limit, offset)
            return base(name=project.name,
                        valid=not problems, problems=page,
                        **paging)
        if action == "config":
            return base(name=project.name,
                        config=project.config.to_dict())
        if action == "open_scene":
            loaded = project.open_scene(fields["scene"])
            return base(name=project.name, scene=fields["scene"],
                        title=loaded.title,
                        nodes=len(loaded.nodes),
                        tracks=len(loaded.tracks))
        if action in ("add_scene", "add_take", "add_rig",
                      "add_asset"):
            copy = True if fields["copy"] is None \
                else fields["copy"]
            if action == "add_scene":
                receipt = project.add_scene(
                    entry_name(), fields["path"], copy=copy)
            elif action == "add_take":
                receipt = project.add_take(
                    entry_name(), fields["path"], copy=copy)
            elif action == "add_rig":
                receipt = project.add_rig(
                    entry_name(), fields["path"], copy=copy)
            else:
                receipt = project.add_asset(
                    entry_name(), fields["path"],
                    kind=fields["asset_kind"], copy=copy)
            try:
                project.save()
            except BaseException:
                # The entry is recorded in memory only until the
                # manifest lands; a failed save un-records it so
                # memory never claims what disk does not hold.
                kind_key = {"add_scene": "scenes",
                            "add_take": "takes",
                            "add_rig": "rigs",
                            "add_asset": "assets"}[action]
                project.entries[kind_key].pop(
                    receipt["entry"], None)
                raise
            receipt = dict(receipt)
            receipt["file"] = Path(
                str(receipt.pop("path", ""))).name
            return base(name=project.name, receipt=receipt)
        if action == "remove":
            receipt = project.remove(
                fields["kind"], fields["entry"],
                delete_file=bool(fields["delete_file"]))
            project.save()
            receipt = dict(receipt)
            deleted = receipt.pop("deleted_file", None)
            receipt["deleted_file"] = (
                Path(deleted).name if deleted else None)
            return base(name=project.name, receipt=receipt)
        if action == "set_default":
            receipt = project.set_default_scene(fields["scene"])
            project.save()
            receipt = dict(receipt)
            receipt["file"] = Path(
                str(receipt.pop("path", ""))).name
            return base(name=project.name, receipt=receipt)
        if action == "export":
            receipt = project.export_bundle(fields["output"])
            receipt = dict(receipt)
            receipt["bundle_dir"] = Path(
                str(receipt.pop("out", ""))).name
            return base(name=project.name, receipt=receipt)
        if action == "bind_show":
            from .mocap import _STORE

            status = project.bind_show(
                fields["show"] or project.name, _STORE,
                take=fields["take"])
            status = dict(status)
            take_path = status.pop("project_take_path", "")
            status["project_take_file"] = Path(
                str(take_path)).name if take_path else ""
            return base(name=project.name, show=status)
        if action == "drop":
            receipt = drop_project(project.name)
            return base(dropped=receipt["dropped"])
        if action == "save":
            project.save()
            return base(name=project.name, saved=True,
                        project=_scrub_status(project.status()))
    except ProjectError as exc:
        return _project_error(exc, action)
    except FileNotFoundError:
        return _sp_err("a scene-project organ file is missing",
                       kind="not_found", action=action)
    except PermissionError:
        return _sp_err("scene project is not accessible",
                       kind="unavailable", action=action)
    except OSError:
        return _sp_err("scene project file operation failed",
                       kind="unavailable", action=action)
    except Exception as exc:  # noqa: BLE001 — honest report
        return _sp_err(
            f"scene_project failed: {type(exc).__name__}",
            kind="upstream", action=action)
    return _sp_err("unknown scene_project action", action=action)


def format_scene_project_query(out: dict[str, Any]) -> str:
    """Plain-words reply for chat/CLI surfaces."""
    if not isinstance(out, dict):
        return "scene project: no result"
    if not out.get("ok"):
        return f"scene project: {out.get('error') or 'failed'}"
    action = out.get("action", "")
    if action == "status":
        names = ", ".join(out.get("projects", [])) or "none"
        return (f"scene projects: {out.get('loaded', 0)} loaded "
                f"({names}); {out.get('scenes', 0)} scenes, "
                f"{out.get('takes', 0)} takes, "
                f"{out.get('rigs', 0)} rigs, "
                f"{out.get('assets', 0)} assets")
    if action == "home":
        return f"scene project home: {out.get('home')}"
    if action == "actions":
        names = ", ".join(r["name"] for r in out.get("catalogue", []))
        return (f"scene project actions ({out.get('count', 0)} of "
                f"{out.get('total', 0)}): {names}")
    if action in ("kinds", "modules", "plugins"):
        rows = out.get(action, [])
        key = "kind" if action == "kinds" else "name"
        return (f"scene project {action}: "
                + ", ".join(str(r.get(key, "")) for r in rows))
    if action == "asset_kinds":
        return ("scene project asset kinds: " + ", ".join(
            f"{r['suffix']}={r['asset_kind']}"
            for r in out.get("asset_kinds", [])))
    if action == "projects":
        if not out.get("projects"):
            return "scene projects: none loaded"
        lines = [f"  {r['name']}: {len(r['scenes'])} scenes, "
                 f"{len(r['takes'])} takes, {len(r['rigs'])} "
                 f"rigs, default {r['default_scene'] or 'none'}"
                 for r in out["projects"]]
        return "scene projects:\n" + "\n".join(lines)
    if action in ("project", "create", "open", "import_uproject",
                  "save"):
        proj = out.get("project") or {}
        verb = {"create": "created", "open": "opened",
                "import_uproject": "imported",
                "save": "saved"}.get(action, "")
        return (f"project {proj.get('name')}"
                + (f" {verb}" if verb else "")
                + f": {len(proj.get('scenes', []))} scenes, "
                  f"{len(proj.get('takes', []))} takes, "
                  f"{len(proj.get('rigs', []))} rigs, "
                  f"{len(proj.get('assets', []))} assets, "
                  f"default {proj.get('default_scene') or 'none'}")
    if action == "entries":
        rows = out.get("entries", [])
        if not rows:
            return f"project {out.get('name')}: no entries match"
        return (f"project {out.get('name')} entries "
                f"({out.get('count', 0)} of {out.get('total', 0)}):\n"
                + "\n".join(
                    f"  {r['kind'][:-1]} {r['entry']} "
                    f"({r['stored']}, {r['file']})"
                    for r in rows))
    if action == "entry":
        row = out.get("entry") or {}
        return (f"{row.get('kind', '')[:-1]} {row.get('entry')}: "
                f"{row.get('stored')} {row.get('file')}, "
                f"{'present' if row.get('exists') else 'missing'}")
    if action == "validate":
        if out.get("valid"):
            return f"project {out.get('name')} is whole"
        return (f"project {out.get('name')} problems:\n"
                + "\n".join(f"  {r['problem']}"
                            for r in out.get("problems", [])))
    if action == "config":
        render = (out.get("config") or {}).get("render", {})
        return (f"project {out.get('name')} config: "
                f"{render.get('width')}x{render.get('height')} "
                f"at {render.get('fps')}fps")
    if action == "open_scene":
        return (f"scene {out.get('scene')} "
                f"({out.get('title')}): {out.get('nodes')} "
                f"nodes, {out.get('tracks')} tracks")
    if action in ("add_scene", "add_take", "add_rig", "add_asset"):
        receipt = out.get("receipt") or {}
        return (f"project {out.get('name')}: added "
                f"{receipt.get('kind')} {receipt.get('entry')} "
                f"({receipt.get('stored')})")
    if action == "remove":
        receipt = out.get("receipt") or {}
        return (f"project {out.get('name')}: removed "
                f"{receipt.get('kind')} {receipt.get('removed')}")
    if action == "set_default":
        receipt = out.get("receipt") or {}
        return (f"project {out.get('name')}: default scene "
                f"{receipt.get('default_scene')}")
    if action == "export":
        receipt = out.get("receipt") or {}
        return (f"project {out.get('name')} exported: "
                f"{receipt.get('files')} files in "
                f"{receipt.get('bundle_dir')}")
    if action == "bind_show":
        show = out.get("show") or {}
        return (f"show bound to project {out.get('name')} "
                f"take {show.get('project_take')}")
    if action == "drop":
        return f"project {out.get('dropped')} dropped"
    return "scene project: ok"


def register(registry: Any) -> None:
    """Attach the ``scene_project`` tool to a registry."""
    context = registry.context

    @registry.register(
        "scene_project",
        description=(
            "A Devon scene project — one directory tying scenes, "
            "takes, rigs and assets together (StreamTwo UE project "
            "shape, pattern only). A project is a sealed manifest "
            "(<name>.dvproject: modules, plugins, targets, the "
            "content index) plus Config/DefaultProject.ini plus "
            "Content/Scenes|Takes|Rigs|Assets. Actions: "
            "create=<scaffold a project, node=<name>, "
            "params=<{root, description, category}>>; "
            "list=<loaded projects>; status=<one project, "
            "node=<name>>; open=<open a .dvproject file or "
            "directory, sources=[path]>; validate=<every problem "
            "with the project on disk, node=<name>>; "
            "add_scene=<validate and add a Scene3D file, "
            "node=<name>, sources=[path], params=<{copy}>>; "
            "add_take=<validate and add a BVH/JSON take, "
            "node=<name>, sources=[path], params=<{copy}>>; "
            "add_rig=<validate and add a rig definition, "
            "node=<name>, sources=[path], params=<{copy}>>; "
            "add_asset=<record a file as an asset, node=<name>, "
            "sources=[path], params=<{kind, copy}>>; "
            "remove=<drop an entry, node=<name>, params=<{kind, "
            "entry, delete_file}>>; set_default=<name the default "
            "scene, node=<name>, params=<{scene}>>; open_scene=<"
            "load a scene entry as a Scene3D, node=<name>, "
            "params=<{scene}>>; take_path=<a take entry's path, "
            "node=<name>, params=<{take}>>; export=<copy the whole "
            "project as a sealed bundle, node=<name>, output=<dir>>; "
            "bind_show=<load a show over the project's default "
            "take, node=<name>, params=<{show, take}>>; "
            "import_uproject=<import a real UE .uproject, "
            "sources=[path.uproject], params=<{root}>>; drop=<"
            "forget a loaded project, node=<name>>. action=<"
            "create|list|status|open|validate|add_scene|add_take|"
            "add_rig|add_asset|remove|set_default|open_scene|"
            "take_path|export|bind_show|import_uproject|drop>; "
            "sources=<list of paths>; output=<path to write>."
        ),
        capability=Capability.FS_WRITE,
    )
    def scene_project_tool(action: str = "status",
                           sources: list[str] | None = None,
                           output: str = "", kind: str = "",
                           node: str = "", value: Any = None,
                           command: str = "",
                           params: dict | None = None,
                           title: str = "",
                           ) -> dict[str, Any]:
        # Legacy shapes over the same query. Garbage refuses by
        # name: a bare-string sources is never char-split, extra
        # sources/params never silently dropped, "false" is not
        # a boolean.
        if not isinstance(action, str) or not action.strip():
            raise ValueError("action must be a non-blank string")
        act = action.strip().lower().replace("-", "_")
        legacy_actions = (
            "create", "list", "status", "open", "validate",
            "add_scene", "add_take", "add_rig", "add_asset",
            "remove", "set_default", "open_scene", "take_path",
            "export", "bind_show", "import_uproject", "drop")
        if act not in legacy_actions:
            raise ValueError(
                f"unknown scene_project action {act!r}; use one "
                f"of {', '.join(legacy_actions)}")
        if params is not None and not isinstance(params, dict):
            raise ValueError("params must be an object")
        args = dict(params or {})
        if sources is not None and (
                not isinstance(sources, (list, tuple))
                or not all(isinstance(s, (str, os.PathLike))
                           and str(s).strip() for s in sources)):
            raise ValueError(
                "sources must be a list of non-blank file paths")
        source_list = [os.fspath(s).strip()
                       for s in (sources or [])]
        if len(source_list) > 1:
            raise ValueError(
                "scene_project takes exactly one source path")
        for fname, fvalue in (("output", output), ("kind", kind),
                              ("node", node),
                              ("command", command),
                              ("title", title)):
            if fvalue is not None and not isinstance(fvalue, str):
                raise ValueError(f"{fname} must be a string")
        if value is not None:
            raise ValueError(
                "value does not belong to scene_project")
        if command:
            raise ValueError(
                "command does not belong to scene_project")
        allowed_params = {
            "create": {"root", "description", "category"},
            "open": set(), "list": set(), "status": set(),
            "validate": set(), "drop": set(),
            "add_scene": {"entry", "copy"},
            "add_take": {"entry", "copy"},
            "add_rig": {"entry", "copy"},
            "add_asset": {"entry", "copy", "kind"},
            "remove": {"kind", "entry", "delete_file"},
            "set_default": {"scene"},
            "open_scene": {"scene"},
            "take_path": {"take"},
            "export": set(),
            "bind_show": {"show", "take"},
            "import_uproject": {"root"},
        }[act]
        unknown = sorted(set(args) - allowed_params)
        if unknown:
            raise ValueError(
                f"unknown params for scene_project {act}: "
                f"{', '.join(unknown)}")
        name = (node or "").strip() or "default"
        query_kwargs: dict[str, Any] = {"context": context,
                                        "limit": 100000}
        if act == "list":
            out = scene_project_query("projects", **query_kwargs)
            if not out["ok"]:
                raise ValueError(out["error"])
            return {"projects": [
                _legacy_status(r) for r in out["projects"]]}
        if act == "take_path":
            take = args.get("take")
            if not isinstance(take, str) or not take.strip():
                raise ValueError("take_path needs params={take}")
            out = scene_project_query(
                "entry", name=name, kind="takes",
                entry=take.strip(), **query_kwargs)
            if not out["ok"]:
                raise ValueError(out["error"])
            from ..media.project import get_project

            project = get_project(name)
            return {"project": name, "take": take.strip(),
                    "path": str(project.take_path(take.strip()))}
        mapping = {"status": "project"}
        query_action = mapping.get(act, act)
        if act == "create":
            query_kwargs.update(
                name=name, root=args.get("root"),
                description=args.get("description") or title or "",
                category=args.get("category") or "")
        elif act in ("open", "import_uproject"):
            if not source_list:
                raise ValueError(
                    f"{act} needs sources=[path]")
            query_kwargs.update(path=source_list[0],
                                root=args.get("root"))
        elif act in ("add_scene", "add_take", "add_rig",
                     "add_asset"):
            if not source_list:
                raise ValueError(f"{act} needs sources=[path]")
            query_kwargs.update(
                name=name, path=source_list[0],
                entry=args.get("entry") or "",
                copy=args.get("copy"),
                asset_kind=(args.get("kind") or kind or "")
                if act == "add_asset" else "")
        elif act == "remove":
            query_kwargs.update(
                name=name, kind=args.get("kind") or kind or "",
                entry=args.get("entry") or "",
                delete_file=args.get("delete_file"))
        elif act in ("set_default", "open_scene"):
            query_kwargs.update(name=name,
                                scene=args.get("scene") or "")
        elif act == "export":
            query_kwargs.update(name=name,
                                output=output or None)
        elif act == "bind_show":
            query_kwargs.update(name=name,
                                show=args.get("show") or "",
                                take=args.get("take") or "")
        else:
            query_kwargs.update(name=name)
        out = scene_project_query(query_action, **query_kwargs)
        if not out["ok"]:
            raise ValueError(out["error"])
        if act == "create":
            return dict(_legacy_status(out["project"]),
                        created=True)
        if act == "open":
            return _legacy_status(out["project"])
        if act == "import_uproject":
            return dict(_legacy_status(out["project"]),
                        import_receipt=out["import_receipt"])
        if act == "status":
            return _legacy_status(out["project"])
        if act == "validate":
            return {"project": out["name"], "valid": out["valid"],
                    "problems": [r["problem"]
                                 for r in out["problems"]]}
        if act in ("add_scene", "add_take", "add_rig",
                   "add_asset", "remove", "set_default"):
            receipt = dict(out["receipt"])
            file_name = receipt.pop("file", None)
            if act == "remove":
                deleted = receipt.pop("deleted_file", None)
                receipt["deleted_file"] = deleted
            elif file_name is not None:
                receipt["path"] = file_name
            return dict(receipt, project=out["name"])
        if act == "open_scene":
            return {"project": out["name"], "scene": out["scene"],
                    "title": out["title"], "nodes": out["nodes"],
                    "tracks": out["tracks"]}
        if act == "export":
            receipt = dict(out["receipt"])
            receipt["out"] = receipt.pop("bundle_dir", "")
            return receipt
        if act == "bind_show":
            return out["show"]
        if act == "drop":
            return {"dropped": out["dropped"]}
        raise ValueError(f"unhandled scene_project action {act!r}")


def _legacy_status(row: dict[str, Any]) -> dict[str, Any]:
    """Legacy status shape: root_name back under its old key is
    still not a path — the brain tool no longer echoes the
    filesystem root either (wave 219 path-echo fix)."""
    out = dict(row)
    out["root"] = out.pop("root_name", "")
    return out
