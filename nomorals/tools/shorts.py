"""Short-video factory tool — MoneyPrinterTurbo shape, Devon organs.

``make_short``: topic in, finished narrated vertical short out. The
brain writes the script (no LLM key), Edge TTS speaks it (free, no
key; catalogue voice when edge is down), stock footage fills the
scenes when Pexels/Pixabay keys are set (generated stills otherwise),
Whisper re-times the captions when faster-whisper is installed. The
publish rung posts the finished short through the factory's own
publisher organ (``agents.shorts_publisher.publish_video`` — official
APIs, OAuth-configured only). Every rung reports honestly in the
returned dict.

Wave 203 composes the organ into one validated query surface —
``shorts_query`` + ``format_shorts_query`` — for endpoint / brain /
plain-words parity: status/home/actions/niches/styles/footage/
voices/platforms/jobs/latest/show/rungs reads paged, and
plan/make/publish POST-only so a topic or a video path never rides
a query string. Validation runs before the job store, any file or
any render/publish rung is touched; no job/file is not_found, a
job with no run yet is refused, an unwritable store is
unavailable, a failed render/publish is upstream.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from ..media.contentops.factory import make_short as _make_short

__all__ = ["register", "make_short", "SHORTS_QUERY_ACTIONS",
           "shorts_is_write", "shorts_query",
           "format_shorts_query"]


def make_short(topic: str, niche: str = "did_you_know",
               style: str = "", footage: str = "auto",
               voice: str = "edge", publish: str = "") -> dict[str, Any]:
    """Make a finished narrated vertical short from a topic.

    Args:
        topic: what the short is about (required).
        niche: script/visual voice — did_you_know, motivation,
            finance_facts, horror_stories, reddit_stories, sports_edits,
            anime_edits.
        style: edit style preset ("" = niche default).
        footage: "auto" (stock when configured, stills otherwise),
            "stock" (stock first, stills on miss), "stills" (generated
            stills only).
        voice: "edge" (free Edge TTS first, catalogue on failure) or
            "catalogue" (niche voice catalogue only).
        publish: "" (no post) or one of youtube, tiktok, x, instagram,
            facebook — official APIs, OAuth-configured only; a failed
            post is reported, never faked.
    Returns:
        {"ok", "path", "run_id", "job_id", "rungs", "notes"} — every
        rung named honestly (script, voiceover, visuals, captions,
        music, publish).
    """
    # Brain parity: the same validated query the endpoint drives,
    # in the tool's long-standing shape.
    result = shorts_query(
        "make", topic=topic, niche=niche, style=style,
        footage=footage, voice=voice, limit=1000000)
    rungs = dict(result.get("rungs") or {})
    notes = list(result.get("notes") or [])
    if not result.get("ok"):
        rungs["publish"] = "skipped (render failed)"
        return {"ok": False, "error": result.get("error", ""),
                "error_kind": result.get("error_kind", ""),
                "run_id": result.get("run_id", ""),
                "job_id": result.get("job_id", ""),
                "rungs": rungs, "notes": notes}
    out = {"ok": True, "path": result.get("path", ""),
           "run_id": result.get("run_id", ""),
           "job_id": result.get("job_id", ""),
           "rungs": rungs, "notes": notes}
    if publish:
        # The publish step lives here, not in the L4 factory: this
        # tool surface is pinned L5, same layer as the publisher
        # organ. It goes through the same composed query, so an
        # unknown platform is reported in the publish rung exactly
        # as before — never faked as posted.
        pub = shorts_query("publish", path=out["path"],
                           platform=publish)
        if pub.get("ok"):
            rungs["publish"] = "posted"
            notes.append(f"posted to {publish}")
        else:
            reason = pub.get("error", "")
            rungs["publish"] = f"not posted: {reason}"
            notes.append(f"publish skipped: {reason}")
    else:
        rungs["publish"] = "skipped (no platform asked)"
    out["rungs"] = rungs
    out["notes"] = notes
    return out


def register(registry: Any) -> None:
    """Register the shorts factory tool."""
    registry.register(
        "make_short",
        make_short,
        description=(
            "Make a finished narrated vertical short from a topic: the "
            "brain writes the script, Edge TTS (free, no key) speaks "
            "it, stock footage fills the scenes when Pexels/Pixabay "
            "keys are set (generated stills otherwise), Whisper "
            "re-times the captions, and the publish rung posts it when "
            "a platform's OAuth is configured. Returns ok/path/run_id/"
            "job_id/rungs/notes with every rung named honestly."),
        # Max rung is the publish post (social.post); rendering
        # alone is media.gen via the "*" fallback narrowing.
        capability="social.post",
        action_capabilities={"@publish": "social.post",
                             "*": "media.gen"},
        examples=[
            'make_short("why the brain deletes most of what you see")',
            'make_short("compound interest", niche="finance_facts", '
            'footage="stills")',
            'make_short("a ghost story", niche="horror_stories", '
            'publish="tiktok")',
        ],
    )


# ── shorts_query: parity composition (Wave 203) ───────────────
# Composes the shorts factory exactly — the same ShortPipeline
# job store, niche/style catalogues, factory render and publisher
# organ the brain tool drives. No second store or parser.
# Validation (unknown action, enum, bool/non-int paging,
# garbage-typed or irrelevant fields, a missing required field)
# runs before the job store, any file or any render/publish rung
# is touched. plan/make/publish are POST-only (a topic or video
# path never rides a query string); catalogue reads touch
# nothing. No job or video file is not_found, a job with no run
# yet is refused, an unwritable store is unavailable, and a
# failed render or publish is upstream — never a faked short.

SHORTS_QUERY_ACTIONS = (
    "status", "home", "actions", "niches", "styles", "footage",
    "voices", "platforms", "jobs", "latest", "show", "rungs",
    "plan", "make", "publish")
_SH_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "list": "jobs", "history": "jobs",
               "newest": "latest", "render": "make",
               "create": "make", "post": "publish"}
_SH_WRITE_ACTIONS = frozenset(("plan", "make", "publish"))
_SH_SOURCE = (
    "Devon shorts factory (nomorals.media.contentops.factory over "
    "the ShortPipeline job store — brain script, Edge TTS with "
    "catalogue fallback, stock footage when Pexels/Pixabay keys "
    "are set else generated stills, Whisper caption re-timing "
    "when installed; publish through agents.shorts_publisher, "
    "official APIs, OAuth-configured only; every rung named "
    "honestly, a failed post reported never faked)")
_SH_RELEVANCE = {
    "query": ("actions", "niches", "styles", "footage", "voices",
              "platforms", "jobs"),
    "topic": ("plan", "make"),
    "niche": ("plan", "make", "jobs"),
    "style": ("plan", "make"),
    "footage": ("plan", "make"),
    "voice": ("plan", "make"),
    "platform": ("publish",),
    "job_id": ("show", "rungs"),
    "job_status": ("jobs",),
    "path": ("publish",),
}
_SH_REQUIRED = {
    "plan": ("topic",), "make": ("topic",),
    "show": ("job_id",), "rungs": ("job_id",),
    "publish": ("path", "platform"),
}
_SH_FOOTAGE = {
    "auto": "stock footage when Pexels/Pixabay keys are set, "
            "generated stills otherwise",
    "stock": "stock footage first, generated stills on a miss",
    "stills": "generated stills only",
}
_SH_VOICES = {
    "edge": "free Edge TTS first, niche catalogue voice on failure",
    "catalogue": "niche voice catalogue only",
}
_SH_PLATFORMS = {
    "youtube": "official API, OAuth-configured only",
    "tiktok": "official API, OAuth-configured only",
    "x": "official API, OAuth-configured only",
    "instagram": "official API, OAuth-configured only",
    "facebook": "official API, OAuth-configured only",
}
_SH_JOB_STATUSES = ("queued", "rendering", "ready", "posted",
                    "failed")


def shorts_is_write(action: Any) -> bool:
    """True when the action writes or carries content (POST-only):
    plan queues a job, make renders, publish posts — a topic or
    a video path never rides a query string."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _SH_ALIASES.get(act, act) in _SH_WRITE_ACTIONS


def _sh_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _SH_SOURCE, **extra}
    if not out.get("reply"):
        out["reply"] = format_shorts_query(out)
    return out


def _sh_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _sh_scrub(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _sh_scrub(v) for k, v in value.items()
                if not any(t in str(k).lower() for t in
                           ("api_key", "apikey", "password",
                            "secret", "token", "authorization"))}
    if isinstance(value, (list, tuple)):
        return [_sh_scrub(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def shorts_query(action: str = "status", *, query: str = "",
                 topic: str = "", niche: str = "", style: str = "",
                 footage: str = "", voice: str = "",
                 platform: str = "", job_id: str = "",
                 job_status: str = "", path: str = "",
                 limit: Any = 20, offset: Any = 0,
                 runs_root: Any = None, pipeline: Any = None,
                 make_fn: Any = None,
                 publish_fn: Any = None) -> dict[str, Any]:
    """Compose the shorts factory exactly. ``limit``/``offset``
    page every list with count/total/has_more and no repeat or
    skip."""
    from ..media.contentops.factory import factory_status
    from ..media.contentops.pipeline import (
        JobStore, resolve_runs_root)
    if action is not None and not isinstance(action, str):
        return _sh_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _SH_ALIASES.get(raw, raw)
    if action not in SHORTS_QUERY_ACTIONS:
        return _sh_err(
            f"unknown action {action!r} — one of "
            f"{', '.join(SHORTS_QUERY_ACTIONS)}", action=action)
    for fname, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _sh_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _sh_err("limit must be >= 1 and offset >= 0",
                       action=action)
    fields = {"query": query, "topic": topic, "niche": niche,
              "style": style, "footage": footage, "voice": voice,
              "platform": platform, "job_id": job_id,
              "job_status": job_status, "path": path}
    for fname, value in fields.items():
        if value is not None and not isinstance(value, str):
            return _sh_err(f"{fname} must be a string",
                           action=action)
        fields[fname] = (value or "").strip()
    for fname in ("niche", "style", "footage", "voice",
                  "platform", "job_status"):
        fields[fname] = fields[fname].lower()
    for fname, actions in _SH_RELEVANCE.items():
        if fields[fname] and action not in actions:
            return _sh_err(
                f"{fname} belongs to {'/'.join(actions)}; "
                f"{action} does not take it", action=action)
    for fname in _SH_REQUIRED.get(action, ()):
        if not fields[fname]:
            return _sh_err(f"{action} needs {fname}=", action=action)
    # Enums validated before the store, file or rung is touched.
    # An ad-hoc niche name stays allowed (the niche registry's
    # generic fallback is deliberate capability, not a silent
    # default); style/footage/voice/platform/status are closed.
    if fields["style"]:
        from ..media.contentops.styles import list_styles
        if fields["style"] not in list_styles():
            return _sh_err(
                f"unknown style {fields['style']!r}; use "
                f"{'|'.join(list_styles())} or empty for the "
                "niche default", action=action)
    if fields["footage"] and fields["footage"] not in _SH_FOOTAGE:
        return _sh_err(
            f"footage must be {'|'.join(_SH_FOOTAGE)}",
            action=action)
    if fields["voice"] and fields["voice"] not in _SH_VOICES:
        return _sh_err(f"voice must be {'|'.join(_SH_VOICES)}",
                       action=action)
    if fields["platform"] and fields["platform"] not in _SH_PLATFORMS:
        return _sh_err(
            f"unknown platform {fields['platform']!r} "
            f"({'|'.join(_SH_PLATFORMS)})", action=action)
    if fields["job_status"] and fields["job_status"] \
            not in _SH_JOB_STATUSES:
        return _sh_err(
            f"job_status must be {'|'.join(_SH_JOB_STATUSES)}",
            action=action)
    try:
        root = resolve_runs_root(runs_root)
    except TypeError as exc:
        return _sh_err(str(exc), action=action)
    if action == "publish":
        video = Path(fields["path"]).expanduser()
        if not video.exists():
            return _sh_err("no such video file",
                           kind="not_found", action=action)
        if not video.is_file():
            return _sh_err("that path is not a video file",
                           kind="refused", action=action)

    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(SHORTS_QUERY_ACTIONS),
        "post_only": [a for a in SHORTS_QUERY_ACTIONS
                      if shorts_is_write(a)],
        "source": _SH_SOURCE}
    q = fields["query"].lower()

    def _catalogue(rows: list[dict[str, Any]], key: str):
        rows = [r for r in rows if not q or q in " ".join(
            str(r.get(k, "")) for k in r).lower()]
        page, meta = _sh_page(rows, limit, offset)
        out = {**base, key: page, **meta}
        out["reply"] = format_shorts_query(out)
        return out

    # Catalogue reads touch no store, file or rung.
    if action == "actions":
        return _catalogue(
            [{"name": a, "write": shorts_is_write(a)}
             for a in SHORTS_QUERY_ACTIONS], "catalogue")
    if action == "niches":
        from ..media.contentops.niches import list_niches
        return _catalogue(
            [{"name": n, "note": "shipped niche plugin; an "
                                 "ad-hoc niche name also works "
                                 "through the generic fallback"}
             for n in list_niches()], "niches")
    if action == "styles":
        from ..media.contentops.styles import list_styles
        return _catalogue(
            [{"name": s, "note": "edit style preset; empty "
                                 "style is the niche default"}
             for s in list_styles()], "styles")
    if action == "footage":
        return _catalogue(
            [{"name": n, "note": note}
             for n, note in _SH_FOOTAGE.items()], "footage")
    if action == "voices":
        return _catalogue(
            [{"name": n, "note": note}
             for n, note in _SH_VOICES.items()], "voices")
    if action == "platforms":
        return _catalogue(
            [{"name": n, "note": note}
             for n, note in _SH_PLATFORMS.items()], "platforms")
    if action == "home":
        out = {**base, "home": str(root),
               "runs_root": str(root),
               "jobs_path": str(root / "jobs"),
               "note": "shorts runs and jobs live under the "
                       "runs root (NM_HOME/shorts_runs when "
                       "NM_HOME is set, else the long-standing "
                       "~/workspace/devon/.shorts_runs); make "
                       "takes a topic and renders a narrated "
                       "vertical short"}
        out["reply"] = format_shorts_query(out)
        return out

    def _jobs() -> tuple[list, list]:
        """Stored jobs + quarantined names; reads create
        nothing when no store exists yet."""
        if pipeline is not None:
            store = pipeline.jobs
            rows = store.list(fields["job_status"])
            return rows, list(getattr(store, "quarantined", []))
        if not (root / "jobs").is_dir():
            return [], []
        store = JobStore(root)
        rows = store.list(fields["job_status"])
        return rows, list(store.quarantined)

    try:
        if action in ("status", "jobs", "latest", "show",
                      "rungs"):
            if action in ("show", "rungs"):
                if pipeline is not None:
                    store = pipeline.jobs
                elif (root / "jobs").is_dir():
                    store = JobStore(root)
                else:
                    return _sh_err(
                        f"no stored job “{fields['job_id']}”",
                        kind="not_found", action=action,
                        job_id=fields["job_id"])
                try:
                    job = store.load(fields["job_id"])
                except FileNotFoundError:
                    return _sh_err(
                        f"no stored job “{fields['job_id']}”",
                        kind="not_found", action=action,
                        job_id=fields["job_id"])
                except ValueError as exc:
                    return _sh_err(str(exc), kind="refused",
                                   action=action,
                                   job_id=fields["job_id"])
                quarantined = list(
                    getattr(store, "quarantined", []))
                if quarantined:
                    base["store_quarantined"] = True
                    base["note"] = (
                        "corrupt job records were quarantined "
                        "aside and named — kept at "
                        + ", ".join(quarantined))
                row = _sh_scrub(job.to_dict())
                if action == "show":
                    out = {**base, "job": row,
                           "job_id": job.id}
                    out["reply"] = format_shorts_query(out)
                    return out
                if not job.run_id:
                    return _sh_err(
                        "that job has no run yet — make it "
                        "first", kind="refused", action=action,
                        job_id=job.id)
                if not re.fullmatch(r"[A-Za-z0-9_-]+",
                                    job.run_id):
                    return _sh_err(
                        "that job's stored run id is not a "
                        "plain run id", kind="refused",
                        action=action, job_id=job.id)
                from ..media.contentops.factory import (
                    _rungs_from_run)
                rungs = _rungs_from_run(root / job.run_id)
                rows = [{"rung": k, "value": v}
                        for k, v in rungs.items()]
                page, meta = _sh_page(rows, limit, offset)
                out = {**base, "job_id": job.id,
                       "run_id": job.run_id, "rungs": rungs,
                       "rung_rows": page, **meta}
                out["reply"] = format_shorts_query(out)
                return out
            jobs, quarantined = _jobs()
            if quarantined:
                base["store_quarantined"] = True
                base["note"] = (
                    "corrupt job records were quarantined "
                    "aside and named — kept at "
                    + ", ".join(quarantined))
            if action == "status":
                factory = factory_status()
                out = {**base, "jobs": len(jobs),
                       "latest_id": jobs[0].id if jobs else "",
                       "runs_root": str(root),
                       "factory": _sh_scrub(factory)}
                out["reply"] = format_shorts_query(out)
                return out
            if action == "latest":
                if not jobs:
                    return _sh_err(
                        "no shorts jobs yet — make a short "
                        "from a topic first",
                        kind="not_found", action=action)
                job = jobs[0]
                out = {**base, "job": _sh_scrub(job.to_dict()),
                       "job_id": job.id}
                out["reply"] = format_shorts_query(out)
                return out
            rows = [_sh_scrub(j.to_dict()) for j in jobs]
            if fields["niche"]:
                rows = [r for r in rows
                        if r.get("niche") == fields["niche"]]
            if q:
                rows = [r for r in rows if q in " ".join(
                    str(r.get(k, "")) for k in
                    ("id", "niche", "topic", "status")).lower()]
            page, meta = _sh_page(rows, limit, offset)
            out = {**base, "jobs": page, **meta}
            out["reply"] = format_shorts_query(out)
            return out
        if action == "plan":
            pipe = pipeline
            if pipe is None:
                from ..media.contentops.pipeline import (
                    ShortPipeline)
                pipe = ShortPipeline(runs_root=root)
            job = pipe.plan(
                fields["niche"] or "did_you_know",
                fields["topic"], style=fields["style"],
                footage=fields["footage"] or "auto",
                voice=fields["voice"] or "edge")
            out = {**base, "job": _sh_scrub(job.to_dict()),
                   "job_id": job.id}
            out["reply"] = format_shorts_query(out)
            return out
        if action == "make":
            maker = make_fn or _make_short
            result = maker(
                fields["topic"],
                niche=fields["niche"] or "did_you_know",
                style=fields["style"],
                footage=fields["footage"] or "auto",
                voice=fields["voice"] or "edge",
                runs_root=root, pipeline=pipeline)
            if not isinstance(result, dict):
                return _sh_err(
                    "shorts factory returned an unexpected shape",
                    kind="upstream", action=action)
            if not result.get("ok"):
                return _sh_err(
                    str(result.get("error")
                        or "the short did not render"),
                    kind="upstream", action=action,
                    run_id=result.get("run_id", ""),
                    job_id=result.get("job_id", ""),
                    rungs=_sh_scrub(result.get("rungs") or {}),
                    notes=list(result.get("notes") or []))
            out = {**base, "path": result.get("path", ""),
                   "run_id": result.get("run_id", ""),
                   "job_id": result.get("job_id", ""),
                   "rungs": _sh_scrub(result.get("rungs") or {}),
                   "notes": list(result.get("notes") or [])}
            out["reply"] = format_shorts_query(out)
            return out
        if action == "publish":
            publisher = publish_fn
            if publisher is None:
                from ..agents.shorts_publisher import publish_video
                publisher = publish_video
            result = publisher(fields["path"],
                               fields["platform"])
            if not isinstance(result, dict):
                return _sh_err(
                    "publisher returned an unexpected shape",
                    kind="upstream", action=action)
            if not result.get("ok"):
                reason = str(result.get("reason")
                             or "the post did not go out")
                kind = "unavailable" if (
                    "no publisher" in reason
                    or "not configured" in reason) else "upstream"
                return _sh_err(reason, kind=kind, action=action,
                               platform=fields["platform"])
            out = {**base, "platform": fields["platform"],
                   "publish": _sh_scrub(result)}
            out["reply"] = format_shorts_query(out)
            return out
    except OSError as exc:
        return _sh_err(f"shorts store unavailable: {exc}",
                       kind="unavailable", action=action)
    except ValueError as exc:
        return _sh_err(str(exc), action=action)
    except Exception as exc:  # noqa: BLE001 — honest upstream
        return _sh_err(f"shorts {action} failed: {exc}",
                       kind="upstream", action=action)
    return _sh_err(f"unhandled action {action!r}", action=action)


def format_shorts_query(out: dict[str, Any]) -> str:
    """Plain-words reply for TG/WA — no markup, tap-readable."""
    if not isinstance(out, dict):
        return "Shorts: no result."
    if not out.get("ok"):
        return f"Shorts: {out.get('error') or 'failed'}"
    action = out.get("action", "status")
    if action == "home":
        return (f"Shorts home: {out.get('runs_root')}"
                f"\nJobs: {out.get('jobs_path')}"
                f"\n{out.get('note', '')}")
    if action == "status":
        factory = out.get("factory") or {}
        return (f"Shorts: {out.get('jobs', 0)} stored job(s)"
                + (f", latest {out['latest_id']}"
                   if out.get("latest_id") else "")
                + f"\nEdge TTS: "
                  f"{'ready' if factory.get('edge_tts') else 'catalogue fallback'}"
                  f" · Whisper: "
                  f"{'ready' if factory.get('whisper') else 'estimated timings'}"
                + "\nGive me a topic and I will make a narrated "
                  "vertical short.")
    if action in ("plan", "show", "latest"):
        job = out.get("job") or {}
        return (f"Shorts job {job.get('id', '')}: "
                f"{job.get('status', '')} — "
                f"{job.get('niche', '')}: {job.get('topic', '')}")
    if action == "make":
        rungs = out.get("rungs") or {}
        lines = [f"Shorts: your short is ready ({out.get('path', '')})"]
        for name in ("script", "voiceover", "visuals",
                     "captions", "music"):
            if name in rungs:
                lines.append(f"• {name}: {rungs[name]}")
        lines += [f"• {n}" for n in out.get("notes") or []]
        return "\n".join(lines)
    if action == "publish":
        return f"Shorts: posted to {out.get('platform', '')}."
    for key, label in (("catalogue", "actions"),
                       ("niches", "niches"),
                       ("styles", "styles"),
                       ("footage", "footage modes"),
                       ("voices", "voices"),
                       ("platforms", "platforms"),
                       ("jobs", "jobs"),
                       ("rung_rows", "rungs")):
        if key in out and isinstance(out[key], list):
            rows = out[key]
            lines = [f"Shorts {label}: {out.get('count', 0)}"
                     f" of {out.get('total', 0)}"
                     + (" (more — ask for the next page)"
                        if out.get("has_more") else "")]
            for row in rows:
                if not isinstance(row, dict):
                    lines.append(f"• {row}")
                elif key == "jobs":
                    lines.append(
                        f"• {row.get('id')} — {row.get('status')} "
                        f"{row.get('niche')}: {row.get('topic')}")
                elif key == "rung_rows":
                    lines.append(
                        f"• {row.get('rung')}: {row.get('value')}")
                elif key == "catalogue":
                    lines.append(
                        f"• {row.get('name')}"
                        + (" (write)" if row.get("write") else ""))
                else:
                    lines.append(
                        f"• {row.get('name')} — "
                        f"{row.get('note', '')}")
            if not rows:
                lines.append("• none yet")
            return "\n".join(lines)
    return f"Shorts {action}: done."
