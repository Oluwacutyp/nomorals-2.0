"""SoundCraft: open, read, edit, mix and bounce real .scraft audio
sessions — plus the realtime engine and quarantined plugin hosts
(SoundCraft port of storytold/soundcraft — an open-source digital
audio workstation).

A thin surface over :mod:`nomorals.media.sound` — the organ owns
the session model, the mixer, the effects chain, the realtime
callback engine, the plugin hosts and the offline render; the tool
only routes arguments and shapes the reply. Pure local work, stdlib
+ numpy only, no upload, no retention. Writes output files, so
FS_WRITE.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..media.sound import (
    HostKind,
    MixEngine,
    PluginHost,
    RealtimeEngine,
    SessionDocument,
    SessionEditor,
    render_session,
    run_parity,
    scan_plugins,
    verify_attribution,
)

__all__ = ["register"]

_ACTIONS = ("inspect", "create", "add", "set", "mix", "automate",
            "plugin", "render", "realtime", "parity", "attribution")


def register(registry: Any) -> None:
    """Attach the soundcraft family to a registry."""
    @registry.register(
        "soundcraft",
        description=(
            "Open, read, edit, mix and bounce real .scraft audio "
            "sessions, local and uncapped — inspect tracks, clips, "
            "buses and sources; add tracks, clips, notes and buses; "
            "set gains, pan, mute and solo; mix down with honest "
            "clip reporting; automate parameters sample-accurately; "
            "run the realtime callback engine; scan and load CLAP / "
            "VST3 / AU plugins in a quarantined subprocess; bounce a "
            "session to WAV. Edits preserve the untouched clips "
            "byte-for-byte. SoundCraft actions (session model + "
            "mixer + effects + realtime engine + plugin hosts): "
            "inspect=<read the session inventory, path=<.scraft>>; "
            "create=<blank session, out=<path>, title=<t>>; add=<add "
            "a track, clip, note or bus, kind=<track|clip|note|bus>, "
            "name=<n>, track=<id>, source=<wav path>, start=<samples>, "
            "duration=<samples>, pitch=<midi>, velocity=<0-1>>; "
            "set=<set a gain, pan, mute, solo or clip position, "
            "kind=<track_gain|track_pan|clip_gain|move|trim|mute|solo>, "
            "node=<id>, value=<number>>; mix=<mix down in memory, "
            "path=<.scraft>, peak and clip report>; automate=<add a "
            "parameter lane, track=<id>, param=<gain_db>, "
            "points=<\"sample:value,...\">>; plugin=<scan or load a "
            "plugin, kind=<scan|load>, host=<clap|vst3|au>, "
            "target=<dotted.path:Class>>; render=<bounce to WAV, "
            "path=<.scraft>, out=<wav path>>; realtime=<run the "
            "realtime callback engine over the session, 20 blocks, "
            "beats/underruns/faults>; parity=<run the "
            "machine-checked parity TOML>; attribution=<verify the "
            "SHA-256 attribution DB>. action=<inspect|create|add|set|"
            "mix|automate|plugin|render|realtime|parity|attribution>; "
            "path=<.scraft path>; out=<path to write>."
        ),
        capability=Capability.FS_WRITE,
        # Per-action narrowing (cloudcam/show pattern): inspect,
        # mix (in-memory), parity and attribution only read;
        # create/add/set/automate/plugin/render/realtime keep
        # the fs.write maximum.
        action_capabilities={
            "inspect": Capability.FS_READ,
            "mix": Capability.FS_READ,
            "parity": Capability.FS_READ,
            "attribution": Capability.FS_READ,
        },
    )
    def soundcraft_tool(action: str = "inspect",
                        path: str = "", out: str = "",
                        sources: list[str] | None = None,
                        output: str = "", title: str = "",
                        kind: str = "", name: str = "",
                        track: int = 0, node: int = 0,
                        source: str = "", start: int = 0,
                        duration: int = 0, pitch: int = 69,
                        velocity: float = 0.8,
                        value: float = 0.0, param: str = "gain_db",
                        points: str = "", host: str = "clap",
                        target: str = "", bus: int = 0,
                        ) -> dict[str, Any]:
        return _soundcraft_run(action=action, path=path, out=out, sources=sources, output=output, title=title, kind=kind, name=name, track=track, node=node, source=source, start=start, duration=duration, pitch=pitch, velocity=velocity, value=value, param=param, points=points, host=host, target=target, bus=bus)


def _soundcraft_run(action: str = "inspect",
                    path: str = "", out: str = "",
                    sources: list[str] | None = None,
                    output: str = "", title: str = "",
                    kind: str = "", name: str = "",
                    track: int = 0, node: int = 0,
                    source: str = "", start: int = 0,
                    duration: int = 0, pitch: int = 69,
                    velocity: float = 0.8,
                    value: float = 0.0, param: str = "gain_db",
                    points: str = "", host: str = "clap",
                    target: str = "", bus: int = 0,
                    ) -> dict[str, Any]:
    action = (action or "inspect").lower()
    if action not in _ACTIONS:
        raise ValueError(f"unknown soundcraft action {action!r}; use "
                         f"one of {', '.join(_ACTIONS)}")
    sources = list(sources or [])
    if path and not sources:
        sources = [path]
    if out and not output:
        output = out
    if action == "parity":
        result = run_parity()
        result.setdefault("ok", not result.get("failed"))
        failed_ids = list(result["failed"])
        return {"ok": not failed_ids, "passed": result["passed"],
                "failed": len(failed_ids),
                "failed_ids": failed_ids,
                "reply": f"soundcraft parity: {result['passed']} "
                         f"passed, {len(failed_ids)} failed"
                         + (f" ({', '.join(failed_ids)})" if failed_ids else "")
                         + "."}
    if action == "attribution":
        result = verify_attribution()
        result.setdefault("ok", not result.get("failed"))
        return {"ok": not result["failed"], "verified": result["verified"],
                "failed": len(result["failed"]),
                "skipped": len(result["skipped"]),
                "failed_items": result["failed"],
                "skipped_items": result["skipped"],
                "reply": f"soundcraft attribution: {result['verified']} "
                         f"verified, {len(result['failed'])} failed, "
                         f"{len(result['skipped'])} skipped."}
    if action == "create":
        if not output:
            raise ValueError("soundcraft create needs out=<path>")
        doc = SessionDocument.create(title=title or "Untitled")
        out_path = Path(output).expanduser()
        out_path.write_bytes(doc.to_bytes())
        return {"ok": True, "output": str(out_path),
                "tracks": 0, "size_after": len(doc.to_bytes()),
                "reply": f"created blank .scraft at {out_path}."}
    if action == "plugin":
        host_kind = HostKind(host.lower()) if host else HostKind.CLAP
        plugin_host = PluginHost(host_kind)
        if (kind or "scan").lower() == "scan":
            found = scan_plugins(host_kind, [str(Path.home())])
            return {"ok": True, "host": host_kind.value,
                    "plugins": [f.to_dict() for f in found],
                    "reply": f"{host_kind.value} scan: "
                             f"{len(found)} plugin(s) found."}
        if not target:
            raise ValueError("soundcraft plugin load needs target=<dotted.path:Class>")
        inst = plugin_host.load(target)
        try:
            return {"ok": True, "host": host_kind.value,
                    "plugin": inst.info(), "state": inst.state,
                    "reply": f"loaded {inst.name} ({host_kind.value}) "
                             f"in quarantine: {inst.state}."}
        finally:
            inst.close()
    if not sources:
        raise ValueError(f"soundcraft {action} needs a source .scraft")
    if action == "inspect":
        doc = SessionDocument.from_bytes(Path(sources[0]).read_bytes())
        inv = doc.inventory()
        inv["reply"] = (
            f"{sources[0]}: .scraft, {inv['tracks']} track(s), "
            f"{inv['clips']} clip(s), buses "
            f"{', '.join(inv['buses'])}, "
            f"{inv['length_samples']} samples.")
        return inv
    if action == "mix":
        doc = SessionDocument.from_bytes(Path(sources[0]).read_bytes())
        _, _, report = MixEngine(doc).render(0, doc.length_samples())
        return {"ok": True, "master_peak": report["master_peak"],
                "clipped": report["clipped"],
                "clip_first_sample": report["clip_first_sample"],
                "strip_peaks": report["strip_peaks"],
                "bus_peaks": report["bus_peaks"],
                "reply": f"mix: master peak {report['master_peak']:.3f}, "
                         + ("CLIPPED at sample "
                            f"{report['clip_first_sample']}."
                            if report["clipped"] else "no clipping.")}
    if action == "render":
        if not output:
            raise ValueError("soundcraft render needs out=<wav path>")
        doc = SessionDocument.from_bytes(Path(sources[0]).read_bytes())
        result = render_session(doc, Path(output).expanduser())
        return {"ok": True, "output": str(output),
                "peak": result["peak"], "rms": result["rms"],
                "clipped": result["clipped"],
                "frames": result["frames"],
                "reply": f"bounced {result['frames']} frames to "
                         f"{output} (peak {result['peak']:.3f})."}
    if action == "realtime":
        doc = SessionDocument.from_bytes(Path(sources[0]).read_bytes())
        engine = RealtimeEngine(doc, block_size=512)
        engine.play()
        engine.drive(20)
        engine.stop()
        return {"ok": True, "beats": engine.beats,
                "underruns": engine.underruns,
                "faults": engine.faults,
                "reply": f"realtime: {engine.beats} blocks, "
                         f"{engine.underruns} underruns, "
                         f"{len(engine.faults)} faults."}
    if not output:
        raise ValueError(f"soundcraft {action} needs out=<path>")
    original = Path(sources[0]).read_bytes()
    doc = SessionDocument.from_bytes(original)
    editor = SessionEditor(doc)
    if action == "add":
        add_kind = (kind or "track").lower()
        if add_kind == "track":
            nid = editor.add_track(name or "Track")
            detail = f"added track {nid}"
        elif add_kind == "clip":
            if not track or not source:
                raise ValueError("soundcraft add clip needs track=<id> and source=<wav>")
            nid = editor.add_clip(track, name or "Clip", source, start)
            detail = f"added clip {nid} to track {track}"
        elif add_kind == "note":
            if not track:
                raise ValueError("soundcraft add note needs track=<id>")
            nid = editor.add_note(track, start, duration or 24000,
                                  pitch, velocity)
            detail = f"added note {nid} (pitch {pitch}) to track {track}"
        elif add_kind == "bus":
            nid = editor.add_bus(name or "Aux")
            detail = f"added bus {nid}"
        else:
            raise ValueError(f"soundcraft add kind {add_kind!r}; use track, clip, note or bus")
    elif action == "set":
        set_kind = (kind or "track_gain").lower()
        if set_kind == "track_gain":
            editor.set_track_gain(node, value)
        elif set_kind == "track_pan":
            editor.set_track_pan(node, value)
        elif set_kind == "clip_gain":
            editor.set_clip_gain(node, value)
        elif set_kind == "move":
            editor.move_clip(node, int(value))
        elif set_kind == "trim":
            editor.trim_clip(node, end=int(value))
        elif set_kind == "mute":
            editor.mute_track(node, bool(value))
        elif set_kind == "solo":
            editor.solo_track(node, bool(value))
        else:
            raise ValueError(f"soundcraft set kind {set_kind!r}")
        detail = f"set {set_kind} on {node} to {value}"
    elif action == "automate":
        if not track or not points:
            raise ValueError("soundcraft automate needs track=<id> and points=<\"sample:value,...\">")
        parsed = []
        for part in points.split(","):
            sample, _, val = part.partition(":")
            parsed.append((int(sample), float(val)))
        editor.add_automation(track, param, parsed)
        detail = f"added {param} automation to track {track}"
    else:  # pragma: no cover — guarded by the _ACTIONS check above
        raise ValueError(f"unknown soundcraft action {action!r}")
    out_path = Path(output).expanduser()
    out_path.write_bytes(doc.to_bytes())
    fidelity = doc.fidelity_report()
    return {"ok": True, "output": str(out_path), "detail": detail,
            "changed": fidelity["changed"],
            "untouched_changed": fidelity["untouched_changed"],
            "reply": f"{detail}; saved to {out_path}."}


# --- Wave 163: composed parity query -------------------------------------
# Same organ the brain tool runs (.scraft session model + mixer +
# effects + realtime engine + quarantined plugin hosts), composed
# into a paged, validated query + plain-words format so TG/WA/
# endpoint share one surface. No second DAW, no second session store.

SOUNDCRAFT_QUERY_ACTIONS = (
    "status", "home", "actions", "kinds", "hosts",
    "inspect", "buses", "sources", "mix", "parity", "attribution",
    "create", "add", "set", "automate", "plugin", "render",
    "realtime",
)
_SC_CATALOGUE = (
    ("status", "actions/kinds/hosts named, no session touch"),
    ("home", "same as status"),
    ("actions", "paged action catalogue"),
    ("kinds", "paged add/set/plugin kind catalogue"),
    ("hosts", "paged plugin-host catalogue"),
    ("inspect", "session inventory: tracks/clips/buses/sources"),
    ("buses", "paged bus names from a session"),
    ("sources", "paged source names from a session"),
    ("mix", "mix down in memory: peak + honest clip report"),
    ("parity", "machine-checked parity TOML"),
    ("attribution", "verify SHA-256 attribution DB"),
    ("create", "blank .scraft session (write)"),
    ("add", "add track/clip/note/bus (write)"),
    ("set", "gain/pan/mute/solo/move/trim (write)"),
    ("automate", "parameter automation lane (write)"),
    ("plugin", "scan/load CLAP/VST3/AU in quarantine"),
    ("render", "bounce session to WAV (write)"),
    ("realtime", "realtime callback engine, 20 blocks"),
)
_SC_KINDS = (
    ("add:track", "add a track"), ("add:clip", "add a clip"),
    ("add:note", "add a MIDI note"), ("add:bus", "add a bus"),
    ("set:track_gain", "track gain"), ("set:track_pan", "track pan"),
    ("set:clip_gain", "clip gain"), ("set:move", "move clip"),
    ("set:trim", "trim clip"), ("set:mute", "mute track"),
    ("set:solo", "solo track"),
    ("plugin:scan", "scan plugins"), ("plugin:load", "load plugin"),
)
_SC_HOSTS = (("clap", "CLAP plugins"), ("vst3", "VST3 plugins"),
             ("au", "Audio Unit plugins"))
_SC_ADD_KINDS = ("track", "clip", "note", "bus")
_SC_SET_KINDS = ("track_gain", "track_pan", "clip_gain", "move",
                 "trim", "mute", "solo")
_SC_PATH_ACTIONS = ("inspect", "buses", "sources", "mix", "add",
                    "set", "automate", "render", "realtime")
_SC_WRITE_ACTIONS = ("create", "add", "set", "automate", "render")
_SC_PROVENANCE = ("local .scraft organ: session model, mixer, "
                  "effects, realtime engine, quarantined plugin "
                  "hosts; edits preserve untouched clips "
                  "byte-for-byte; peaks/clips as measured, never "
                  "invented")


def _sc_err(msg, kind="bad_input", action=""):
    return {"ok": False, "action": action, "error": msg,
            "error_kind": kind, "provenance": _SC_PROVENANCE}


def _sc_page(rows, limit, offset):
    total = len(rows)
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": total,
                  "has_more": offset + len(page) < total,
                  "limit": limit, "offset": offset}


def soundcraft_query(action="status", *, home="", path="", output="",
                     title="", kind="", name="", track=0, node=0,
                     source="", start=0, duration=0, pitch=69,
                     velocity=0.8, value=0.0, param="gain_db",
                     points="", host="clap", target="", bus=0,
                     limit=20, offset=0, runner=None):
    """Composed soundcraft surface; validation before any touch.

    ``home`` confines path/output/source to ``<home>/workspace``
    (endpoint passes NM_HOME). ``runner(kwargs)`` injectable;
    default delegates to the exact brain-tool organ.
    """
    import math
    import os
    if not isinstance(action, str):
        return _sc_err("action must be a string")
    action = (action or "status").strip().lower()
    if action not in SOUNDCRAFT_QUERY_ACTIONS:
        return _sc_err(
            f"unknown soundcraft action {action!r} — one of "
            f"{', '.join(SOUNDCRAFT_QUERY_ACTIONS)}", action=action)
    for nm, val in (("limit", limit), ("offset", offset),
                    ("track", track), ("node", node), ("bus", bus),
                    ("start", start), ("duration", duration),
                    ("pitch", pitch)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _sc_err(f"{nm} must be an integer", action=action)
    if limit < 1 or offset < 0:
        return _sc_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if min(track, node, bus, start, duration) < 0:
        return _sc_err("track/node/bus/start/duration must be >= 0",
                       action=action)
    if not 0 <= pitch <= 127:
        return _sc_err("pitch must be a MIDI note 0..127",
                       action=action)
    for nm, val in (("velocity", velocity), ("value", value)):
        if isinstance(val, bool) or not isinstance(val, (int, float)) \
                or not math.isfinite(val):
            return _sc_err(f"{nm} must be a finite number",
                           action=action)
    if not 0 <= velocity <= 1:
        return _sc_err("velocity must be 0..1", action=action)
    texts = {}
    for nm, val in (("home", home), ("path", path),
                    ("output", output), ("title", title),
                    ("kind", kind), ("name", name),
                    ("source", source), ("param", param),
                    ("points", points), ("host", host),
                    ("target", target)):
        if val is not None and not isinstance(val, str):
            return _sc_err(f"{nm} must be a string", action=action)
        texts[nm] = (val or "").strip()
    kind = texts["kind"].lower()
    host = texts["host"].lower() or "clap"
    if action == "add" and kind and kind not in _SC_ADD_KINDS:
        return _sc_err(f"add kind must be one of {_SC_ADD_KINDS}",
                       action=action)
    if action == "set" and kind and kind not in _SC_SET_KINDS:
        return _sc_err(f"set kind must be one of {_SC_SET_KINDS}",
                       action=action)
    if action == "plugin":
        if kind and kind not in ("scan", "load"):
            return _sc_err("plugin kind must be scan or load",
                           action=action)
        if host not in ("clap", "vst3", "au"):
            return _sc_err("host must be clap, vst3 or au",
                           action=action)
        if kind == "load" and not texts["target"]:
            return _sc_err("plugin load needs target", action=action)
    if action in _SC_PATH_ACTIONS and not texts["path"]:
        return _sc_err(f"{action} needs a .scraft path",
                       action=action)
    if action in _SC_WRITE_ACTIONS and not texts["output"]:
        return _sc_err(f"{action} needs an output path",
                       action=action)
    if action == "add" and (kind or "track") == "clip" and (
            not track or not texts["source"]):
        return _sc_err("add clip needs track and source",
                       action=action)
    if action == "add" and kind == "note" and not track:
        return _sc_err("add note needs track", action=action)
    if action == "automate":
        if not track or not texts["points"]:
            return _sc_err("automate needs track and points",
                           action=action)
        try:
            for part in texts["points"].split(","):
                sample, sep, val = part.partition(":")
                if not sep or int(sample) < 0 \
                        or not math.isfinite(float(val)):
                    raise ValueError
        except ValueError:
            return _sc_err(
                'points must be "sample:value,..." with '
                "sample >= 0", action=action)
    if texts["home"]:
        base = os.path.realpath(
            os.path.join(texts["home"], "workspace"))
        for nm in ("path", "output", "source"):
            raw = texts[nm]
            if not raw:
                continue
            cand = raw if os.path.isabs(raw) else os.path.join(
                base, raw)
            cand = os.path.realpath(cand)
            if cand != base and not cand.startswith(base + os.sep):
                return _sc_err(f"{nm} path escapes the workspace",
                               action=action)
            texts[nm] = cand
    base_out = {"ok": True, "action": action,
                "provenance": _SC_PROVENANCE}
    if action in ("status", "home"):
        return {**base_out,
                "actions": list(SOUNDCRAFT_QUERY_ACTIONS),
                "kinds": [n for n, _ in _SC_KINDS],
                "hosts": [n for n, _ in _SC_HOSTS],
                "note": "inspect/mix read a .scraft; "
                        "create/add/set/automate/render write."}
    if action in ("actions", "kinds", "hosts"):
        src = {"actions": _SC_CATALOGUE, "kinds": _SC_KINDS,
               "hosts": _SC_HOSTS}[action]
        rows = [{"name": n, "detail": d} for n, d in src]
        page, meta = _sc_page(rows, limit, offset)
        return {**base_out, "catalogue": page, **meta}
    run = runner or (lambda kw: _soundcraft_run(**kw))
    organ_action = "inspect" if action in ("buses", "sources") \
        else action
    kw = {"action": organ_action, "path": texts["path"],
          "output": texts["output"], "title": texts["title"],
          "kind": kind, "name": texts["name"], "track": track,
          "node": node, "source": texts["source"], "start": start,
          "duration": duration, "pitch": pitch,
          "velocity": float(velocity), "value": float(value),
          "param": texts["param"] or "gain_db",
          "points": texts["points"], "host": host,
          "target": texts["target"], "bus": bus}
    try:
        res = run(kw)
    except FileNotFoundError as exc:
        return _sc_err(f"soundcraft {action}: {exc}",
                       kind="not_found", action=action)
    except ValueError as exc:
        return _sc_err(str(exc), action=action)
    except Exception as exc:  # noqa: BLE001 - honest upstream
        return _sc_err(f"soundcraft {action} failed: {exc}",
                       kind="upstream", action=action)
    if not isinstance(res, dict):
        return _sc_err(f"soundcraft {action} returned no result",
                       kind="upstream", action=action)
    if action in ("buses", "sources"):
        rows = [{"name": str(n)} for n in res.get(action) or []]
        page, meta = _sc_page(rows, limit, offset)
        return {**base_out, "items": page, **meta,
                "title": res.get("title", ""),
                "text": str(res.get("reply") or "")}
    if action == "plugin" and isinstance(res.get("plugins"), list):
        page, meta = _sc_page(res["plugins"], limit, offset)
        return {**base_out, **{k: v for k, v in res.items()
                               if k != "plugins"},
                "plugins": page, **meta,
                "text": str(res.get("reply") or "")}
    if not res.get("ok", True):
        return _sc_err(str(res.get("reply") or
                           f"soundcraft {action} failed"),
                       kind="upstream", action=action)
    return {**base_out,
            **{k: v for k, v in res.items() if k != "reply"},
            "text": str(res.get("reply") or "")}


def format_soundcraft_query(out):
    """Plain-words rendering, same on Telegram and WhatsApp."""
    if not out.get("ok"):
        return f"SoundCraft: {out.get('error', 'failed')}"
    action = out.get("action")
    if action in ("status", "home"):
        return ("SoundCraft: " + ", ".join(out["actions"])
                + ". Hosts: " + ", ".join(out["hosts"])
                + ". " + out["note"])
    if action in ("actions", "kinds", "hosts"):
        return "\n".join(f"{r['name']}: {r['detail']}"
                         for r in out["catalogue"]) \
            or "Nothing on this page."
    if action in ("buses", "sources"):
        return "\n".join(r["name"] for r in out["items"]) \
            or f"No {action} on this page."
    return out.get("text") or f"SoundCraft {action}: ok"
