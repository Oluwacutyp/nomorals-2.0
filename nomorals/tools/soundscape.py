"""Soundscape tool: ``soundscape`` — Devon's own MyNoise core.

She composes ambient sound herself: noise colours with measured
spectra (white flat, pink −3 dB/oct, brown −6 dB/oct, blue
+3 dB/oct, grey equal-loudness), binaural beats and drones, and
layered scenes (rain, forest, ocean, fire, cafe, night) — each on
ten sliders, with a hearing calibration, an animate drift, and named
mixes she remembers. Every stem is synthesised in code; no recording
is ever faked, and a render that cannot be built is refused in
words. The tool renders the WAV; the chat surface sends it.

Wave 205 composes the organ into one validated query surface —
``soundscape_query`` + ``format_soundscape_query`` — for endpoint /
brain / plain-words parity: status/home/actions/generators/presets/
sliders/bands/mixes/mix/hearing/latest reads paged, and parse/
render/save/tune/calibrate/tone/delete POST-only so natural words
and slider maps never ride a query string. Validation runs before
the store or any file is touched; catalogue reads touch nothing and
store reads create nothing. No such mix/generator/latest is
not_found, a damaged saved mix or symlinked store/output is
refused, a corrupt/unwritable store is unavailable, and caller
input is never echoed back in an error.
"""

from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any

from ..core.policy import Capability

__all__ = ["SOUNDSCAPE_QUERY_ACTIONS", "format_soundscape_query",
           "register", "soundscape_is_write", "soundscape_query"]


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
    ~/.nomorals — NM_HOME used to be ignored on every surface and
    a literal "~/.nomorals" became a directory named ~."""
    if isinstance(home, (str, os.PathLike)) and str(home).strip():
        return os.path.expanduser(os.fspath(home))
    from_context = _home_from_context(context)
    if from_context:
        return from_context
    from ..audio.soundscapes.store import default_home

    return default_home()


# ── soundscape_query: parity composition (Wave 205) ──────────
# Composes the soundscape organ exactly — the same GENERATORS /
# PRESETS catalogue, parse_soundscape_query, render_soundscape,
# render_tone and SoundscapeStore the brain tool, chat /soundscape
# and `nm soundscape` drive. No second catalogue, parser or store.

SOUNDSCAPE_QUERY_ACTIONS = (
    "status", "home", "actions", "generators", "presets",
    "sliders", "bands", "mixes", "mix", "hearing", "latest",
    "parse", "render", "save", "tune", "calibrate", "tone",
    "delete")
_SS_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "list": "generators", "show": "mix",
               "last": "latest", "remove": "delete",
               "play": "render", "calibration": "hearing"}
_SS_WRITE_ACTIONS = frozenset(
    ("parse", "render", "save", "tune", "calibrate", "tone",
     "delete"))
_SS_SOURCE = (
    "Devon soundscape organ (nomorals.audio.soundscapes — "
    "synthesised noise colours, binaural beats, drones and "
    "layered scenes on ten sliders, hearing calibration and "
    "named mixes in <home>/data/soundscapes.json, renders as "
    "stereo WAV under <home>/data/soundscapes; every stem "
    "synthesised in code, provenance synthesised, nothing faked)")
_SS_RELEVANCE = {
    "query": ("actions", "generators", "presets", "bands",
              "mixes", "parse", "render", "tune"),
    "name": ("mix", "render", "save", "tune", "delete"),
    "generator": ("sliders", "save"),
    "band": ("tune", "calibrate"),
    "sliders": ("render", "save"),
    "duration_s": ("render", "save", "tune"),
    "timer_min": ("render",),
    "animate": ("render", "save", "tune"),
    "db": ("tune", "calibrate"),
    "freq": ("tone",),
}
_SS_REQUIRED = {
    "sliders": ("generator",), "mix": ("name",),
    "parse": ("query",), "save": ("name", "generator"),
    "delete": ("name",),
}


def soundscape_is_write(action: Any) -> bool:
    """True when the action carries words/sliders or writes
    (POST-only): parse/render take natural words, save/tune/
    calibrate/delete change the store, tone renders a file."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _SS_ALIASES.get(act, act) in _SS_WRITE_ACTIONS


def _ss_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _SS_SOURCE, **extra}
    out["reply"] = format_soundscape_query(out)
    return out


def _ss_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _ss_number(value: Any, field: str) -> float:
    """A finite number: JSON/brain numbers and numeric strings
    (the legacy float() shape) pass; bools, NaN, inf and garbage
    refuse by field name, never echoing the value."""
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a number")
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            raise ValueError(f"{field} must be a number") from None
    if not isinstance(value, (int, float)) \
            or not math.isfinite(float(value)):
        raise ValueError(f"{field} must be a number")
    return float(value)


def _ss_bool(value: Any, field: str) -> bool | None:
    """True/false only: "false" is False (it used to be truthy),
    anything else refuses instead of coercing."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in (
            "true", "false"):
        return value.strip().lower() == "true"
    raise ValueError(f"{field} must be true or false")


def _ss_sliders(value: Any) -> dict[str, float] | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError(
            "sliders must be an object of label: dB")
    out: dict[str, float] = {}
    for key, raw in value.items():
        if isinstance(key, bool) or not isinstance(
                key, (str, int, float)):
            raise ValueError("slider labels must be strings")
        out[str(key).strip()] = _ss_number(raw, "slider value")
    return out


def _generator_row(spec: Any) -> dict[str, Any]:
    return {"id": spec.id, "name": spec.name, "kind": spec.kind,
            "sliders": list(spec.sliders),
            "defaults": [float(v) for v in spec.defaults],
            "description": spec.description,
            "params": dict(spec.params)}


def _mix_row(mix: dict[str, Any]) -> dict[str, Any]:
    """One saved mix as a row; a damaged mix is named damaged,
    never silently dropped or repaired by guessing."""
    from ..audio.soundscapes.generators import resolve_generator

    row: dict[str, Any] = {
        "name": mix.get("name"), "generator": mix.get("generator"),
        "animate": mix.get("animate", False),
        "duration_s": mix.get("duration_s", 60.0)}
    try:
        spec = resolve_generator(str(mix.get("generator") or ""))
    except ValueError:
        row["damaged"] = True
        row["error"] = "its generator no longer exists"
        return row
    saved = mix.get("sliders")
    if isinstance(saved, (str, bytes)) or not isinstance(
            saved, (list, tuple)) \
            or len(saved) != len(spec.sliders) \
            or any(isinstance(v, bool)
                   or not isinstance(v, (int, float))
                   or not math.isfinite(float(v)) for v in saved):
        row["damaged"] = True
        row["error"] = "its sliders do not match its generator"
        return row
    if not isinstance(row["animate"], bool) \
            or isinstance(row["duration_s"], bool) \
            or not isinstance(row["duration_s"], (int, float)) \
            or not math.isfinite(float(row["duration_s"])) \
            or float(row["duration_s"]) <= 0:
        row["damaged"] = True
        row["error"] = "its animate/duration is not usable"
        return row
    row["generator_name"] = spec.name
    row["sliders"] = {label: float(value) for label, value in
                      zip(spec.sliders, saved, strict=True)}
    return row


def soundscape_query(action: str = "status", *, query: str = "",
                     name: str = "", generator: str = "",
                     band: Any = None, sliders: Any = None,
                     duration_s: Any = None, timer_min: Any = None,
                     animate: Any = None, db: Any = None,
                     freq: Any = None, limit: Any = 20,
                     offset: Any = 0, home: Any = None,
                     context: Any = None) -> dict[str, Any]:
    """Compose the soundscape organ exactly. ``limit``/``offset``
    page every list with count/total/has_more and no repeat or
    skip."""
    from ..audio.soundscapes.engine import BAND_FREQS, SR, render_tone
    from ..audio.soundscapes.generators import (
        GENERATORS,
        PRESETS,
        parse_soundscape_query,
        resolve_generator,
    )
    from ..audio.soundscapes.render import render_soundscape
    from ..audio.soundscapes.store import SoundscapeStoreError, open_store

    if action is not None and not isinstance(action, str):
        return _ss_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _SS_ALIASES.get(raw, raw)
    if action not in SOUNDSCAPE_QUERY_ACTIONS:
        return _ss_err(
            "unknown soundscape action — one of "
            f"{', '.join(SOUNDSCAPE_QUERY_ACTIONS)}", action=action)
    for fname, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _ss_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _ss_err("limit must be >= 1 and offset >= 0",
                       action=action)
    fields = {"query": query, "name": name, "generator": generator}
    for fname, value in fields.items():
        if value is not None and not isinstance(value, str):
            return _ss_err(f"{fname} must be a string",
                           action=action)
        fields[fname] = (value or "").strip()
    if home is not None and not (
            isinstance(home, (str, os.PathLike))
            and str(home).strip()):
        return _ss_err("home must be a path string", action=action)
    # Typed numerics/bools/maps validate before anything is touched.
    try:
        nums: dict[str, float | None] = {}
        for fname, value in (("duration_s", duration_s),
                             ("timer_min", timer_min),
                             ("db", db), ("freq", freq)):
            nums[fname] = (_ss_number(value, fname)
                           if value is not None else None)
        animate_flag = _ss_bool(animate, "animate")
        slider_map = _ss_sliders(sliders)
        band_label = ""
        band_hz: float | None = None
        if band is not None and band != "":
            if isinstance(band, str) and band.strip() \
                    and not _is_number_text(band):
                band_label = band.strip()
            else:
                band_hz = _ss_number(band, "band")
                band_label = f"{band_hz:g} Hz"
    except ValueError as exc:
        return _ss_err(str(exc), action=action)
    if nums["duration_s"] is not None and nums["duration_s"] <= 0:
        return _ss_err("duration_s must be positive", action=action)
    if nums["timer_min"] is not None and nums["timer_min"] <= 0:
        return _ss_err("timer_min must be positive", action=action)
    given = {"query": bool(fields["query"]),
             "name": bool(fields["name"]),
             "generator": bool(fields["generator"]),
             "band": bool(band_label),
             "sliders": slider_map is not None,
             "duration_s": nums["duration_s"] is not None,
             "timer_min": nums["timer_min"] is not None,
             "animate": animate_flag is not None,
             "db": nums["db"] is not None,
             "freq": nums["freq"] is not None}
    for fname, actions in _SS_RELEVANCE.items():
        if given[fname] and action not in actions:
            return _ss_err(
                f"{fname} belongs to {'/'.join(actions)}; "
                f"{action} does not take it", action=action)
    for fname in _SS_REQUIRED.get(action, ()):
        if not fields[fname]:
            return _ss_err(f"{action} needs {fname}=", action=action)
    if action == "render" and not (fields["query"]
                                   or fields["name"]):
        return _ss_err(
            "render needs query= (a name, preset, saved mix or "
            "natural words like 'rain sounds, more thunder')",
            action=action)
    if action == "tune":
        if not (fields["name"] or fields["query"]):
            return _ss_err("tune needs name= (a mix or generator)",
                           action=action)
        if not band_label:
            return _ss_err("tune needs band= (a slider label)",
                           action=action)
        if nums["db"] is None:
            return _ss_err("tune needs db= (the change in dB)",
                           action=action)
    if action == "calibrate":
        if band_hz is None and not band_label:
            return _ss_err("calibrate needs band= (a band in Hz)",
                           action=action)
        if nums["db"] is None:
            return _ss_err("calibrate needs db= (the gain in dB)",
                           action=action)
        if band_hz is None:
            text = band_label.removesuffix(" Hz").strip()
            try:
                band_hz = _ss_number(text, "band")
            except ValueError:
                return _ss_err(
                    "calibrate band must be a band in Hz — try: "
                    + ", ".join(f"{f:g}" for f in BAND_FREQS),
                    action=action)
        if band_hz not in BAND_FREQS:
            return _ss_err(
                "that is not a calibration band — try: "
                + ", ".join(f"{f:g}" for f in BAND_FREQS),
                action=action)
    if action == "tone":
        if nums["freq"] is None:
            return _ss_err("tone needs freq= (Hz)", action=action)
        if nums["freq"] <= 0 or nums["freq"] > SR / 2:
            return _ss_err(
                f"tone freq must be above 0 and at most {SR / 2:g} Hz",
                action=action)
    spec = None
    if fields["generator"]:
        try:
            spec = resolve_generator(fields["generator"])
        except ValueError:
            return _ss_err(
                "no such generator — try: "
                + ", ".join(sorted(GENERATORS)), action=action)
    if action == "save" and slider_map:
        unknown = [k for k in slider_map
                   if _slider_label(k, spec) not in spec.sliders]
        if unknown:
            return _ss_err(
                f"that is not a slider of {spec.name} — try: "
                + ", ".join(spec.sliders), action=action)

    home_path = _resolve_home(context, home)
    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(SOUNDSCAPE_QUERY_ACTIONS),
        "post_only": [a for a in SOUNDSCAPE_QUERY_ACTIONS
                      if soundscape_is_write(a)],
        "source": _SS_SOURCE}
    q = fields["query"].lower()

    def _catalogue(rows: list[dict[str, Any]], key: str):
        rows = [r for r in rows if not q or q in " ".join(
            str(r.get(k, "")) for k in r).lower()]
        page, meta = _ss_page(rows, limit, offset)
        out = {**base, key: page, **meta}
        out["reply"] = format_soundscape_query(out)
        return out

    # Catalogue reads touch no store and no file.
    if action == "actions":
        return _catalogue(
            [{"name": a, "write": soundscape_is_write(a)}
             for a in SOUNDSCAPE_QUERY_ACTIONS], "catalogue")
    if action == "generators":
        return _catalogue(
            [_generator_row(s) for s in GENERATORS.values()],
            "generators")
    if action == "presets":
        rows = []
        for preset_name in sorted(PRESETS):
            preset = PRESETS[preset_name]
            pspec = GENERATORS[preset["generator"]]
            rows.append({
                "name": preset_name, "generator": pspec.id,
                "generator_name": pspec.name,
                "sliders": {label: float(value) for label, value
                            in zip(pspec.sliders,
                                   preset["sliders"], strict=True)},
                "animate": bool(preset.get("animate", False)),
                "duration_s": float(preset.get("duration_s", 60.0))})
        return _catalogue(rows, "presets")
    if action == "sliders":
        rows = [{"generator": spec.id, "label": label,
                 "default_db": float(spec.defaults[idx])}
                for idx, label in enumerate(spec.sliders)]
        return _catalogue(rows, "sliders")
    if action == "bands":
        return _catalogue(
            [{"freq": f, "label": f"{f:g} Hz"} for f in BAND_FREQS],
            "bands")
    if action == "home":
        out = {**base, "home": home_path,
               "store": str(Path(home_path) / "data"
                            / "soundscapes.json"),
               "renders_dir": str(Path(home_path) / "data"
                                  / "soundscapes"),
               "note": "mixes, hearing and the last render live "
                       "in data/soundscapes.json; rendered WAVs "
                       "land in data/soundscapes — give me a "
                       "name like rain, sleep or brown noise and "
                       "I will render it"}
        out["reply"] = format_soundscape_query(out)
        return out
    if action == "parse":
        parsed = parse_soundscape_query(fields["query"])
        if not parsed.get("generator"):
            return _ss_err(
                "no soundscape in those words — try rain, forest, "
                "cafe, brown noise or a preset like sleep",
                kind="not_found", action=action)
        out = {**base, "parsed": parsed,
               "generator": _generator_row(
                   GENERATORS[parsed["generator"]])}
        out["reply"] = format_soundscape_query(out)
        return out
    if action == "tone":
        try:
            path = render_tone(nums["freq"], duration_s=2.0)
        except ValueError as exc:
            return _ss_err(str(exc), action=action)
        except OSError as exc:
            return _ss_err(f"calibration tone unavailable: {exc}",
                           kind="unavailable", action=action)
        out = {**base, "path": path, "freq": nums["freq"],
               "duration_s": 2.0}
        out["reply"] = format_soundscape_query(out)
        return out

    # Everything below reads (or writes) the store exactly once.
    try:
        store = open_store(home_path)
    except SoundscapeStoreError as exc:
        kind = "refused" if "symlink" in str(exc) else "unavailable"
        return _ss_err(str(exc), kind=kind, action=action)
    except (OSError, ValueError) as exc:
        return _ss_err(f"soundscape store unavailable: {exc}",
                       kind="unavailable", action=action)

    def _store_write(fn):
        try:
            return fn()
        except SoundscapeStoreError as exc:
            kind = ("refused" if "symlink" in str(exc)
                    else "unavailable")
            return _ss_err(str(exc), kind=kind, action=action)
        except ValueError as exc:
            return _ss_err(str(exc), action=action)

    try:
        if action == "status":
            mixes = store.list_mixes()
            last = store.last()
            out = {**base, "home": home_path,
                   "generators": len(GENERATORS),
                   "presets": len(PRESETS), "mixes": len(mixes),
                   "mix_names": mixes,
                   "hearing_bands": len(store.hearing()),
                   "latest": (last.get("name")
                              if isinstance(last, dict) else None)}
            out["reply"] = format_soundscape_query(out)
            return out
        if action == "mixes":
            rows = []
            for mix_name in store.list_mixes():
                mix = store.load_mix(mix_name)
                if mix is not None:
                    rows.append(_mix_row(mix))
            return _catalogue(rows, "mixes")
        if action == "mix":
            mix = store.load_mix(fields["name"])
            if mix is None:
                return _ss_err(
                    "no saved mix by that name — ask for mixes to "
                    "see the saved ones", kind="not_found",
                    action=action)
            row = _mix_row(mix)
            if row.get("damaged"):
                return _ss_err(
                    f"saved mix “{row['name']}” is damaged — "
                    f"{row['error']}; save it again to repair it",
                    kind="refused", action=action, mix=row)
            out = {**base, "mix": row, "name": row["name"]}
            out["reply"] = format_soundscape_query(out)
            return out
        if action == "hearing":
            rows = [{"freq": f, "label": f"{f:g} Hz",
                     "gain_db": store.hearing().get(f, 0.0),
                     "calibrated": f in store.hearing()}
                    for f in BAND_FREQS]
            return _catalogue(rows, "hearing")
        if action == "latest":
            last = store.last()
            if not last:
                return _ss_err(
                    "nothing rendered yet — ask for a soundscape "
                    "first", kind="not_found", action=action)
            receipt = {k: last[k] for k in (
                "generator", "name", "path", "render_hash", "peak",
                "rms", "duration_s", "sample_rate", "animate",
                "hearing_applied", "sliders", "reply")
                if k in last}
            out = {**base, "latest": receipt,
                   "name": receipt.get("name")}
            out["reply"] = format_soundscape_query(out)
            return out
        if action == "save":
            given = {_slider_label(k, spec): v
                     for k, v in (slider_map or {}).items()}
            values = [given.get(label, float(spec.defaults[idx]))
                      for idx, label in enumerate(spec.sliders)]
            result = _store_write(lambda: store.save_mix(
                fields["name"], spec.id, tuple(values),
                animate=bool(animate_flag),
                duration_s=(nums["duration_s"]
                            if nums["duration_s"] is not None
                            else 60.0)))
            if isinstance(result, dict):
                return result
            out = {**base, "name": fields["name"],
                   "generator": spec.id,
                   "mix": _mix_row(store.load_mix(fields["name"])),
                   "written": True}
            out["reply"] = format_soundscape_query(out)
            return out
        if action == "delete":
            mix = store.load_mix(fields["name"])
            if mix is None:
                return _ss_err(
                    "no saved mix by that name — ask for mixes to "
                    "see the saved ones", kind="not_found",
                    action=action)
            result = _store_write(
                lambda: store.delete_mix(fields["name"]))
            if isinstance(result, dict):
                return result
            out = {**base, "name": mix.get("name"),
                   "deleted": True, "written": True}
            out["reply"] = format_soundscape_query(out)
            return out
        if action == "calibrate":
            result = _store_write(lambda: store.set_hearing_band(
                band_hz, nums["db"]))
            if isinstance(result, dict):
                return result
            out = {**base, "band": band_hz, "db": nums["db"],
                   "hearing": {f"{f:g} Hz": g for f, g in
                               sorted(store.hearing().items())},
                   "written": True}
            out["reply"] = format_soundscape_query(out)
            return out
        if action == "tune":
            target = fields["name"] or fields["query"]
            mix = store.load_mix(target)
            if mix is not None:
                row = _mix_row(mix)
                if row.get("damaged"):
                    return _ss_err(
                        f"saved mix “{row['name']}” is damaged — "
                        f"{row['error']}; save it again to repair "
                        "it", kind="refused", action=action)
                tspec = resolve_generator(str(mix["generator"]))
                if band_label not in tspec.sliders:
                    return _ss_err(
                        f"that is not a slider of “{row['name']}” "
                        f"— try: {', '.join(tspec.sliders)}",
                        action=action)
                values = [float(v) for v in mix["sliders"]]
                idx = tspec.sliders.index(band_label)
                values[idx] = max(-30.0, min(
                    12.0, values[idx] + nums["db"]))
                result = _store_write(lambda: store.save_mix(
                    mix["name"], tspec.id, tuple(values),
                    animate=(animate_flag if animate_flag is not None
                             else bool(mix.get("animate", False))),
                    duration_s=(nums["duration_s"]
                                if nums["duration_s"] is not None
                                else float(mix.get("duration_s",
                                                   60.0)))))
                if isinstance(result, dict):
                    return result
                out = {**base, "name": mix["name"],
                       "generator": tspec.id, "band": band_label,
                       "db": values[idx],
                       "mix": _mix_row(
                           store.load_mix(mix["name"])),
                       "written": True}
                out["reply"] = format_soundscape_query(out)
                return out
            # A preset tunes the preset (its sliders/duration), a
            # generator tunes its defaults — never a silent swap.
            preset_name = target.lower() if target.lower() in PRESETS \
                else None
            try:
                tspec = resolve_generator(target)
            except ValueError:
                return _ss_err(
                    "no mix, preset or generator by that name — "
                    "try: " + ", ".join(sorted(GENERATORS)),
                    kind="not_found", action=action)
            if band_label not in tspec.sliders:
                return _ss_err(
                    f"that is not a slider of {tspec.name} — try: "
                    + ", ".join(tspec.sliders), action=action)
            receipt = render_soundscape(
                home_path, preset_name or tspec.id,
                duration_s=nums["duration_s"],
                animate=animate_flag,
                adjust={band_label: nums["db"]})
            return _render_out(base, receipt, action)
        if action == "render":
            text = fields["query"] or fields["name"]
            mix = store.load_mix(text)
            if mix is not None:
                row = _mix_row(mix)
                if row.get("damaged"):
                    return _ss_err(
                        f"saved mix “{row['name']}” is damaged — "
                        f"{row['error']}; save it again to repair "
                        "it", kind="refused", action=action)
                # Explicit overrides apply to a saved mix too —
                # they used to be silently ignored.
                receipt = render_soundscape(
                    home_path, text,
                    duration_s=nums["duration_s"],
                    timer_min=nums["timer_min"],
                    animate=animate_flag, sliders=slider_map)
                return _render_out(base, receipt, action)
            if text.lower() in PRESETS:
                # An exact preset renders the preset — its sliders,
                # duration and animate — not the bare generator.
                receipt = render_soundscape(
                    home_path, text.lower(),
                    duration_s=nums["duration_s"],
                    timer_min=nums["timer_min"],
                    animate=animate_flag, sliders=slider_map)
                return _render_out(base, receipt, action)
            parsed = parse_soundscape_query(text)
            if not parsed.get("generator"):
                return _ss_err(
                    "no soundscape by that name — try rain, "
                    "forest, cafe, brown noise or a preset like "
                    "sleep", kind="not_found", action=action)
            duration = nums["duration_s"]
            timer = nums["timer_min"]
            if timer is None and parsed.get("timer_min") is not None:
                timer = float(parsed["timer_min"])
            animate_value = animate_flag
            if animate_value is None:
                animate_value = parsed.get("animate")
            receipt = render_soundscape(
                home_path, parsed["generator"],
                duration_s=duration, timer_min=timer,
                animate=animate_value, sliders=slider_map,
                adjust=dict(parsed.get("adjust") or {}))
            return _render_out(base, receipt, action)
    except SoundscapeStoreError as exc:
        kind = "refused" if "symlink" in str(exc) else "unavailable"
        return _ss_err(str(exc), kind=kind, action=action)
    except ValueError as exc:
        message = str(exc)
        if "symlink" in message or "capped at" in message:
            kind = "refused"
        elif "must be" in message or "not a slider" in message:
            kind = "bad_input"
        else:
            kind = "bad_input"
        return _ss_err(message, kind=kind, action=action)
    except OSError as exc:
        return _ss_err(f"soundscape unavailable: {exc}",
                       kind="unavailable", action=action)
    except Exception as exc:  # noqa: BLE001 — honest upstream
        return _ss_err(f"soundscape {action} failed: {exc}",
                       kind="upstream", action=action)
    return _ss_err("unhandled soundscape action", action=action)


def _is_number_text(text: str) -> bool:
    try:
        return math.isfinite(float(text.strip()))
    except ValueError:
        return False


def _slider_label(key: str, spec: Any) -> str:
    """Normalise a numeric band key ("1000", 1000) to its label."""
    if key in spec.sliders:
        return key
    try:
        value = float(key)
    except (TypeError, ValueError):
        return key
    label = f"{value:g} Hz"
    return label if label in spec.sliders else key


def _render_out(base: dict[str, Any], receipt: dict[str, Any],
                action: str) -> dict[str, Any]:
    if not receipt.get("ok"):
        message = str(receipt.get("error") or "render failed")
        kind = ("refused" if "damaged" in message
                or "not a slider" in message else "bad_input")
        if "not a slider" in message:
            kind = "bad_input"
        return _ss_err(message, kind=kind, action=action)
    out = {**base, **receipt, "written": True}
    # The organ's own reply is the plain-words receipt.
    out["reply"] = receipt.get("reply") \
        or format_soundscape_query(out)
    return out


def format_soundscape_query(out: dict[str, Any]) -> str:
    """Plain-words reply for TG/WA — no markup, tap-readable."""
    if not isinstance(out, dict):
        return "Soundscape: no result."
    if not out.get("ok"):
        return f"Soundscape: {out.get('error') or 'failed'}"
    action = out.get("action", "status")
    if action == "home":
        return (f"Soundscape home: {out.get('home')}"
                f"\n{out.get('note', '')}")
    if action == "status":
        mixes = out.get("mix_names") or []
        return (f"Soundscape: {out.get('generators', 0)} "
                f"generators, {out.get('presets', 0)} presets, "
                f"{out.get('mixes', 0)} saved mix(es)"
                + (f" ({', '.join(mixes)})" if mixes else "")
                + f", {out.get('hearing_bands', 0)} hearing "
                  "band(s) calibrated"
                + (f", latest {out['latest']}"
                   if out.get("latest") else "")
                + "\nSay rain, sleep or brown noise and I will "
                  "render it.")
    if action == "mix":
        mix = out.get("mix") or {}
        sliders = ", ".join(
            f"{k} {v:+.1f} dB"
            for k, v in (mix.get("sliders") or {}).items())
        return (f"Mix “{mix.get('name')}” — "
                f"{mix.get('generator_name') or mix.get('generator')}"
                f", {float(mix.get('duration_s') or 0):.0f}s"
                + (", animated" if mix.get("animate") else "")
                + (f"\n{sliders}" if sliders else ""))
    if action == "latest":
        latest = out.get("latest") or {}
        return (latest.get("reply")
                or f"Latest soundscape: {latest.get('name')}")
    if action == "parse":
        parsed = out.get("parsed") or {}
        gen = out.get("generator") or {}
        bits = [f"Soundscape words: {gen.get('name')}"]
        if parsed.get("preset"):
            bits.append(f"preset {parsed['preset']}")
        if parsed.get("adjust"):
            bits.append("adjust " + ", ".join(
                f"{k} {v:+.1f} dB"
                for k, v in sorted(parsed["adjust"].items())))
        if parsed.get("timer_min"):
            bits.append(f"timer {parsed['timer_min']:g} min")
        return " — ".join(bits) + "."
    if action == "render":
        return out.get("reply") or "Soundscape rendered."
    if action == "save":
        mix = out.get("mix") or {}
        return (f"Saved mix “{out.get('name')}” — "
                f"{mix.get('generator_name') or out.get('generator')}"
                ". Say its name and I will render it.")
    if action == "delete":
        return f"Deleted mix “{out.get('name')}”."
    if action == "tune":
        if out.get("band") and out.get("mix"):
            return (f"“{out.get('name')}”: {out['band']} "
                    f"{float(out.get('db') or 0):+.1f} dB")
        return out.get("reply") or "Soundscape tuned."
    if action == "calibrate":
        return (f"Hearing: {float(out.get('band') or 0):g} Hz "
                f"{float(out.get('db') or 0):+.1f} dB — applied "
                "to every render from now on.")
    if action == "tone":
        return (f"Calibration tone — "
                f"{float(out.get('freq') or 0):g} Hz.")
    for key, label in (("catalogue", "actions"),
                       ("generators", "generators"),
                       ("presets", "presets"),
                       ("sliders", "sliders"),
                       ("bands", "bands"),
                       ("mixes", "saved mixes"),
                       ("hearing", "hearing bands")):
        if key in out and isinstance(out[key], list):
            rows = out[key]
            lines = [f"Soundscape {label}: "
                     f"{out.get('count', 0)} of "
                     f"{out.get('total', 0)}"
                     + (" (more — ask for the next page)"
                        if out.get("has_more") else "")]
            for row in rows:
                if not isinstance(row, dict):
                    lines.append(f"• {row}")
                elif key == "generators":
                    lines.append(
                        f"• {row.get('name')} ({row.get('id')}) — "
                        f"{row.get('description', '')}")
                elif key == "presets":
                    lines.append(
                        f"• {row.get('name')} — "
                        f"{row.get('generator_name')}, "
                        f"{float(row.get('duration_s') or 0):.0f}s")
                elif key == "sliders":
                    lines.append(
                        f"• {row.get('label')} "
                        f"{float(row.get('default_db') or 0):+.1f} dB")
                elif key == "bands":
                    lines.append(f"• {row.get('label')}")
                elif key == "mixes":
                    lines.append(
                        f"• {row.get('name')} — "
                        f"{row.get('generator_name') or row.get('generator')}"
                        + (" (damaged)" if row.get("damaged")
                           else ""))
                elif key == "hearing":
                    lines.append(
                        f"• {row.get('label')} "
                        f"{float(row.get('gain_db') or 0):+.1f} dB"
                        + ("" if row.get("calibrated")
                           else " (not calibrated)"))
                else:
                    lines.append(
                        f"• {row.get('name')}"
                        + (" (write)" if row.get("write") else ""))
            if not rows:
                lines.append("• none yet")
            return "\n".join(lines)
    return f"Soundscape {action}: done."


def register(registry: Any) -> None:
    """Attach the ``soundscape`` tool to a registry."""
    context = registry.context

    @registry.register(
        "soundscape",
        description=(
            "Compose and render an ambient soundscape — noise colours "
            "(white, pink, brown, grey, blue), binaural beats, drones, "
            "and layered scenes (rain, forest, ocean, fire, cafe, "
            "night) — each on ten sliders, with a hearing calibration "
            "and named mixes. action=<render|list|mixes|save|tune|"
            "calibrate|tone>; render takes query=<name, preset or "
            "natural words like 'rain sounds, more thunder'>, "
            "duration_s=<seconds, unlimited unless NM_AUDIO_SOUNDSCAPE_MAX_DURATION_S set>, timer_min=<minutes>, "
            "animate=<true|false>; list returns the generators, "
            "presets and saved mixes; save takes name=<mix name> and "
            "generator=<id> with sliders=<label: dB, ...>; tune takes "
            "name=<mix or generator>, band=<slider label> and "
            "db=<change in dB>; calibrate takes band=<Hz> and "
            "db=<gain>; tone takes freq=<Hz> and renders a calibration "
            "tone. Returns ok, the render receipt (path, render_hash, "
            "peak, rms, duration_s, reply) or error. An unknown "
            "generator or layer is refused honestly, never invented."
        ),
        capability=Capability.MEDIA,
    )
    def soundscape_tool(
        query: str = "",
        action: str = "render",
        name: str = "",
        generator: str = "",
        duration_s: Any = None,
        timer_min: Any = None,
        animate: Any = None,
        sliders: Any = None,
        band: str = "",
        db: Any = None,
        freq: Any = None,
    ) -> dict[str, Any]:
        # Brain parity: the same validated query the endpoint
        # drives, with the legacy reply shapes preserved. Legacy
        # raise points (missing/invalid save/tune/calibrate/tone
        # input) still raise ValueError; render/list/mixes errors
        # still come back as {ok: False, error}.
        if action is not None and not isinstance(action, str):
            raise ValueError("action must be a string")
        act = str(action or "render").strip().lower()
        if act == "list":
            gens = soundscape_query("generators", context=context,
                                    limit=1000000)
            presets = soundscape_query("presets", context=context,
                                       limit=1000000)
            mixes = soundscape_query("mixes", context=context,
                                     limit=1000000)
            for out in (gens, presets, mixes):
                if not out.get("ok"):
                    return {"ok": False,
                            "error": out.get("error")}
            mix_names = [r["name"] for r in mixes["mixes"]]
            return {"ok": True,
                    "generators": [
                        {"id": r["id"], "name": r["name"],
                         "kind": r["kind"], "sliders": r["sliders"],
                         "description": r["description"]}
                        for r in gens["generators"]],
                    "presets": [r["name"] for r in presets["presets"]],
                    "mixes": mix_names,
                    "reply": ("generators: "
                              + ", ".join(sorted(
                                  r["id"]
                                  for r in gens["generators"]))
                              + ". presets: "
                              + ", ".join(sorted(
                                  r["name"]
                                  for r in presets["presets"]))
                              + (". mixes: " + ", ".join(mix_names)
                                 if mix_names else ""))}
        if act == "mixes":
            out = soundscape_query("mixes", context=context,
                                   limit=1000000)
            if not out.get("ok"):
                return {"ok": False, "error": out.get("error")}
            mix_names = [r["name"] for r in out["mixes"]]
            return {"ok": True, "mixes": mix_names,
                    "reply": ("saved mixes: " + ", ".join(mix_names)
                              if mix_names
                              else "no saved mixes yet")}
        if act not in ("render", "save", "tune", "calibrate",
                       "tone"):
            raise ValueError(
                "unknown soundscape action — one of render, list, "
                "mixes, save, tune, calibrate, tone")
        if act == "save" and not generator and query:
            generator, query = query, ""
        out = soundscape_query(
            act, query=query, name=name, generator=generator,
            band=band, sliders=sliders, duration_s=duration_s,
            timer_min=timer_min, animate=animate, db=db, freq=freq,
            context=context, limit=1000000)
        if not out.get("ok"):
            message = str(out.get("error") or "soundscape failed")
            # Legacy: save/tune input errors raised; calibrate's
            # unknown band and render failures returned a dict.
            if act in ("save", "tune", "tone"):
                raise ValueError(message)
            if act == "calibrate" and "not a calibration band" \
                    not in message:
                raise ValueError(message)
            return {"ok": False, "error": message}
        if act == "render":
            return {k: out[k] for k in (
                "ok", "generator", "name", "path", "render_hash",
                "peak", "rms", "duration_s", "sample_rate",
                "animate", "hearing_applied", "reply", "sliders")
                if k in out}
        if act == "save":
            mix = out.get("mix") or {}
            return {"ok": True, "name": out["name"],
                    "generator": out["generator"],
                    "reply": f"saved mix “{out['name']}” — "
                             f"{mix.get('generator_name')}"}
        if act == "tune" and out.get("mix"):
            return {"ok": True, "name": out["name"],
                    "reply": f"“{out['name']}”: {out['band']} "
                             f"{float(out['db']):+.1f} dB"}
        if act == "tune":
            return {k: out[k] for k in (
                "ok", "generator", "name", "path", "render_hash",
                "peak", "rms", "duration_s", "sample_rate",
                "animate", "hearing_applied", "reply", "sliders")
                if k in out}
        if act == "calibrate":
            return {"ok": True, "band": out["band"],
                    "db": out["db"],
                    "reply": (f"hearing: {out['band']:g} Hz "
                              f"{out['db']:+.1f} dB — applied to "
                              f"every render from now on")}
        # tone
        return {"ok": True, "path": out["path"],
                "freq": out["freq"],
                "reply": f"calibration tone — {out['freq']:g} Hz"}
