"""Animato Studio tool — spark → build → share, one call.

``animato_spark``: an idea in, a finished video out — rendered through
the shorts factory (brain script, Edge TTS voiceover, generated stills
or stock, beat-synced edit, captions, music bed) inside a persistent
StudioProject, then posted straight to YouTube when asked or handed
back as the exported file. Every rung reports honestly in the returned
dict; a failed publish is reported, never faked, and the video is
still returned.

``animato_autopost``: the scheduled mission (port step 2) — the
studio's projects run their own schedules and post themselves.
action=run sweeps due projects (one episode each, YouTube publish,
every run journaled); action=start/stop flips the mission switch;
action=status reports the switch, per-project slots and recent runs.

Wave 188 composes the studio + autopost + templates organs into one
validated query surface — ``animato_query`` +
``format_animato_query`` — for endpoint / brain / plain-words parity
with the ``/animato`` chat command and ``nm animato``. No second
store: projects/episodes/queue/cast read the StudioStore exactly,
templates read the genre registry, autopost reads the mission
journal, and every write goes through the same runner/store the
chat and CLI drive (one root resolution — ``$NM_ANIMATO_ROOT``, then
``$NM_HOME/animato-studio``, honouring a legacy
``~/workspace/devon/.studio`` that already holds projects). Reads
are paged and create nothing on a fresh home; writes are POST-only
so an idea, a face-reference path or an export dest never rides a
query string. A failed render/publish is reported, never faked.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..media.contentops.autopost import (
    AutopostStore,
    autopost_status,
    parse_schedule,
    run_autopost,
)
from ..media.contentops.studio import (
    CastMember,
    StudioRunner,
    default_studio_root,
    slugify,
)
from ..media.contentops.templates import (
    apply_template,
    get_template,
    list_templates,
)

__all__ = [
    "ANIMATO_QUERY_ACTIONS",
    "animato_autopost",
    "animato_is_write",
    "animato_query",
    "animato_spark",
    "format_animato_query",
    "register",
]

ANIMATO_QUERY_ACTIONS = (
    "status", "home", "actions", "projects", "project", "episodes",
    "queue", "cast", "templates", "template", "autopost_status",
    "autopost_recent",
    "create", "queue_topic", "add_cast", "spark", "post", "export",
    "apply_template", "autopost_start", "autopost_stop",
    "autopost_run")
_ANIMATO_ALIASES = {
    "list": "projects", "show": "project", "new": "create",
    "queue_add": "queue_topic", "cast_add": "add_cast",
    "template_apply": "apply_template", "autopost": "autopost_status",
    "recent": "autopost_recent", "publish_episode": "post",
    "export_project": "export", "export_episode": "export",
}
_ANIMATO_WRITE_ACTIONS = frozenset((
    "create", "queue_topic", "add_cast", "spark", "post", "export",
    "apply_template", "autopost_start", "autopost_stop",
    "autopost_run"))
_ANIMATO_PUBLISH = ("", "youtube")
_ANIMATO_EPISODE_STATUSES = (
    "queued", "rendering", "ready", "posted", "failed")
_SLUG_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_ANIMATO_SOURCE = (
    "Devon Animato Studio organ (persistent StudioProject manifests "
    "+ the shorts-factory render pipeline + the YouTube publisher "
    "+ the autopost mission journal + the series-template genres; "
    "every rung — plan, preflight, render, publish — is named "
    "honestly, a failed publish still hands back the video file, "
    "and an unknown project/episode/template is refused, never "
    "invented)")


def animato_is_write(action: Any) -> bool:
    """True when the action writes/renders/posts (POST-only)."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _ANIMATO_ALIASES.get(act, act) in _ANIMATO_WRITE_ACTIONS


def _an_err(message: str, kind: str = "bad_input",
            action: str = "") -> dict[str, Any]:
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "reply": message,
            "source": _ANIMATO_SOURCE}


def _an_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _project_row(proj: Any) -> dict[str, Any]:
    return {
        "slug": proj.slug, "name": proj.name, "niche": proj.niche,
        "style": proj.style, "voice": proj.voice,
        "footage": proj.footage, "music": proj.music,
        "channel": proj.channel, "schedule": proj.schedule,
        "cast": len(proj.cast) if isinstance(proj.cast, list) else 0,
        "queued_topics": len(proj.topic_queue)
        if isinstance(proj.topic_queue, list) else 0,
        "episodes": len(proj.episodes)
        if isinstance(proj.episodes, list) else 0,
        "created_at": proj.created_at, "updated_at": proj.updated_at,
    }


def animato_query(action: str = "status", *, project: str = "",
                  name: str = "", idea: str = "", topic: str = "",
                  query: str = "", niche: str = "", style: str = "",
                  voice: str = "", music: str = "", channel: str = "",
                  schedule: str = "", footage: str = "",
                  cast_name: str = "", face_ref: str = "",
                  character_id: str = "", episode: str = "",
                  publish: str = "", private: Any = False,
                  force: Any = False, dest: str = "", genre: str = "",
                  seed: str = "", count: Any = 1,
                  sweep_limit: Any = 5,
                  episode_status: str = "", limit: Any = 20,
                  offset: Any = 0, home: Any = None, root: Any = None,
                  runner: Any = None,
                  autopost_store: Any = None) -> dict[str, Any]:
    """Compose the Animato studio/autopost/templates organs exactly.

    All validation (unknown action, publish/episode-status enums,
    bool or non-int paging/count, non-bool private/force,
    non-string fields, a slug that would escape the studio root, a
    missing name/project/topic/cast-name/idea/episode/genre/seed
    for the action that needs it, an unparseable schedule, an
    unknown template genre or a bad seed/count) runs before any
    store/render/publish touch — in particular style/voice are
    never mutated onto a project before the publish target is
    validated. Unknown project/episode/template is not_found, a
    duplicate project or a not-ready episode is refused, a missing
    publisher wire is unavailable, and a failed render/publish is
    upstream — never a faked episode. ``runner``/``autopost_store``
    are injectable legs (tests drive fakes; no network, render or
    publish happens through them). ``home`` is an NM_HOME-style
    home (studio under ``<home>/animato-studio``); ``root`` is the
    studio root itself; neither given resolves the one shared root
    every surface uses.
    """
    if action is not None and not isinstance(action, str):
        return _an_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _ANIMATO_ALIASES.get(raw, raw)
    if action not in ANIMATO_QUERY_ACTIONS:
        return _an_err(
            f"unknown action {action!r} — one of "
            f"{', '.join(ANIMATO_QUERY_ACTIONS)}; I can spark an "
            "idea into a finished video, run a series project with "
            "its cast and queue, or run the autopost mission",
            action=action)
    for label, value in (("limit", limit), ("offset", offset),
                         ("count", count),
                         ("sweep_limit", sweep_limit)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _an_err(f"{label} must be an integer",
                           action=action)
    if limit < 1 or offset < 0 or count < 1 or sweep_limit < 1:
        return _an_err(
            "limit, count and sweep_limit must be >= 1 and "
            "offset >= 0", action=action)
    for label, value in (("private", private), ("force", force)):
        if not isinstance(value, bool):
            return _an_err(f"{label} must be true or false",
                           action=action)
    string_fields = (
        ("project", project), ("name", name), ("idea", idea),
        ("topic", topic), ("query", query), ("niche", niche),
        ("style", style), ("voice", voice), ("music", music),
        ("channel", channel), ("schedule", schedule),
        ("footage", footage), ("cast_name", cast_name),
        ("face_ref", face_ref), ("character_id", character_id),
        ("episode", episode), ("publish", publish), ("dest", dest),
        ("genre", genre), ("seed", seed),
        ("episode_status", episode_status))
    for label, value in string_fields:
        if value is not None and not isinstance(value, str):
            return _an_err(f"{label} must be a string", action=action)
    for label, value in (("home", home), ("root", root)):
        if value is not None and not isinstance(value, (str, Path)):
            return _an_err(f"{label} must be a string", action=action)
    if runner is not None and not hasattr(
            getattr(runner, "store", None), "list"):
        return _an_err("runner must be a StudioRunner", action=action)
    if autopost_store is not None and not hasattr(
            autopost_store, "set_enabled"):
        return _an_err("autopost_store must be an AutopostStore",
                       action=action)
    project = (project or "").strip()
    name = (name or "").strip()
    idea = (idea or "").strip()
    topic = (topic or "").strip()
    query = (query or "").strip()
    niche = (niche or "").strip()
    style = (style or "").strip()
    voice = (voice or "").strip()
    music = (music or "").strip()
    channel = (channel or "").strip()
    schedule = (schedule or "").strip()
    footage = (footage or "").strip()
    cast_name = (cast_name or "").strip()
    face_ref = (face_ref or "").strip()
    character_id = (character_id or "").strip()
    episode = (episode or "").strip()
    publish = (publish or "").strip().lower()
    dest = (dest or "").strip()
    genre = (genre or "").strip().lower()
    seed = (seed or "").strip()
    episode_status = (episode_status or "").strip().lower()
    if publish not in _ANIMATO_PUBLISH:
        return _an_err(
            f"publish must be 'youtube' or empty (export the file), "
            f"not {publish!r}", action=action)
    if episode_status and episode_status not in _ANIMATO_EPISODE_STATUSES:
        return _an_err(
            f"episode_status must be one of "
            f"{', '.join(_ANIMATO_EPISODE_STATUSES)}, "
            f"not {episode_status!r}", action=action)
    if project and not _SLUG_RE.match(project):
        return _an_err(
            f"project {project!r} is not a studio project slug",
            action=action)
    needs_project = ("project", "queue_topic", "add_cast", "post",
                     "export", "apply_template")
    if action in needs_project and not project:
        return _an_err(f"{action} needs project=<slug>",
                       action=action)
    if action == "create" and not name:
        return _an_err("create needs name=<series name>",
                       action=action)
    if action == "queue_topic" and not topic:
        return _an_err("queue_topic needs topic=<episode idea>",
                       action=action)
    if action == "add_cast" and not cast_name:
        return _an_err("add_cast needs cast_name=<character name>",
                       action=action)
    if action == "spark" and not idea and not project:
        return _an_err(
            "spark needs idea=<the spark> (or project=<slug> to "
            "render its next queued topic)", action=action)
    if action == "post" and not episode:
        return _an_err("post needs episode=<episode id>",
                       action=action)
    if action in ("template", "apply_template") and not genre:
        return _an_err(f"{action} needs genre=<template id>",
                       action=action)
    if action == "apply_template" and not seed:
        return _an_err("apply_template needs seed=<story idea>",
                       action=action)
    if action in ("create", "spark") and schedule:
        try:
            parse_schedule(schedule)
        except ValueError as exc:
            return _an_err(str(exc), action=action)
    template = None
    if action in ("template", "apply_template"):
        try:
            template = get_template(genre)
        except ValueError as exc:
            return _an_err(str(exc), kind="not_found", action=action)
        if seed:
            try:
                template.topics(seed, count)
            except ValueError as exc:
                return _an_err(str(exc), action=action)
    if action == "add_cast" and face_ref \
            and not Path(face_ref).expanduser().is_file():
        return _an_err(
            f"no face reference image at {face_ref!r}",
            kind="not_found", action=action)

    # ── resolve the one shared store (creates nothing) ──────────
    if runner is not None:
        studio_root = Path(runner.store.root)
    elif root and str(root).strip():
        studio_root = Path(root).expanduser()
        runner = StudioRunner(studio_root)
    elif home and str(home).strip():
        studio_root = Path(home).expanduser() / "animato-studio"
        runner = StudioRunner(studio_root)
    else:
        studio_root = default_studio_root()
        runner = StudioRunner(studio_root)
    store = runner.store
    mission = autopost_store or AutopostStore(studio_root)
    store_present = (studio_root / "projects").is_dir()
    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(ANIMATO_QUERY_ACTIONS),
        "post_only": [a for a in ANIMATO_QUERY_ACTIONS
                      if animato_is_write(a)],
        "studio_root": str(studio_root),
        "store_present": store_present,
        "source": _ANIMATO_SOURCE}

    def load_project(slug: str):
        """(project, error-dict) — corrupt manifest is upstream."""
        try:
            return store.load(slug), None
        except FileNotFoundError:
            return None, _an_err(
                f"unknown studio project {slug!r} — create it "
                "first (/animato new)", kind="not_found",
                action=action)
        except (ValueError, TypeError, OSError) as exc:
            return None, _an_err(
                f"studio project {slug!r} manifest is unreadable: "
                f"{exc}", kind="upstream", action=action)

    try:
        if action in ("status", "home", "actions"):
            rows = [{"name": a, "write": animato_is_write(a)}
                    for a in ANIMATO_QUERY_ACTIONS]
            if query:
                rows = [r for r in rows if query.lower() in r["name"]]
            page, meta = _an_page(rows, limit, offset)
            projects = store.list()
            manifests = (len(list((studio_root / "projects").glob(
                "*/manifest.json"))) if store_present else 0)
            return {**base, "catalogue": page, **meta,
                    "projects": len(projects),
                    "episodes": sum(
                        len(p.episodes) for p in projects
                        if isinstance(p.episodes, list)),
                    "queued_topics": sum(
                        len(p.topic_queue) for p in projects
                        if isinstance(p.topic_queue, list)),
                    "corrupt_projects": max(
                        0, manifests - len(projects)),
                    "autopost_enabled": bool(mission.enabled),
                    "templates": [t.id for t in list_templates()],
                    "publish_targets": list(_ANIMATO_PUBLISH[1:]),
                    "episode_statuses":
                        list(_ANIMATO_EPISODE_STATUSES),
                    "note": ("spark takes idea=<spark> and renders "
                             "one episode; projects/project/"
                             "episodes/queue/cast page the studio; "
                             "templates/template show the series "
                             "genres; create/queue_topic/add_cast/"
                             "spark/post/export/apply_template/"
                             "autopost_start/autopost_stop/"
                             "autopost_run are POST-only"
                             + ("" if store_present else
                                "; no studio yet — reads create "
                                "nothing, the first create/spark "
                                "lands it")),
                    "reply": "Animato actions: " + ", ".join(
                        r["name"] + (" (POST-only)" if r["write"]
                                     else "") for r in page)}
        if action == "projects":
            rows = [_project_row(p) for p in store.list()]
            if query:
                needle = query.lower()
                rows = [r for r in rows if needle in " ".join(
                    str(r[k]) for k in
                    ("slug", "name", "niche", "channel")).lower()]
            if niche:
                rows = [r for r in rows if r["niche"] == niche]
            page, meta = _an_page(rows, limit, offset)
            lines = [f"Studio projects ({meta['total']}):"] + [
                f"• {r['slug']} ({r['niche']}) — {r['episodes']} "
                f"episode(s), {r['queued_topics']} queued"
                for r in page] or ["no studio projects yet — "
                                   "/animato new <name> to start one"]
            return {**base, "projects": page, **meta,
                    "reply": "\n".join(lines)}
        if action == "project":
            proj, err = load_project(project)
            if err:
                return err
            row = _project_row(proj)
            return {**base, "project": row, "count": 1, "total": 1,
                    "has_more": False,
                    "reply": (f"{row['slug']} — {row['name']} "
                              f"({row['niche']}, voice {row['voice']}, "
                              f"schedule {row['schedule'] or '(not set)'}): "
                              f"{row['episodes']} episode(s), "
                              f"{row['queued_topics']} queued, "
                              f"{row['cast']} cast")}
        if action in ("episodes", "queue", "cast"):
            if project:
                proj, err = load_project(project)
                if err:
                    return err
                projects = [proj]
            else:
                projects = store.list()
            rows: list[dict[str, Any]] = []
            for proj in projects:
                if action == "episodes":
                    for ep in proj.episodes or []:
                        if episode_status \
                                and ep.status != episode_status:
                            continue
                        rows.append({
                            "project": proj.slug, "id": ep.id,
                            "topic": ep.topic, "status": ep.status,
                            "job_id": ep.job_id, "run_id": ep.run_id,
                            "video_path": ep.video_path,
                            "published": dict(ep.published or {}),
                            "error": ep.error,
                            "created_at": ep.created_at})
                elif action == "queue":
                    for i, queued in enumerate(
                            proj.topic_queue or [], 1):
                        rows.append({"project": proj.slug,
                                     "position": i, "topic": queued})
                else:
                    for member in proj.cast or []:
                        rows.append({
                            "project": proj.slug,
                            "name": member.name,
                            "voice": member.voice,
                            "face_ref": member.face_ref,
                            "has_face_ref": bool(member.face_ref),
                            "character_id": member.character_id})
            if query:
                needle = query.lower()
                rows = [r for r in rows if needle in " ".join(
                    str(v) for v in r.values()).lower()]
            page, meta = _an_page(rows, limit, offset)
            label = {"episodes": "Episodes", "queue": "Queued topics",
                     "cast": "Cast"}[action]
            lines = [f"{label} ({meta['total']}):"]
            for r in page:
                if action == "episodes":
                    lines.append(
                        f"• {r['project']} {r['id']} {r['status']} — "
                        f"{r['topic']}")
                elif action == "queue":
                    lines.append(
                        f"• {r['project']} #{r['position']} — "
                        f"{r['topic']}")
                else:
                    lines.append(
                        f"• {r['project']} — {r['name']} "
                        f"(voice {r['voice']}"
                        f"{', face locked' if r['has_face_ref'] else ''})")
            return {**base, action: page, **meta,
                    "reply": "\n".join(lines)}
        if action == "templates":
            rows = [t.to_dict() for t in list_templates()]
            if query:
                needle = query.lower()
                rows = [r for r in rows if needle in " ".join(
                    str(r[k]) for k in
                    ("id", "name", "niche", "description")).lower()]
            page, meta = _an_page(rows, limit, offset)
            lines = [f"Series templates ({meta['total']}):"] + [
                f"• {r['id']} — {r['name']} ({r['niche']}): "
                f"{r['description']}" for r in page]
            return {**base, "templates": page, **meta,
                    "reply": "\n".join(lines)}
        if action == "template":
            assert template is not None
            row = template.to_dict()
            preview = template.topics(seed, count) if seed else []
            return {**base, "template": row, "topics": preview,
                    "count": 1, "total": 1, "has_more": False,
                    "reply": (f"{row['id']} — {row['name']} "
                              f"({row['niche']}, style {row['style']}, "
                              f"music {row['music'] or 'ambient'}): "
                              f"{row['description']}")}
        if action == "autopost_status":
            status = autopost_status(runner=runner, store=mission)
            rows = status["projects"]
            if project:
                rows = [r for r in rows if r["project"] == project]
                if not rows:
                    return _an_err(
                        f"unknown studio project {project!r}",
                        kind="not_found", action=action)
            if query:
                needle = query.lower()
                rows = [r for r in rows if needle in " ".join(
                    str(v) for v in r.values()).lower()]
            page, meta = _an_page(rows, limit, offset)
            recent = status["recent"]
            lines = [f"Autopost {'on' if status['enabled'] else 'off'} "
                     f"— {meta['total']} project(s):"] + [
                f"• {r['project']} ({r['schedule']}) — "
                f"{r['queued_topics']} queued"
                f"{', DUE' if r['due'] else ''}" for r in page]
            return {**base, "enabled": status["enabled"],
                    "projects": page, "recent": recent, **meta,
                    "reply": "\n".join(lines)}
        if action == "autopost_recent":
            rows = [dict(r) for r in reversed(mission.runs)]
            if project:
                rows = [r for r in rows
                        if str(r.get("project") or "") == project]
            if query:
                needle = query.lower()
                rows = [r for r in rows if needle in " ".join(
                    str(v) for v in r.values()).lower()]
            page, meta = _an_page(rows, limit, offset)
            lines = [f"Autopost runs ({meta['total']}):"] + [
                f"• {r.get('at', '')} {r.get('project', '')} "
                f"{r.get('status', '')} — {r.get('topic', '')}"
                for r in page]
            return {**base, "recent": page, **meta,
                    "enabled": bool(mission.enabled),
                    "reply": "\n".join(lines)}
        if action == "create":
            try:
                proj = store.create(
                    name, niche=niche or "did_you_know", style=style,
                    voice=voice or "edge", music=music,
                    channel=channel, schedule=schedule,
                    footage=footage or "auto")
            except ValueError as exc:
                kind = ("refused" if "already exists" in str(exc)
                        else "bad_input")
                return _an_err(str(exc), kind=kind, action=action)
            row = _project_row(proj)
            return {**base, "project": row, "count": 1, "total": 1,
                    "has_more": False, "store_present": True,
                    "reply": (f"created studio project {row['slug']} "
                              f"({row['niche']} — {row['name']})")}
        if action == "queue_topic":
            try:
                proj = store.queue_topic(project, topic)
            except FileNotFoundError:
                return _an_err(
                    f"unknown studio project {project!r}",
                    kind="not_found", action=action)
            except ValueError as exc:
                return _an_err(str(exc), action=action)
            return {**base, "project": _project_row(proj),
                    "topic": topic,
                    "queued_topics": len(proj.topic_queue),
                    "count": 1, "total": 1, "has_more": False,
                    "reply": (f"queued in {proj.slug}: {topic} "
                              f"({len(proj.topic_queue)} queued)")}
        if action == "add_cast":
            try:
                proj = store.add_cast(project, CastMember(
                    name=cast_name, voice=voice or "edge",
                    face_ref=face_ref, character_id=character_id))
            except FileNotFoundError:
                return _an_err(
                    f"unknown studio project {project!r}",
                    kind="not_found", action=action)
            except (ValueError, TypeError) as exc:
                return _an_err(str(exc), action=action)
            member = next(c for c in proj.cast
                          if c.name == cast_name)
            row = {"project": proj.slug, "name": member.name,
                   "voice": member.voice, "face_ref": member.face_ref,
                   "has_face_ref": bool(member.face_ref),
                   "character_id": member.character_id}
            return {**base, "cast": [row], "member": row,
                    "project": _project_row(proj),
                    "count": 1, "total": 1, "has_more": False,
                    "reply": (f"cast {member.name} → {proj.slug} "
                              f"(voice {member.voice}"
                              f"{', face locked' if member.face_ref else ', no reference'})")}
        if action == "spark":
            if project:
                proj, err = load_project(project)
                if err:
                    return {**err, "project": project,
                            "episode_id": "", "job_id": "",
                            "run_id": "", "video_path": "",
                            "published": {}, "rungs": {},
                            "notes": [err["error"]]}
            else:
                slug = slugify(idea)
                try:
                    proj = store.load(slug)
                except FileNotFoundError:
                    proj = store.create(
                        idea, niche=niche or "did_you_know",
                        style=style, voice=voice or "edge",
                        music=music, channel=channel,
                        schedule=schedule, footage=footage or "auto")
                except (ValueError, TypeError, OSError) as exc:
                    return _an_err(
                        f"studio project {slug!r} manifest is "
                        f"unreadable: {exc}", kind="upstream",
                        action=action)
            changed = False
            if style and proj.style != style:
                proj.style = style
                changed = True
            if voice and proj.voice != voice:
                proj.voice = voice
                changed = True
            if changed:
                store.save(proj)
            result = runner.spark(proj, idea, publish=publish,
                                  private=private)
            if not isinstance(result, dict):
                return _an_err("spark returned no result",
                               kind="upstream", action=action)
            if not result.get("ok"):
                rungs = result.get("rungs") or {}
                notes = result.get("notes") or ["spark failed"]
                if "project" in rungs:
                    kind = "not_found"
                elif "spark" in rungs or "cast" in rungs:
                    kind = "refused"
                else:
                    kind = "upstream"
                return {**_an_err("; ".join(str(n) for n in notes),
                                  kind=kind, action=action),
                        **result, "ok": False, "error_kind": kind,
                        "source": _ANIMATO_SOURCE}
            return {**base, **result, "ok": True,
                    "count": 1, "total": 1, "has_more": False,
                    "store_present": True,
                    "reply": (f"episode {result.get('episode_id')} → "
                              f"{result.get('video_path')}"
                              + (f" — posted: {result['published']}"
                                 if result.get("published")
                                 else ""))}
        if action == "post":
            try:
                result = runner.publish_episode(
                    project, episode, private=private)
            except FileNotFoundError:
                return _an_err(
                    f"unknown studio project {project!r}",
                    kind="not_found", action=action)
            except KeyError as exc:
                message = str(exc).strip("'")
                kind = ("refused" if "ambiguous" in message
                        else "not_found")
                return _an_err(message, kind=kind, action=action)
            if not result.get("ok"):
                reason = str(result.get("reason")
                             or "publish failed")
                if "no YouTube publisher configured" in reason:
                    kind = "unavailable"
                elif "not ready" in reason \
                        or "no rendered video" in reason \
                        or "private must" in reason:
                    kind = "refused"
                else:
                    kind = "upstream"
                return {**_an_err(reason, kind=kind, action=action),
                        **result, "ok": False, "error_kind": kind,
                        "source": _ANIMATO_SOURCE}
            return {**base, **result, "ok": True,
                    "count": 1, "total": 1, "has_more": False,
                    "reply": (f"posted episode "
                              f"{result.get('episode_id')} → "
                              f"{result.get('video_id', '')}")}
        if action == "export":
            try:
                if episode:
                    result = runner.export_episode(project, episode)
                else:
                    result = runner.export_project(
                        project, dest=dest or None)
            except FileNotFoundError:
                return _an_err(
                    f"unknown studio project {project!r}",
                    kind="not_found", action=action)
            except KeyError as exc:
                message = str(exc).strip("'")
                kind = ("refused" if "ambiguous" in message
                        else "not_found")
                return _an_err(message, kind=kind, action=action)
            if not result.get("ok"):
                reason = str(result.get("reason") or "export failed")
                kind = ("upstream" if reason.startswith(
                    "could not write") else "refused")
                if "no studio project" in reason:
                    kind = "not_found"
                return {**_an_err(reason, kind=kind, action=action),
                        **result, "ok": False, "error_kind": kind,
                        "source": _ANIMATO_SOURCE}
            path = result.get("path", "")
            return {**base, **result, "ok": True,
                    "count": 1, "total": 1, "has_more": False,
                    "reply": f"exported {project} → {path}"}
        if action == "apply_template":
            try:
                result = apply_template(store, genre, project, seed,
                                        count=count)
            except FileNotFoundError:
                return _an_err(
                    f"unknown studio project {project!r}",
                    kind="not_found", action=action)
            except ValueError as exc:
                return _an_err(str(exc), action=action)
            return {**base, **result, "ok": True,
                    "count": len(result.get("topics") or []),
                    "total": len(result.get("topics") or []),
                    "has_more": False,
                    "reply": (f"applied {result['template']} to "
                              f"{result['project']} — queued "
                              f"{len(result['topics'])} topic(s): "
                              + "; ".join(result["topics"]))}
        if action in ("autopost_start", "autopost_stop"):
            enabled = mission.set_enabled(
                action == "autopost_start")
            return {**base, "enabled": enabled, "count": 1,
                    "total": 1, "has_more": False,
                    "store_present": True,
                    "reply": ("animato autopost started — due "
                              "projects post themselves"
                              if enabled else
                              "animato autopost stopped — the "
                              "schedule will not fire")}
        # autopost_run — sweep_limit caps the sweep itself (the
        # organ's own default of 5 attempted projects; not-due
        # projects consume no slot), limit/offset page outcomes.
        result = run_autopost(runner=runner, store=mission,
                              project=project, force=force,
                              limit=sweep_limit)
        if not result.get("ok"):
            return _an_err(
                str(result.get("reason") or "autopost run failed"),
                kind="not_found", action=action)
        outcomes = result.get("outcomes") or []
        page, meta = _an_page(outcomes, limit, offset)
        return {**base, **result, "ok": True, "outcomes": page,
                **meta,
                "reply": (f"autopost: ran {result.get('ran', 0)} "
                          f"project(s), {result.get('posted', 0)} "
                          f"posted, {result.get('failed', 0)} "
                          f"failed, {result.get('skipped', 0)} "
                          "skipped"
                          + (f" — {result['note']}"
                             if result.get("note") else ""))}
    except Exception as exc:  # noqa: BLE001 — named, not faked
        return _an_err(f"animato {action} failed: {exc}",
                       kind="upstream", action=action)


def format_animato_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not isinstance(out, dict) or not out.get("ok"):
        error = out.get("error") if isinstance(out, dict) else ""
        return f"Animato: {error or 'failed'}"
    lines: list[str] = []
    if out.get("reply"):
        lines.append(str(out["reply"]))
    if out.get("action") in ("status", "home", "actions"):
        lines.append(
            f"Studio: {out.get('projects')} project(s), "
            f"{out.get('episodes')} episode(s), "
            f"{out.get('queued_topics')} queued; autopost "
            f"{'on' if out.get('autopost_enabled') else 'off'}"
            + ("" if out.get("store_present")
               else " (no studio yet)") + ".")
        if out.get("note"):
            lines.append(str(out["note"]))
    if out.get("has_more"):
        lines.append("…more — ask for the next page.")
    lines.append(f"Provenance: {out.get('source')}")
    return "\n".join(lines)


def animato_spark(idea: str, project: str = "", style: str = "",
                  voice: str = "", publish: str = "") -> dict[str, Any]:
    """Run one Animato Studio episode from a spark.

    Args:
        idea: the spark — an idea in plain words (required).
        project: studio project slug ("" = ad-hoc project from the idea).
        style: edit style preset ("" = project default).
        voice: voice for the narration ("" = project default, "edge" =
            free Edge TTS first).
        publish: "" (export only — the file path is the result) or
            "youtube" (post straight to the channel; OAuth-configured
            only; a failed post is reported, never faked).
    Returns:
        {"ok", "project", "episode_id", "job_id", "run_id",
        "video_path", "published", "rungs", "notes"} — every rung
        named honestly (plan, preflight, render, publish).
    """
    # One composition (wave 188): the brain tool delegates to
    # animato_query exactly — an empty idea or a garbage publish
    # target is refused there before any project is created or
    # style/voice mutated, instead of silently exporting.
    out = animato_query("spark", idea=idea, project=project,
                        style=style, voice=voice, publish=publish)
    if not out.get("ok") and "episode_id" not in out:
        out = {**out, "project": project if isinstance(project, str)
               else "", "episode_id": "", "job_id": "", "run_id": "",
               "video_path": "", "published": {}, "rungs": {},
               "notes": [out.get("error") or "spark failed"]}
    return out


def animato_autopost(action: str = "status", project: str = "",
                     force: bool = False) -> dict[str, Any]:
    """Run or inspect the Animato auto-post mission.

    Args:
        action: run | status | start | stop. ``run`` sweeps the
            due projects (one episode each, posted to YouTube,
            every run journaled) — it does nothing while the
            mission is stopped, unless ``force`` is set (the manual
            run). ``start``/``stop`` flip the mission switch.
            ``status`` reports the switch, per-project slots and
            recent runs.
        project: narrow a run to one project slug ("" = all due).
        force: run even while stopped / even when the slot is not
            open (manual override; the durable job never forces).
    Returns:
        run → {"ok", "enabled", "ran", "posted", "failed",
        "skipped", "outcomes"}; status → {"ok", "enabled",
        "projects", "recent"}; start/stop → {"ok", "enabled"}.
    """
    # One composition (wave 188): delegate to animato_query — an
    # unknown action, a non-string action/project or a non-bool
    # force ("false" is truthy) is refused there before any store
    # touch. The brain surface keeps its full-list shapes via a
    # large page.
    if action is not None and not isinstance(action, str):
        return {"ok": False, "error": "action must be a string",
                "error_kind": "bad_input",
                "source": _ANIMATO_SOURCE}
    act = str(action or "status").strip().lower()
    mapped = {"status": "autopost_status", "start": "autopost_start",
              "stop": "autopost_stop", "run": "autopost_run"}.get(act)
    if mapped is None:
        return {"ok": False,
                "error": f"unknown action {act!r} "
                         "(run | status | start | stop)",
                "error_kind": "bad_input",
                "source": _ANIMATO_SOURCE}
    out = animato_query(mapped, project=project, force=force,
                        limit=100000)  # sweep_limit keeps organ default
    if not out.get("ok"):
        return out
    if act == "status":
        return {"ok": True, "enabled": out["enabled"],
                "projects": out["projects"], "recent": out["recent"],
                "source": _ANIMATO_SOURCE}
    if act in ("start", "stop"):
        return {"ok": True, "enabled": out["enabled"],
                "source": _ANIMATO_SOURCE}
    return {"ok": True, "enabled": out["enabled"],
            "ran": out["ran"], "posted": out["posted"],
            "failed": out["failed"], "skipped": out["skipped"],
            "outcomes": out["outcomes"], "source": _ANIMATO_SOURCE}


def register(registry: Any) -> None:
    """Register the Animato Studio tools."""
    registry.register(
        "animato_spark",
        animato_spark,
        description=(
            "Run one Animato Studio episode from a spark: an idea in, "
            "a finished video out — rendered through the shorts "
            "factory inside a persistent studio project (cast, style, "
            "voice, channel, schedule), then posted straight to "
            "YouTube when asked or handed back as the exported file. "
            "Returns ok/project/episode_id/job_id/run_id/video_path/"
            "published/rungs/notes with every rung named honestly."),
        # Max rung is the YouTube publish (social.post); export-only
        # rendering is media.gen via the "*" fallback narrowing.
        capability="social.post",
        action_capabilities={"@publish": "social.post",
                             "*": "media.gen"},
        examples=[
            'animato_spark("why the moon looks bigger on the horizon")',
            'animato_spark("a 60 second story about a lighthouse keeper", '
            'project="stories", publish="youtube")',
        ],
    )
    registry.register(
        "animato_autopost",
        animato_autopost,
        description=(
            "Run or inspect the Animato auto-post mission: the studio's "
            "projects run their own schedules and post themselves to "
            "YouTube — action=run sweeps due projects (one episode each, "
            "every run journaled with what posted and what failed and "
            "why); action=start/stop flips the mission switch; "
            "action=status reports the switch, per-project slots and "
            "recent runs. The durable 'animato autopost' job fires "
            "action=run every 30 minutes; call it directly only when "
            "the owner asks for due episodes to go out now."),
        # action=run posts episodes to YouTube (social.post max);
        # start/stop flip the mission switch (sched.write);
        # status is a read.
        capability="social.post",
        action_capabilities={"run": "social.post",
                             "start": "sched.write",
                             "stop": "sched.write",
                             "status": "fs.read"},
        examples=[
            'animato_autopost("status")',
            'animato_autopost("start")',
            'animato_autopost("run", project="stories")',
        ],
    )
