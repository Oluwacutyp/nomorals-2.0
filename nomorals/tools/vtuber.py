"""VTuber show: a scripted character performance on a stage
(AnimationTest pattern: UE5 VTuber show, pattern only).

A thin surface over :mod:`nomorals.media.vtuber` — the organ owns
the character, the act, the cameras, the act player and the show
plugin; the tool only routes arguments and shapes the reply.

One performance per show, direct, no hub: a character (named
expressions + gestures over the rig) performs an act (timed beats:
say / expression / gesture / camera / take / face_take) through a
show's own phases, with audience cues landing at the next tick
and a live MVN receiver attachable as the show's capture source
(the recorded take holds while live is attached). Writes output
files, so FS_WRITE.

Wave 209 parity composition: ``vtuber_query`` composes the same
organ exactly — no second character/act/show registry — behind
status/home/actions/characters/acts/beats/shows/shots reads
(paged, creating nothing) and load_character/load_act/perform/
cue/live/live_detach/tick/stop/drop/drop_character/drop_act
(POST-only, so a character/act path and a cue line never ride a
query string). The brain tool, chat and CLI delegate to the same
query, legacy shapes kept. Validation runs before any file,
registry or show is touched — a perform naming a missing act or
character creates no show and attaches no rig.
"""

from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..media.show import ShowError, drop_show, get_show, list_shows
from ..media.show.show import Show
from ..media.vtuber.errors import VtuberError

__all__ = [
    "VTUBER_QUERY_ACTIONS",
    "format_vtuber_query",
    "register",
    "vtuber_is_write",
    "vtuber_query",
]

VTUBER_QUERY_ACTIONS = (
    "status", "home", "actions", "characters", "acts", "beats",
    "shows", "shots",
    "load_character", "load_act", "perform", "cue", "live",
    "live_detach", "tick", "stop", "drop",
    "drop_character", "drop_act")
_VT_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "camera": "shots", "cameras": "shots",
               "detach_live": "live_detach"}
_VT_WRITE_ACTIONS = frozenset(
    ("load_character", "load_act", "perform", "cue", "live",
     "live_detach", "tick", "stop", "drop",
     "drop_character", "drop_act"))
_VT_SOURCE = (
    "Devon vtuber organ (nomorals.media.vtuber — a character's "
    "named expressions over the rig's 52 ARKit blendshapes and "
    "gestures over its 60 bones performing an act's timed beats "
    "through a show's own phases, camera shots as frame crops, "
    "audience cues at the next tick, live MVN holding the "
    "recorded take; characters/acts/shows are the shared "
    "process-level registries chat, CLI and the brain tool "
    "already use, provenance the owner's own character/act "
    "files)")
_CUE_KINDS = ("say", "expression", "gesture", "camera")
_VT_RELEVANCE = {
    "query": ("actions", "characters", "acts", "beats",
              "shows", "shots"),
    "name": ("status", "beats", "load_character", "load_act",
             "perform", "cue", "live", "live_detach", "tick",
             "stop", "drop", "drop_character", "drop_act"),
    "path": ("load_character", "load_act"),
    "act": ("perform",),
    "character": ("perform",),
    "kind": ("cue",),
    "value": ("cue",),
    "duration_s": ("cue",),
    "receiver": ("live",),
    "detach": ("live",),
}


def vtuber_is_write(action: Any) -> bool:
    """True when the action carries a path/line or writes
    (POST-only): loads read a named file, cue carries the
    audience's line, perform/live/tick/stop/drop mutate a show
    or a registry."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _VT_ALIASES.get(act, act) in _VT_WRITE_ACTIONS


def _params(params: dict | None) -> dict:
    return dict(params or {})


def _session_store() -> Any:
    """The shared mocap store — the show coordinates the organs
    that already read and write it."""
    from .mocap import _STORE
    return _STORE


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
    ~/.nomorals. A blank NM_HOME is unset, never a relative
    folder under whatever directory the process is in (wave
    208 blank-NM_HOME fix, same class here). The vtuber
    registries are process-level; home names where the owner's
    files live, it is never created by a read."""
    if isinstance(home, (str, os.PathLike)) and str(home).strip():
        return os.path.expanduser(os.fspath(home))
    from_context = _home_from_context(context)
    if from_context:
        return from_context
    raw = (os.environ.get("NM_HOME") or "").strip()
    return os.path.expanduser(raw or "~/.nomorals")


def _vt_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _VT_SOURCE, **extra}
    out["reply"] = format_vtuber_query(out)
    return out


def _vt_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _classify(exc: Exception) -> str:
    kind = str(getattr(exc, "kind", "") or "")
    if kind in ("unknown_character", "unknown_act",
                "unknown_show", "missing_character",
                "missing_act", "unknown_expression",
                "unknown_gesture", "unknown_shot",
                "unknown_receiver", "unknown_session",
                "not_a_receiver"):
        return "not_found"
    if kind in ("bad_cue", "bad_run", "bad_show",
                "bad_say_tts", "bad_path"):
        return "bad_input"
    if kind in ("no_rig", "missing_resource"):
        return "unavailable"
    if isinstance(exc, (VtuberError, ShowError)):
        # Damaged character/act files, state conflicts
        # (already/not performing, not live, wrong store,
        # busy channel, bad transition) — refused by name.
        return "refused"
    return "upstream"


def _scrub(message: str, *secrets: str) -> str:
    """Organ messages name the file/show/line; a query error
    never echoes the caller's path, names or cue line back."""
    text = str(message or "vtuber failed")
    for secret in secrets:
        if secret:
            text = text.replace(secret, "that name").replace(
                os.path.expanduser(secret), "that name")
    return text


def _show_row(show: Show) -> dict[str, Any]:
    """One show's status with its performance merged in — the
    legacy status shape chat/CLI/tool already return."""
    status = show.status()
    player = getattr(show, "_vtuber_player", None)
    live = getattr(show, "_live_mvn", None)
    if player is not None:
        status.update(player.state())
    status["live"] = live["name"] if live is not None else None
    return status


def _character_row(row: dict[str, Any]) -> dict[str, Any]:
    return {"name": row.get("name"), "rig": row.get("rig"),
            "expressions": sorted(row.get("expressions") or {}),
            "gestures": sorted(row.get("gestures") or {})}


def vtuber_query(action: str = "status", *, query: str = "",
                 name: str = "", path: str = "",
                 act: str = "", character: str = "",
                 kind: str = "", value: str = "",
                 duration_s: Any = None, receiver: str = "",
                 detach: Any = None,
                 limit: Any = 20, offset: Any = 0,
                 home: Any = None,
                 context: Any = None) -> dict[str, Any]:
    """Compose the vtuber organ exactly. ``limit``/``offset``
    page every list with count/total/has_more and no repeat or
    skip. ``duration_s=0`` is refused, never silently the
    default hold. Validation runs before any file, registry
    or show is touched; reads create nothing."""
    if action is not None and not isinstance(action, str):
        return _vt_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _VT_ALIASES.get(raw, raw)
    if action not in VTUBER_QUERY_ACTIONS:
        return _vt_err(
            "unknown vtuber action — one of "
            f"{', '.join(VTUBER_QUERY_ACTIONS)}", action=action)
    for fname, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _vt_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _vt_err("limit must be >= 1 and offset >= 0",
                       action=action)
    fields = {"query": query, "name": name, "path": path,
              "act": act, "character": character, "kind": kind,
              "value": value, "receiver": receiver}
    for fname, val in fields.items():
        if val is not None and not isinstance(val, str):
            return _vt_err(f"{fname} must be a string",
                           action=action)
        fields[fname] = (val or "").strip()
        if "\x00" in fields[fname]:
            return _vt_err(f"{fname} must be plain text",
                           action=action)
    if home is not None and not (
            isinstance(home, (str, os.PathLike))
            and str(home).strip()):
        return _vt_err("home must be a path string", action=action)
    if duration_s is not None and (
            isinstance(duration_s, bool)
            or not isinstance(duration_s, (int, float))
            or not math.isfinite(duration_s) or duration_s <= 0):
        return _vt_err(
            "duration_s must be a positive number of seconds",
            action=action)
    if detach is not None and not isinstance(detach, bool):
        return _vt_err(
            "detach must be true or false — the word \"false\" "
            "never detaches", action=action)
    given = {fname: bool(fields[fname]) for fname in fields}
    given["duration_s"] = duration_s is not None
    given["detach"] = detach is not None
    for fname, actions in _VT_RELEVANCE.items():
        if given[fname] and action not in actions:
            return _vt_err(
                f"{fname} belongs to {'/'.join(actions)}; "
                f"{action} does not take it", action=action)
    if action in ("load_character", "load_act") \
            and not fields["path"]:
        return _vt_err(
            f"{action} needs a file path — pass "
            "path=<the saved character or act file>",
            action=action)
    if action == "perform" and not (
            fields["act"] and fields["character"]):
        return _vt_err(
            "perform needs act=<loaded act> and "
            "character=<loaded character>", action=action)
    if action == "cue":
        if fields["kind"].lower() not in _CUE_KINDS:
            return _vt_err(
                "cue kind must be one of "
                f"{', '.join(_CUE_KINDS)}", action=action)
        if not fields["value"]:
            return _vt_err("cue needs a value", action=action)
        if fields["kind"].lower() == "camera":
            from ..media.vtuber.camera import SHOTS
            if fields["value"] not in SHOTS:
                return _vt_err(
                    "unknown shot — shots are "
                    f"{', '.join(sorted(SHOTS))}",
                    kind="not_found", action=action)
    if action == "live" and not detach and not fields["receiver"]:
        return _vt_err(
            "live needs receiver=<live MVN receiver>, or "
            "detach=true", action=action)
    if action in ("beats", "drop_character", "drop_act") \
            and not fields["name"]:
        return _vt_err(f"{action} needs a name", action=action)

    from ..media.vtuber import (
        attach_live,
        attach_performance,
        detach_live,
        detach_performance,
        drop_act,
        drop_character,
        get_act,
        get_character,
        list_acts,
        list_characters,
        load_act,
        load_character,
    )
    from ..media.vtuber.camera import SHOTS, shot_names

    home_path = _resolve_home(context, home)
    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(VTUBER_QUERY_ACTIONS),
        "post_only": [a for a in VTUBER_QUERY_ACTIONS
                      if vtuber_is_write(a)],
        "source": _VT_SOURCE}
    q = fields["query"].lower()
    show_name = fields["name"] or "default"
    secrets = (fields["path"], fields["name"], fields["act"],
               fields["character"], fields["value"],
               fields["receiver"])

    def _finish(out: dict[str, Any]) -> dict[str, Any]:
        out["reply"] = format_vtuber_query(out)
        return out

    def _catalogue(rows: list[dict[str, Any]], key: str):
        rows = [r for r in rows if not q or q in " ".join(
            str(r.get(k, "")) for k in r).lower()]
        page, meta = _vt_page(rows, limit, offset)
        return _finish({**base, key: page, **meta})

    def _fail(exc: Exception) -> dict[str, Any]:
        return _vt_err(_scrub(str(exc), *secrets),
                       kind=_classify(exc), action=action)

    # Catalogue / registry reads create nothing.
    if action == "actions":
        return _catalogue(
            [{"name": a, "write": vtuber_is_write(a)}
             for a in VTUBER_QUERY_ACTIONS], "catalogue")
    if action == "shots":
        return _catalogue(
            [{"name": shot, "crop": list(SHOTS[shot])}
             for shot in shot_names()], "shots")
    if action == "home":
        return _finish({**base, "home": home_path,
                        "characters": len(list_characters()),
                        "acts": len(list_acts()),
                        "shows": len(list_shows()),
                        "note": ("characters, acts and shows "
                                 "are process-level registries; "
                                 "home is never created by a "
                                 "read")})
    if action == "characters":
        return _catalogue(
            [_character_row(r) for r in list_characters()],
            "characters")
    if action == "acts":
        return _catalogue(list_acts(), "acts")
    if action == "beats":
        try:
            act_obj = get_act(fields["name"])
        except Exception as exc:  # noqa: BLE001 - named
            return _fail(exc)
        return _catalogue(
            [beat.to_dict() for beat in act_obj.beats], "beats")
    if action == "shows":
        rows = []
        for entry in list_shows():
            try:
                rows.append(_show_row(get_show(entry["name"])))
            except Exception:  # noqa: BLE001 - named in row
                rows.append({**entry, "damaged": True})
        return _catalogue(rows, "shows")
    if action == "status" and not fields["name"]:
        shows = list_shows()
        performing, live = [], []
        for entry in shows:
            try:
                row = _show_row(get_show(entry["name"]))
            except Exception:  # noqa: BLE001 - count only
                continue
            if row.get("attached"):
                performing.append(row["name"])
            if row.get("live"):
                live.append(row["name"])
        return _finish({**base,
                        "characters": len(list_characters()),
                        "acts": len(list_acts()),
                        "shows": len(shows),
                        "performing": performing,
                        "live": live,
                        "home": home_path})

    if action in ("load_character", "load_act"):
        target = Path(os.path.expanduser(fields["path"]))
        if target.is_dir():
            return _vt_err("that path is a directory",
                           kind="refused", action=action)
        if not target.is_file():
            return _vt_err("no such file", kind="not_found",
                           action=action)
        try:
            if action == "load_character":
                loaded = load_character(fields["name"],
                                        str(target))
                return _finish({**base,
                                "character": loaded.to_dict()})
            loaded_act = load_act(fields["name"], str(target))
        except Exception as exc:  # noqa: BLE001 - named
            return _fail(exc)
        return _finish({**base, "act": {
            "name": loaded_act.name,
            "character": loaded_act.character,
            "fps": loaded_act.fps,
            "beats": len(loaded_act.beats)}})
    if action in ("drop_character", "drop_act"):
        try:
            dropped = (drop_character(fields["name"])
                       if action == "drop_character"
                       else drop_act(fields["name"]))
        except Exception as exc:  # noqa: BLE001 - named
            return _fail(exc)
        return _finish({**base, **dropped})

    if action == "perform":
        # Resolve and validate everything before a show is
        # created or a rig attached — a perform naming a
        # missing/mismatched act or character touches nothing.
        try:
            act_obj = get_act(fields["act"])
            character_obj = get_character(fields["character"])
        except Exception as exc:  # noqa: BLE001 - named
            return _fail(exc)
        if act_obj.character != character_obj.name:
            return _vt_err(
                "that act is written for a different character",
                kind="refused", action=action)
        try:
            for beat in act_obj.beats:
                if beat.expression is not None:
                    character_obj.expression(beat.expression)
                if beat.gesture is not None:
                    character_obj.gesture(beat.gesture)
                if beat.camera is not None \
                        and beat.camera not in SHOTS:
                    raise VtuberError(
                        f"unknown shot {beat.camera!r}",
                        kind="unknown_shot")
        except Exception as exc:  # noqa: BLE001 - named
            return _fail(exc)
        from ..media.show import load_show
        from ..tools.show import ensure_defaults
        try:
            show = get_show(show_name)
        except ShowError:
            show = load_show(show_name, _session_store())
        try:
            attached = ensure_defaults(show)
            if getattr(show, "_vtuber_player", None) is not None:
                detach_performance(show)
            attach_performance(show, act_obj, character_obj)
            started = show.start()
        except Exception as exc:  # noqa: BLE001 - named
            return _fail(exc)
        return _finish({**base, **started,
                        "show": show_name,
                        "act": act_obj.name,
                        "character": character_obj.name,
                        "auto_attached": attached})

    # Every remaining action drives one existing show.
    try:
        show = get_show(show_name)
    except Exception as exc:  # noqa: BLE001 - named
        return _fail(exc)
    try:
        if action == "status":
            return _finish({**base, "show": _show_row(show)})
        if action == "cue":
            player = getattr(show, "_vtuber_player", None)
            if player is None or not player._attached:
                raise VtuberError(
                    "that show performs nothing — perform an "
                    "act first", kind="not_performing")
            result = player.cue(
                fields["kind"].lower(), fields["value"],
                float(duration_s)
                if duration_s is not None else None)
            return _finish({**base, **result,
                            "show": show_name,
                            "state": player.state()})
        if action == "live" and detach:
            return _finish({**base, **detach_live(show)})
        if action == "live_detach":
            return _finish({**base, **detach_live(show)})
        if action == "live":
            from ..media.mocap.mvn import get_receiver
            receiver_obj = get_receiver(fields["receiver"])
            return _finish({**base, **attach_live(
                show, receiver_obj, fields["receiver"])})
        if action == "tick":
            return _finish({**base, "show": show_name,
                            "receipt": show.step()})
        if action == "stop":
            if getattr(show, "_vtuber_player", None) is not None:
                detach_performance(show)
            return _finish({**base, **show.stop(),
                            "show": show_name, "ok": True})
        if action == "drop":
            return _finish({**base, **drop_show(show_name)})
    except Exception as exc:  # noqa: BLE001 - named, not raised
        return _fail(exc)
    return _vt_err(f"unhandled vtuber action {action!r}",
                   kind="upstream", action=action)


def format_vtuber_query(out: dict[str, Any]) -> str:
    """The plain-words reply (TG/WA parity): one honest
    summary, the performance named, nothing invented."""
    if not out.get("ok"):
        return f"vtuber: {out.get('error') or 'failed'}"
    action = out.get("action")
    if action == "status":
        show = out.get("show")
        if isinstance(show, dict):
            if show.get("attached"):
                return (f"vtuber {show.get('name')} performing "
                        f"{show.get('act')} as "
                        f"{show.get('character')} — "
                        f"{show.get('state')}, beat "
                        f"{show.get('beats_fired')}/"
                        f"{show.get('beats_total')}, shot "
                        f"{show.get('current_shot')}")
            return (f"vtuber {show.get('name')}: "
                    f"{show.get('state')}, performs nothing")
        return (f"vtuber: {out.get('characters', 0)} "
                f"character(s), {out.get('acts', 0)} act(s), "
                f"{out.get('shows', 0)} show(s)"
                + (f"; performing: "
                   f"{', '.join(out['performing'])}"
                   if out.get("performing") else ""))
    if action == "home":
        return (f"vtuber home {out.get('home')} — characters, "
                "acts and shows live in this process")
    if action == "actions":
        names = [r["name"] for r in out.get("catalogue") or []]
        return (f"vtuber actions ({out.get('total', 0)}): "
                + ", ".join(names))
    if action == "characters":
        rows = out.get("characters") or []
        if not rows:
            return "no vtuber characters loaded yet"
        return (f"{out.get('total', 0)} character(s): "
                + ", ".join(r["name"] for r in rows))
    if action == "acts":
        rows = out.get("acts") or []
        if not rows:
            return "no vtuber acts loaded yet"
        return (f"{out.get('total', 0)} act(s): " + ", ".join(
            f"{r['name']} ({r['beats']} beats)"
            for r in rows))
    if action == "beats":
        return (f"{out.get('total', 0)} beat(s) in the act")
    if action == "shows":
        rows = out.get("shows") or []
        if not rows:
            return "no vtuber shows yet — perform an act first"
        return (f"{out.get('total', 0)} show(s): " + ", ".join(
            f"{r['name']} ({r.get('state')})" for r in rows))
    if action == "shots":
        names = [r["name"] for r in out.get("shots") or []]
        return "camera shots: " + ", ".join(names)
    if action == "load_character":
        row = out.get("character") or {}
        return (f"vtuber {row.get('name')} loaded: "
                f"{len(row.get('expressions') or {})} "
                f"expressions, "
                f"{len(row.get('gestures') or {})} gestures, "
                f"rig {row.get('rig')}")
    if action == "load_act":
        row = out.get("act") or {}
        return (f"vtuber {row.get('name')} loaded: "
                f"{row.get('beats')} beats, character "
                f"{row.get('character')}, {row.get('fps')}fps")
    if action == "perform":
        extra = (f" (auto-attached "
                 f"{', '.join(out['auto_attached'])})"
                 if out.get("auto_attached") else "")
        return (f"vtuber {out.get('show')} performing "
                f"{out.get('act')} as {out.get('character')} "
                f"— {out.get('state')} "
                f"(tick {out.get('tick')}){extra}")
    if action == "cue":
        return (f"vtuber {out.get('show')}: cue "
                f"{out.get('cue')} {out.get('value')}")
    if action == "live":
        return (f"vtuber {out.get('show')} live from MVN "
                f"receiver {out.get('live')} — the recorded "
                "take holds")
    if action == "live_detach":
        return (f"vtuber {out.get('show')} live detached — "
                "the recorded take resumes")
    if action == "tick":
        receipt = out.get("receipt") or {}
        return (f"vtuber {out.get('show')}: tick "
                f"{receipt.get('tick')} ({receipt.get('state')})"
                + (" — holding" if receipt.get("held") else ""))
    if action == "stop":
        return f"vtuber {out.get('show')} stopped"
    if action == "drop":
        return f"vtuber {out.get('show')} dropped"
    if action == "drop_character":
        return f"vtuber character {out.get('character')} dropped"
    if action == "drop_act":
        return f"vtuber act {out.get('act')} dropped"
    return "vtuber: done"


def register(registry: Any) -> None:
    """Attach the vtuber family to a registry."""
    context = registry.context

    @registry.register(
        "vtuber",
        description=(
            "A VTuber show — a scripted character performance on a "
            "stage (AnimationTest UE5 VTuber show pattern, pattern "
            "only). A character (named expressions over the rig's "
            "52 ARKit blendshapes + named gestures over its 60 "
            "bones) performs an act (timed beats: say a line, make "
            "an expression, strike a gesture, cut camera, load a "
            "take, load a face take) through a show's own phases, "
            "with audience cues landing at the next tick and a live "
            "MVN receiver attachable as the show's capture source "
            "(the recorded take holds while live is attached). "
            "Vtuber actions: character=<load a character JSON, "
            "node=<name>, sources=[path]> | list loaded characters; "
            "act=<load a .vtact.json act, node=<name>, "
            "sources=[path]> | list loaded acts; perform=<attach "
            "an act to a show and start it, node=<show>, "
            "params=<{act, character}>>; cue=<an audience cue into "
            "a running show, node=<show>, params=<{kind: say | "
            "expression | gesture | camera, value, duration_s}>>; "
            "live=<attach a live MVN receiver, node=<show>, "
            "params=<{receiver}> | detach with params=<{detach: "
            "true}>>; stop=<detach the act and stop the show, "
            "node=<show>>; tick=<one schedule step, node=<show>>; "
            "status=<one show's performance state, node=<show>>; "
            "drop=<stop and drop a show, node=<show>>; "
            "characters/acts/beats/shows/shots/home/actions="
            "<paged reads over the registries and catalogues, "
            "creating nothing>; load_character/load_act/"
            "live_detach/drop_character/drop_act=<the composed "
            "writes by name>. action=<"
            "character|act|perform|cue|live|stop|status|tick|drop|"
            "characters|acts|beats|shows|shots|home|actions|"
            "load_character|load_act|live_detach|drop_character|"
            "drop_act>; "
            "sources=<list of paths>; node=<name>."
        ),
        capability=Capability.FS_WRITE,
        # Per-action narrowing (wave-23 contract): reads only
        # report the registries (no file, no show created);
        # loads read a named file, the rest mutate a show or
        # a registry.
        action_capabilities={
            "status": Capability.FS_READ,
            "home": Capability.FS_READ,
            "actions": Capability.FS_READ,
            "characters": Capability.FS_READ,
            "acts": Capability.FS_READ,
            "beats": Capability.FS_READ,
            "shows": Capability.FS_READ,
            "shots": Capability.FS_READ,
        },
    )
    def vtuber_tool(action: str = "status",
                    sources: list[str] | None = None,
                    output: str = "", kind: str = "",
                    node: str = "", value: Any = None,
                    command: str = "",
                    params: dict | None = None,
                    title: str = "",
                    ) -> dict[str, Any]:
        # Legacy brain shape over the composed query: garbage
        # types refused by name (a bare-string sources is one
        # path, never char-split; detach="false" never
        # detaches), errors raised as before.
        if action is not None and not isinstance(action, str):
            raise ValueError("vtuber action must be a string")
        verb = str(action or "status").strip().lower()
        if params is not None and not isinstance(params, dict):
            raise ValueError("vtuber params must be an object")
        args = _params(params)
        unknown = sorted(set(args) - {
            "act", "character", "kind", "value", "duration_s",
            "receiver", "detach", "query", "limit", "offset"})
        if unknown:
            raise ValueError(
                f"unknown vtuber param(s): {', '.join(unknown)}")
        if isinstance(sources, (str, os.PathLike)):
            source_list = [os.fspath(sources)]
        elif sources is None:
            source_list = []
        elif isinstance(sources, (list, tuple)):
            source_list = list(sources)
        else:
            raise ValueError(
                "vtuber sources must be a list of paths")
        if len(source_list) > 1:
            raise ValueError(
                "vtuber loads one file at a time — "
                f"got {len(source_list)} sources")
        if source_list and not isinstance(source_list[0], str):
            raise ValueError("vtuber sources must be paths")
        if node is not None and not isinstance(node, str):
            raise ValueError("vtuber node must be a string")
        name = (node or "").strip()
        query_action = verb
        query_name = name
        if verb == "character":
            if source_list:
                query_action = "load_character"
                # Legacy: an unnamed tool load is "default"
                # (chat/CLI name it from the file instead).
                query_name = name or "default"
            else:
                query_action = "characters"
                query_name = ""
        elif verb == "act":
            if source_list:
                query_action = "load_act"
                query_name = name or "default"
            else:
                query_action = "acts"
                query_name = ""
        elif verb in ("status", "perform", "cue", "live",
                      "live_detach", "tick", "stop", "drop"):
            query_name = name or "default"
        result = vtuber_query(
            query_action, name=query_name,
            path=source_list[0] if source_list else "",
            act=args.get("act", ""),
            character=args.get("character", ""),
            kind=args.get("kind", ""),
            value=args.get("value", ""),
            duration_s=args.get("duration_s"),
            receiver=args.get("receiver", ""),
            detach=args.get("detach"),
            query=args.get("query", ""),
            limit=(args["limit"] if "limit" in args
                   else 1_000_000),
            offset=args.get("offset", 0),
            context=context)
        if not result.get("ok"):
            if verb not in VTUBER_QUERY_ACTIONS \
                    and verb not in _VT_ALIASES \
                    and verb not in ("character", "act"):
                raise ValueError(
                    f"unknown vtuber action {action!r}; "
                    f"use one of {', '.join(VTUBER_QUERY_ACTIONS)}"
                    ", character, act")
            raise ValueError(result.get("error")
                             or "vtuber failed")
        if verb == "character" and source_list:
            return result["character"]
        if verb == "character":
            return {"characters": [r["name"] for r in
                                   result["characters"]]}
        if verb == "act" and source_list:
            return result["act"]
        if verb == "act":
            return {"acts": [r["name"] for r in result["acts"]]}
        if verb == "status" and query_name:
            return result["show"]
        if verb == "tick":
            return result["receipt"]
        strip = {"reply", "actions", "post_only", "source",
                 "action"}
        if verb == "perform":
            strip |= {"ok", "show"}
        elif verb == "cue":
            strip |= {"ok"}
        elif verb == "stop":
            strip |= {"show"}
        return {key: val for key, val in result.items()
                if key not in strip}
