"""Image-optimisation tool: the Squoosh rung for the brain.

"Compress this for WhatsApp" over the Studio — not a standalone
tool. The ``optimize`` action runs the codec ladder (Pillow
codecs first; ffmpeg AVIF / heif-enc where the box provides
them), measures every trial (bytes, dimensions held, PSNR where
actually computed) and recommends the best trial under the
target's constraint, with the full trial table shown. The organ
(:mod:`nomorals.media.imggen.optimize`) owns the ladder; the
Studio owns the document flow; this module is only the surface
between the brain and the Studio.

The optimised image is written as a Studio image document
(``<same stem>.json`` beside the file), so Studio work can
continue from it: more ops, undo, branch, re-render. The file's
actual on-disk size is reported, not the trial's measured size
(they agree; a mismatch is an error, never papered over).
``action=status`` reports which codec rungs this machine can
actually run and why the others are unavailable.

Wave 207 parity composition: ``optimize_query`` composes the
same organ exactly — no second ladder, codec table or store —
behind status/home/actions/targets/target/codecs/codec/rungs/
outputs/latest reads (paged, creating nothing) and measure/
optimize (POST-only, so photo paths never ride a query string).
The brain tool delegates to the same query, legacy shapes kept.
"""

from __future__ import annotations

import math
import os
import time
from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..media.imggen import ImgGenError
from ..media.imggen.optimize import (
    CODEC_EXT,
    CODEC_FORMAT,
    CODECS,
    TARGETS,
    document_from_report,
    optimize_image,
    optimize_status,
)

__all__ = [
    "OPTIMIZE_QUERY_ACTIONS",
    "format_optimize_query",
    "optimize_is_write",
    "optimize_query",
    "register",
]

OPTIMIZE_QUERY_ACTIONS = (
    "status", "home", "actions", "targets", "target", "codecs",
    "codec", "rungs", "outputs", "latest", "measure", "optimize")
_OPT_ALIASES = {"catalogue": "actions", "catalog": "actions",
                "list": "outputs", "last": "latest",
                "compress": "optimize", "shrink": "optimize",
                "trial": "measure", "trials": "measure",
                "rung": "rungs"}
_OPT_WRITE_ACTIONS = frozenset(("measure", "optimize"))
_OPT_SOURCE = (
    "Devon optimize organ (nomorals.media.imggen.optimize — "
    "the codec ladder over Pillow/ffmpeg/heif-enc rungs, "
    "measured trials with PSNR from decoded pixels, named "
    "targets with their basis stated, Studio document beside "
    "every optimised file in <home>/generations; provenance "
    "the owner's own photos, nothing faked)")
_OPT_RELEVANCE = {
    "query": ("actions", "targets", "codecs", "rungs", "outputs"),
    "target": ("target", "measure", "optimize"),
    "codec": ("codec",),
    "path": ("measure", "optimize"),
    "out": ("optimize",),
    "max_bytes": ("measure", "optimize"),
    "codecs": ("measure", "optimize"),
    "psnr_floor_db": ("measure", "optimize"),
}
_OPT_REQUIRED = {
    "target": ("target",), "codec": ("codec",),
    "measure": ("path",), "optimize": ("path",),
}


def optimize_is_write(action: Any) -> bool:
    """True when the action carries a photo path or writes
    (POST-only): measure runs the ladder over a named photo,
    optimize also writes the file and its Studio document."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _OPT_ALIASES.get(act, act) in _OPT_WRITE_ACTIONS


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
    ~/.nomorals (via the shared home_dir seam)."""
    from ..core.failure_store import home_dir

    if isinstance(home, (str, os.PathLike)) and str(home).strip():
        return str(home_dir(os.fspath(home)))
    from_context = _home_from_context(context)
    if from_context:
        return str(home_dir(from_context))
    return str(home_dir())


def _opt_err(message: str, kind: str = "bad_input",
             action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _OPT_SOURCE, **extra}
    out["reply"] = format_optimize_query(out)
    return out


def _opt_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _target_row(name: str) -> dict[str, Any]:
    spec = TARGETS[name]
    return {"name": name, "max_bytes": spec["max_bytes"],
            "max_long_edge": spec["max_long_edge"],
            "max_dim_sum": spec["max_dim_sum"],
            "preferred_codec": spec["preferred_codec"],
            "basis": spec["basis"]}


def _codec_row(name: str) -> dict[str, Any]:
    from ..media.imggen.optimize import _trial_plan

    qualities = [q for _c, q in _trial_plan([name])]
    return {"name": name, "ext": CODEC_EXT[name],
            "format": CODEC_FORMAT[name], "qualities": qualities,
            "lossless": None in qualities}


def _output_rows(home_path: str) -> list[dict[str, Any]]:
    """Optimised files in <home>/generations, newest first.
    Reads create nothing; a symlinked output is named damaged
    and never followed."""
    folder = Path(home_path) / "generations"
    if not folder.is_dir() or folder.is_symlink():
        return []
    exts = {ext: codec for codec, ext in CODEC_EXT.items()}
    rows: list[dict[str, Any]] = []
    try:
        entries = list(folder.iterdir())
    except OSError:
        return []
    for entry in entries:
        if not entry.name.startswith("optimized-"):
            continue
        codec = exts.get(entry.suffix.lower())
        if codec is None:
            continue
        try:
            stat = entry.lstat()
        except OSError:
            continue
        damaged = entry.is_symlink() or not entry.is_file()
        rows.append({
            "name": entry.name, "codec": codec,
            "bytes": stat.st_size, "modified_at": stat.st_mtime,
            "document": entry.with_suffix(".json").name,
            "has_document": os.path.lexists(
                entry.with_suffix(".json")),
            "damaged": damaged,
            **({"error": "symlinked output — never followed"}
               if entry.is_symlink() else
               {"error": "not a regular file"} if damaged
               else {}),
        })
    rows.sort(key=lambda r: (-r["modified_at"], r["name"]))
    return rows


def _classify(exc: ImgGenError) -> str:
    text = str(exc).lower()
    if "no such image" in text:
        return "not_found"
    if ("directory" in text or "symlink" in text
            or "no trial fits" in text
            or "could not load" in text
            or "overwrite" in text):
        return "refused"
    if ("cannot create" in text or "unavailable" in text
            or "not installed" in text or "no avif encoder" in text
            or "cannot be created" in text):
        return "unavailable"
    if "unknown" in text or "must be" in text or "empty" in text:
        return "bad_input"
    return "upstream"


def optimize_query(action: str = "status", *, query: str = "",
                   target: str = "", codec: str = "",
                   path: str = "", out: str = "",
                   max_bytes: Any = None, codecs: Any = None,
                   psnr_floor_db: Any = None, limit: Any = 20,
                   offset: Any = 0, home: Any = None,
                   context: Any = None) -> dict[str, Any]:
    """Compose the optimize organ exactly. ``limit``/``offset``
    page every list with count/total/has_more and no repeat or
    skip. ``max_bytes`` omitted = the target's budget, 0 = no
    cap. Validation runs before any file is touched."""
    if action is not None and not isinstance(action, str):
        return _opt_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _OPT_ALIASES.get(raw, raw)
    if action not in OPTIMIZE_QUERY_ACTIONS:
        return _opt_err(
            "unknown optimize_image action — one of "
            f"{', '.join(OPTIMIZE_QUERY_ACTIONS)}", action=action)
    for fname, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _opt_err(f"{fname} must be an integer",
                            action=action)
    if limit < 1 or offset < 0:
        return _opt_err("limit must be >= 1 and offset >= 0",
                        action=action)
    fields = {"query": query, "target": target, "codec": codec,
              "path": path, "out": out}
    for fname, value in fields.items():
        if value is not None and not isinstance(value, str):
            return _opt_err(f"{fname} must be a string",
                            action=action)
        fields[fname] = (value or "").strip()
    if home is not None and not (
            isinstance(home, (str, os.PathLike))
            and str(home).strip()):
        return _opt_err("home must be a path string", action=action)
    # Typed fields validate before anything is touched.
    if max_bytes is not None and (
            isinstance(max_bytes, bool)
            or not isinstance(max_bytes, int) or max_bytes < 0):
        return _opt_err(
            "max_bytes must be an integer >= 0 "
            "(0 = no cap, omitted = the target's budget)",
            action=action)
    if psnr_floor_db is not None and (
            isinstance(psnr_floor_db, bool)
            or not isinstance(psnr_floor_db, (int, float))
            or not math.isfinite(psnr_floor_db)
            or psnr_floor_db < 0):
        return _opt_err("psnr_floor_db must be a number >= 0",
                        action=action)
    wanted_codecs: list[str] | None = None
    if codecs is not None:
        if isinstance(codecs, (str, bytes)) or not isinstance(
                codecs, (list, tuple)):
            return _opt_err(
                "codecs must be a list of codec names, "
                f"one of {list(CODECS)}", action=action)
        if not codecs:
            return _opt_err(
                "codecs is empty — name at least one codec or "
                "omit it for the whole ladder", action=action)
        wanted_codecs = []
        for name in codecs:
            if not isinstance(name, str) or \
                    name.strip().lower() not in CODECS:
                return _opt_err(
                    "unknown codec; want one of "
                    f"{list(CODECS)}", action=action)
            clean = name.strip().lower()
            if clean not in wanted_codecs:
                wanted_codecs.append(clean)
    given = {"query": bool(fields["query"]),
             "target": bool(fields["target"]),
             "codec": bool(fields["codec"]),
             "path": bool(fields["path"]),
             "out": bool(fields["out"]),
             "max_bytes": max_bytes is not None,
             "codecs": codecs is not None,
             "psnr_floor_db": psnr_floor_db is not None}
    for fname, actions in _OPT_RELEVANCE.items():
        if given[fname] and action not in actions:
            return _opt_err(
                f"{fname} belongs to {'/'.join(actions)}; "
                f"{action} does not take it", action=action)
    for fname in _OPT_REQUIRED.get(action, ()):
        if not fields[fname]:
            if fname == "path":
                return _opt_err(
                    f"{action} needs a photo path — pass "
                    "path=<the saved photo>", action=action)
            return _opt_err(f"{action} needs {fname}=",
                            action=action)
    for fname in ("path", "out"):
        if "\x00" in fields[fname]:
            return _opt_err(f"{fname} must be a plain path",
                            action=action)
    want_target = fields["target"].lower()
    if action in ("measure", "optimize") and not want_target:
        want_target = "whatsapp"
    if want_target and want_target not in TARGETS:
        return _opt_err(
            "unknown optimize target; want one of "
            f"{sorted(TARGETS)}", action=action)
    want_codec = fields["codec"].lower()
    if want_codec and want_codec not in CODECS:
        return _opt_err(
            f"unknown codec; want one of {list(CODECS)}",
            action=action)
    if psnr_floor_db is not None and want_target != "smallest":
        return _opt_err(
            "psnr_floor_db belongs to target=smallest; "
            f"target={want_target} does not take it",
            action=action)

    home_path = _resolve_home(context, home)
    generations = str(Path(home_path) / "generations")
    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(OPTIMIZE_QUERY_ACTIONS),
        "post_only": [a for a in OPTIMIZE_QUERY_ACTIONS
                      if optimize_is_write(a)],
        "source": _OPT_SOURCE}
    q = fields["query"].lower()

    def _finish(out: dict[str, Any]) -> dict[str, Any]:
        out["reply"] = format_optimize_query(out)
        return out

    def _catalogue(rows: list[dict[str, Any]], key: str):
        rows = [r for r in rows if not q or q in " ".join(
            str(r.get(k, "")) for k in r).lower()]
        page, meta = _opt_page(rows, limit, offset)
        return _finish({**base, key: page, **meta})

    # Catalogue reads touch no file and create nothing.
    if action == "actions":
        return _catalogue(
            [{"name": a, "write": optimize_is_write(a)}
             for a in OPTIMIZE_QUERY_ACTIONS], "catalogue")
    if action == "targets":
        return _catalogue(
            [_target_row(name) for name in TARGETS], "targets")
    if action == "target":
        return _finish({**base, "target": _target_row(want_target)})
    if action == "codecs":
        return _catalogue(
            [_codec_row(name) for name in CODECS], "codecs")
    if action == "home":
        return _finish({**base, "home": home_path,
                        "generations": generations})
    if action in ("status", "rungs", "codec"):
        status = optimize_status()
        if action == "rungs":
            rows = [{"name": name,
                     "available": bool(info["available"]),
                     "reason": info["reason"]}
                    for name, info in sorted(
                        status["rungs"].items())]
            return _catalogue(rows, "rungs")
        if action == "codec":
            row = _codec_row(want_codec)
            row["rungs"] = [
                {"name": name,
                 "available": bool(info["available"]),
                 "reason": info["reason"]}
                for name, info in sorted(status["rungs"].items())
                if name.endswith(f"-{want_codec}")]
            return _finish({**base, "codec": row})
        rows = _output_rows(home_path)
        return _finish({
            **base, "home": home_path,
            "generations": generations,
            "outputs": len(rows),
            "damaged": sum(1 for r in rows if r["damaged"]),
            "targets": list(TARGETS), "codecs": list(CODECS),
            "rungs": status["rungs"],
            "available": status["available"],
            "unavailable": status["unavailable"],
            "ssim": status["ssim"]})
    if action in ("outputs", "latest"):
        rows = _output_rows(home_path)
        if action == "outputs":
            return _catalogue(rows, "outputs")
        healthy = [r for r in rows if not r["damaged"]]
        if not healthy:
            return _opt_err(
                "no optimised photos yet — compress one first",
                kind="not_found", action=action)
        return _finish({**base, "latest": healthy[0],
                        "generations": generations})

    # measure / optimize: the ladder over the named photo.
    src = os.path.expanduser(fields["path"])
    try:
        report = optimize_image(
            src, target=want_target, max_bytes=max_bytes,
            codecs=wanted_codecs,
            psnr_floor_db=(30.0 if psnr_floor_db is None
                           else float(psnr_floor_db)))
    except ImgGenError as exc:
        return _opt_err(str(exc), kind=_classify(exc),
                        action=action)
    except Exception as exc:  # noqa: BLE001 - named, not raised
        return _opt_err(f"optimize failed: {exc}",
                        kind="upstream", action=action)
    trials = [t.to_dict() for t in report.trials]
    page, meta = _opt_page(trials, limit, offset)
    recommended = (report.trials[report.recommended].to_dict()
                   if report.recommended is not None else None)
    closest = (report.trials[report.closest].to_dict()
               if report.closest is not None else None)
    shared: dict[str, Any] = {
        **base, "input": src, "target": report.target,
        "target_note": report.target_note,
        "source_bytes": report.source_bytes,
        "source_format": report.source_format,
        "width": report.width, "height": report.height,
        "fits": recommended is not None,
        "recommended": recommended, "closest": closest,
        "trials": page, **meta,
        "rungs_available": list(report.rungs_available),
        "rungs_unavailable": list(report.rungs_unavailable),
        "notes": list(report.notes), "table": report.format_table()}
    if action == "measure":
        return _finish(shared)

    if recommended is None:
        detail = ""
        if closest is not None:
            quality = closest["quality"]
            detail = (f" — closest is {closest['codec']} "
                      f"{'q' + str(quality) if quality is not None else 'lossless'} "
                      f"at {closest['bytes']} bytes")
        return _opt_err(
            f"no trial fits {report.target} "
            f"(budget {report.target_note}){detail}",
            kind="refused", action=action, **{
                k: shared[k] for k in (
                    "target", "target_note", "source_bytes",
                    "fits", "closest", "trials", "count",
                    "total", "has_more", "table")})
    best = report.trials[report.recommended]
    target_path = fields["out"]
    if not target_path:
        stamp = time.time_ns()
        target_path = str(
            Path(generations) / f"optimized-{stamp}")
    dest = Path(os.path.expanduser(target_path))
    if dest.suffix.lower() != CODEC_EXT[best.codec]:
        dest = dest.with_suffix(CODEC_EXT[best.codec])
    doc_path = dest.with_suffix(".json")
    for candidate in (dest, doc_path):
        if candidate.is_symlink():
            return _opt_err(
                "that output path is a symlink — refusing to "
                "write through it", kind="refused",
                action=action)
        if candidate.is_dir():
            return _opt_err(
                "that output path is a directory",
                kind="refused", action=action)
    try:
        same = dest.resolve() == Path(src).resolve()
    except OSError:
        same = False
    if same:
        return _opt_err(
            "that output would overwrite the source photo",
            kind="refused", action=action)
    try:
        from ..media.imggen.studio import Studio

        doc = document_from_report(report, max_bytes=max_bytes)
        dest.parent.mkdir(parents=True, exist_ok=True)
        paths = Studio().render_document(
            doc, save_to=str(dest),
            prompt=f"optimize for {report.target}")
        out_file = Path(paths[0])
        if out_file.is_symlink():
            return _opt_err(
                "that output path is a symlink — refusing to "
                "write through it", kind="refused",
                action=action)
        doc.save(doc_path)
        actual = out_file.stat().st_size
    except ImgGenError as exc:
        return _opt_err(str(exc), kind=_classify(exc),
                        action=action)
    except OSError as exc:
        return _opt_err(
            "that output cannot be written: "
            f"{exc.strerror or exc}", kind="unavailable",
            action=action)
    except Exception as exc:  # noqa: BLE001 - named, not raised
        return _opt_err(f"optimize failed: {exc}",
                        kind="upstream", action=action)
    if actual != best.size_bytes:
        return _opt_err(
            f"optimised file wrote {actual} bytes but the "
            f"winning trial measured {best.size_bytes} — "
            "refusing to report a size that is not on disk",
            kind="upstream", action=action)
    return _finish({**shared, "output": str(out_file),
                    "document": str(doc_path), "bytes": actual,
                    "written": True})


def format_optimize_query(out: dict[str, Any]) -> str:
    """The plain-words reply (TG/WA parity): one honest summary,
    sizes measured, basis named where it matters."""
    if not out.get("ok"):
        return f"optimize: {out.get('error') or 'failed'}"
    action = out.get("action")
    if action == "status":
        return (f"optimize ready — rungs available: "
                f"{', '.join(out.get('available') or []) or 'none'}; "
                f"{out.get('outputs', 0)} optimised photo(s) saved")
    if action == "home":
        return f"optimised photos live in {out.get('generations')}"
    if action == "actions":
        names = [r["name"] for r in out.get("catalogue") or []]
        return (f"optimize actions ({out.get('total', 0)}): "
                + ", ".join(names))
    if action == "targets":
        names = [r["name"] for r in out.get("targets") or []]
        return (f"optimize targets ({out.get('total', 0)}): "
                + ", ".join(names)
                + " — say compress this for WhatsApp, or name "
                  "another target")
    if action == "target":
        row = out.get("target") or {}
        cap = row.get("max_bytes") or "no cap"
        return (f"target {row.get('name')}: budget {cap} bytes"
                f" — {row.get('basis')}")
    if action == "codecs":
        names = [r["name"] for r in out.get("codecs") or []]
        return (f"optimize codecs ({out.get('total', 0)}): "
                + ", ".join(names))
    if action == "codec":
        row = out.get("codec") or {}
        rungs = ", ".join(
            f"{r['name']} {'ready' if r['available'] else 'absent'}"
            for r in row.get("rungs") or [])
        return f"codec {row.get('name')} ({row.get('ext')}): {rungs}"
    if action == "rungs":
        rows = out.get("rungs") or []
        return "codec rungs: " + ", ".join(
            f"{r['name']} {'ready' if r['available'] else 'absent'}"
            for r in rows)
    if action == "outputs":
        rows = out.get("outputs") or []
        if not rows:
            return "no optimised photos yet — compress one first"
        lines = [f"{out.get('total', 0)} optimised photo(s):"]
        for row in rows:
            lines.append(
                f"  {row['name']} — {row['bytes']} bytes"
                + (" (damaged: " + row.get("error", "") + ")"
                   if row.get("damaged") else ""))
        return "\n".join(lines)
    if action == "latest":
        row = out.get("latest") or {}
        return (f"latest optimised photo: {row.get('name')} — "
                f"{row.get('bytes')} bytes")
    if action in ("measure", "optimize"):
        best = out.get("recommended")
        if best is None:
            near = out.get("closest") or {}
            return (f"no trial fits {out.get('target')} — "
                    f"closest is {near.get('codec')} at "
                    f"{near.get('bytes')} bytes")
        quality = best.get("quality")
        label = (f"q{quality}" if quality is not None
                 else "lossless")
        verb = "optimised" if action == "optimize" else "measured"
        return (f"{verb} for {out.get('target')}: "
                f"{best.get('codec')} {label}, "
                f"{best.get('bytes')} bytes "
                f"(source {out.get('source_bytes')} bytes)")
    return "optimize: done"


_LEGACY_DROP = ("reply", "actions", "post_only", "source",
                "count", "total", "has_more", "fits", "closest",
                "rungs_available", "rungs_unavailable", "notes",
                "width", "height", "source_format", "written",
                "home", "generations", "outputs", "damaged",
                "targets", "codecs")


def register(registry: Any) -> None:
    """Attach the ``optimize_image`` tool."""
    context = registry.context

    @registry.register(
        "optimize_image",
        description=(
            "Optimise (compress) a photo for a destination: runs "
            "the codec ladder (JPEG, WebP, PNG, AVIF where the box "
            "provides it), measures every trial (bytes, dimensions, "
            "PSNR where actually computed) and saves the best trial "
            "under the target's constraint, as a Studio image "
            "document the owner can keep editing. Call this when "
            "the owner sends a photo and says 'compress this for "
            "WhatsApp', 'make this smaller', 'optimise this for "
            "the web' or 'shrink this'. action=optimize takes "
            "path=<the saved photo path>; target=whatsapp (default, "
            "~1 MB, longest edge 1920, JPEG preferred) | telegram "
            "(10 MB) | web (500 KB, WebP preferred) | archive (no "
            "cap, smallest lossless) | smallest (smallest file "
            "with PSNR >= 30 dB); max_bytes=<optional byte budget "
            "overriding the target's; 0 = no cap>; "
            "codecs=<optional list restricting the ladder>; "
            "out=<optional output path without an extension — "
            "the winning codec's extension is added; default is "
            "<home>/generations/optimized-<time>>. The answer "
            "carries the full trial table and names the "
            "recommended trial and the actual on-disk size. "
            "action=measure runs the ladder and writes nothing; "
            "action=status reports which codec rungs this "
            "machine can run and why the others are unavailable; "
            "targets/codecs/rungs/outputs/latest read the "
            "catalogues and saved optimised photos, paged."
        ),
        capability=Capability.MEDIA,
    )
    def optimize_image_tool(action: str = "optimize", path: str = "",
                            out: str = "", target: str = "whatsapp",
                            max_bytes: Any = None,
                            **kwargs: Any) -> dict[str, Any]:
        verb = str(action or "optimize").strip().lower()
        result = optimize_query(
            action, path=path, out=out,
            target=(target if verb in (
                "optimize", "measure", "target", "compress",
                "shrink", "trial", "trials") else ""),
            max_bytes=max_bytes, context=context, **kwargs)
        if not result.get("ok"):
            raise ValueError(result.get("error")
                             or "optimize failed")
        return {key: value for key, value in result.items()
                if key not in _LEGACY_DROP}
