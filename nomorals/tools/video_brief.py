"""Video-brief tool: ``video_brief`` — a long video as a sectioned brief.

Devon hands over a YouTube link (or a local video path) and gets the
video back as a brief: timestamped sections with headings, each
section's summary and key points, an overall TLDR, every section
deep-linking to its moment, and the brief naming which transcript it
was built from (caption track vs ASR). The tool is a thin surface over
:mod:`nomorals.media.video_brief`, which composes the caption fetcher,
the download/transcribe rungs and the document summariser — one
pipeline, no second corpus. A video with neither a caption track nor
a transcribable audio track is refused honestly, never invented.

Wave 202 composes the organ into one validated query surface —
``video_brief_query`` + ``format_video_brief_query`` — for endpoint /
brain / plain-words parity: status/home/actions/sources/ref_kinds/
list/latest/show/sections/key_points/limits reads paged, and
parse/brief POST-only so a video link or local path never rides a
query string. Validation runs before the store, any file or any
network rung is touched; no brief/file/transcript is not_found, a
stored non-brief is refused, an unwritable store is unavailable.
"""

from __future__ import annotations

import math
from typing import Any

from ..core.policy import Capability

__all__ = ["register", "VIDEO_BRIEF_QUERY_ACTIONS",
           "video_brief_is_write", "video_brief_query",
           "format_video_brief_query"]


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    if settings is None:
        return None
    home = getattr(settings, "home_path", None) or getattr(
        settings, "home", None)
    return str(home) if isinstance(home, str) and home.strip() else None


def register(registry: Any) -> None:
    """Attach the ``video_brief`` tool to a registry."""
    context = registry.context

    @registry.register(
        "video_brief",
        description=(
            "Video brief — a long YouTube video (or local video file) as "
            "a sectioned brief. Give it a link and get timestamped "
            "sections with headings, each section's summary and key "
            "points, an overall TLDR, every section deep-linking to its "
            "moment, and the brief naming which transcript it was built "
            "from (caption track vs ASR transcription). Foreign-language "
            "videos arrive translated into English, original title kept. "
            "action=<brief|list|show>; brief takes ref=<YouTube URL or "
            "local path>; show takes brief_id=<id from a previous brief>. "
            "A video with no caption track and no transcribable audio is "
            "refused honestly — no section, fact or timestamp is ever "
            "invented. Returns ok, brief, reply, or error."
        ),
        capability=Capability.NET_OUT,
    )
    def video_brief_tool(
        ref: str = "",
        action: str = "brief",
        brief_id: str = "",
        window_s: float = 300.0,
        abstractive: bool = False,
    ) -> dict[str, Any]:
        # Brain parity: the same validated query the endpoint
        # drives, in the tool's long-standing shape.
        home = _home_from_context(context)
        act = action.strip().lower().replace("-", "_") \
            if isinstance(action, str) and action.strip() else action
        if act == "list":
            result = video_brief_query("list", home=home,
                                       limit=1000000)
            return {"ok": True,
                    "briefs": result.get("briefs", [])} \
                if result.get("ok") else result
        if act == "show":
            wanted = brief_id if isinstance(brief_id, str) \
                and brief_id.strip() else ref
            if not isinstance(wanted, str) or not wanted.strip():
                raise ValueError(
                    "video_brief show needs brief_id=<id>")
            result = video_brief_query("show", home=home,
                                       brief_id=wanted,
                                       limit=1000000)
            if not result.get("ok"):
                return {"ok": False,
                        "error": result.get("error", ""),
                        "error_kind": result.get("error_kind", "")}
            return {"ok": True, "brief": result.get("brief"),
                    "reply": result.get("reply", "")}
        if act != "brief":
            raise ValueError(
                f"unknown video_brief action “{act}” — "
                "brief|list|show")
        if not isinstance(ref, str) or not ref.strip():
            raise ValueError(
                "video_brief brief needs ref=<YouTube URL or "
                "local video path>")
        result = video_brief_query(
            "brief", home=home, ref=ref, window_s=window_s,
            abstractive=abstractive, context=context,
            limit=1000000)
        if not result.get("ok") \
                and result.get("error_kind") == "bad_input":
            raise ValueError(result.get("error", "bad video brief"))
        if not result.get("ok"):
            return {"ok": False, "error": result.get("error", ""),
                    "error_kind": result.get("error_kind", "")}
        return {"ok": True, "brief": result.get("brief"),
                "reply": result.get("reply", "")}


# ── video_brief_query: parity composition (Wave 202) ────────────
# Composes the video-brief organ exactly — the same durable brief
# store, caption/ASR acquisition, sectioning and summariser the
# brain tool drives. No second store or parser. Validation
# (unknown action, enum, bool/non-int paging, garbage-typed or
# irrelevant fields, a missing required field, an unparseable ref)
# runs before the store, any file or any network rung is touched.
# parse/brief are POST-only (a link or local path never rides a
# query string); catalogue reads touch nothing. No brief, file or
# transcript is not_found, a stored non-brief is refused, an
# unwritable store is unavailable, and a dead acquisition rung is
# upstream — never an invented brief.

VIDEO_BRIEF_QUERY_ACTIONS = (
    "status", "home", "actions", "sources", "ref_kinds", "list",
    "latest", "show", "sections", "key_points", "limits",
    "parse", "brief")
_VB_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "briefs": "list", "history": "list",
               "newest": "latest", "summarize": "brief",
               "summarise": "brief"}
_VB_WRITE_ACTIONS = frozenset(("parse", "brief"))
_VB_SOURCE = (
    "Devon video-brief organ (nomorals.media.video_brief — caption "
    "track first via yt-dlp, ASR transcription fallback, sections "
    "aligned to the transcript's own timestamps and summarised "
    "from their own words, foreign transcripts translated with "
    "the original title kept; briefs stored durably under the "
    "Devon home and naming which transcript they were built from)")
_VB_RELEVANCE = {
    "query": ("actions", "sources", "ref_kinds", "list",
              "sections", "key_points"),
    "ref": ("parse", "brief"),
    "brief_id": ("show", "sections", "key_points", "limits"),
    "source": ("list",),
}
_VB_REQUIRED = {
    "parse": ("ref",), "brief": ("ref",), "show": ("brief_id",),
    "sections": ("brief_id",), "key_points": ("brief_id",),
    "limits": ("brief_id",),
}
_VB_SOURCES = {
    "captions": "the video's own caption track (manual over "
                "auto-captions), fetched without downloading",
    "asr": "ASR transcription of the audio (faster-whisper, "
           "word-timed) when no caption track exists",
}
_VB_REF_KINDS = {
    "youtube": "a YouTube watch / youtu.be / shorts / embed / "
               "live link or bare 11-character id",
    "local": "a path to a local video file "
             "(.mp4/.mov/.mkv/.webm/.avi/.m4v)",
    "unknown": "anything else — refused honestly, never guessed",
}


def video_brief_is_write(action: Any) -> bool:
    """True when the action writes or carries content (POST-only):
    brief carries a link/path, acquires a transcript and stores
    the brief; parse carries the same ref."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _VB_ALIASES.get(act, act) in _VB_WRITE_ACTIONS


def _vb_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _VB_SOURCE, **extra}
    if not out.get("reply"):
        out["reply"] = format_video_brief_query(out)
    return out


def _vb_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _vb_scrub(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _vb_scrub(v) for k, v in value.items()
                if not any(t in str(k).lower() for t in
                           ("api_key", "apikey", "password",
                            "secret", "token", "authorization"))}
    if isinstance(value, (list, tuple)):
        return [_vb_scrub(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def video_brief_query(action: str = "status", *, query: str = "",
                      ref: str = "", brief_id: str = "",
                      source: str = "", window_s: Any = None,
                      abstractive: Any = False,
                      limit: Any = 20, offset: Any = 0,
                      home: Any = None, store: Any = None,
                      context: Any = None,
                      caption_fetcher: Any = None,
                      download_fn: Any = None,
                      transcribe_fn: Any = None) -> dict[str, Any]:
    """Compose the video-brief organ exactly. ``limit``/``offset``
    page every list with count/total/has_more and no repeat or
    skip."""
    from ..media.video_brief import (
        BRIEF_FILENAME,
        WINDOW_S,
        VideoBrief,
        _default_home,
        brief_video,
        format_brief_reply,
        format_ts,
        open_video_brief_store,
        parse_video_ref,
    )
    if action is not None and not isinstance(action, str):
        return _vb_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _VB_ALIASES.get(raw, raw)
    if action not in VIDEO_BRIEF_QUERY_ACTIONS:
        return _vb_err(
            f"unknown action {action!r} — one of "
            f"{', '.join(VIDEO_BRIEF_QUERY_ACTIONS)}", action=action)
    for fname, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _vb_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _vb_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if home is not None and not isinstance(home, str):
        from pathlib import Path
        if not isinstance(home, Path):
            return _vb_err("home must be a string path",
                           action=action)
    fields = {"query": query, "ref": ref, "brief_id": brief_id,
              "source": source}
    for fname, value in fields.items():
        if value is not None and not isinstance(value, str):
            return _vb_err(f"{fname} must be a string",
                           action=action)
        fields[fname] = (value or "").strip()
    fields["source"] = fields["source"].lower()
    for fname, actions in _VB_RELEVANCE.items():
        if fields[fname] and action not in actions:
            return _vb_err(
                f"{fname} belongs to {'/'.join(actions)}; "
                f"{action} does not take it", action=action)
    for fname in _VB_REQUIRED.get(action, ()):
        if not fields[fname]:
            return _vb_err(f"{action} needs {fname}=", action=action)
    if fields["source"] and fields["source"] not in _VB_SOURCES:
        return _vb_err("source must be captions|asr", action=action)
    if window_s is not None and action != "brief":
        return _vb_err("window_s belongs to brief; "
                       f"{action} does not take it", action=action)
    if abstractive is not False and action != "brief":
        return _vb_err("abstractive belongs to brief; "
                       f"{action} does not take it", action=action)
    if not isinstance(abstractive, bool):
        return _vb_err("abstractive must be a boolean",
                       action=action)
    window = WINDOW_S
    if window_s is not None:
        if isinstance(window_s, bool) or not isinstance(
                window_s, (int, float)) \
                or not math.isfinite(float(window_s)) \
                or float(window_s) <= 0:
            return _vb_err("window_s must be a positive number "
                           "of seconds", action=action)
        window = float(window_s)
    parsed_ref = None
    if action in ("parse", "brief"):
        parsed_ref = parse_video_ref(fields["ref"])
        if parsed_ref["kind"] == "unknown":
            return _vb_err("not a YouTube link or video file",
                           action=action)
        if action == "brief" and parsed_ref["kind"] == "local":
            from pathlib import Path
            local = Path(parsed_ref["path"]).expanduser()
            if not local.exists():
                return _vb_err("no such video file",
                               kind="not_found", action=action)
            if not local.is_file():
                return _vb_err("that path is not a video file",
                               kind="refused", action=action)

    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(VIDEO_BRIEF_QUERY_ACTIONS),
        "post_only": [a for a in VIDEO_BRIEF_QUERY_ACTIONS
                      if video_brief_is_write(a)],
        "source": _VB_SOURCE}
    q = fields["query"].lower()

    def _catalogue(rows: list[dict[str, Any]], key: str):
        rows = [r for r in rows if not q or q in " ".join(
            str(r.get(k, "")) for k in r).lower()]
        page, meta = _vb_page(rows, limit, offset)
        out = {**base, key: page, **meta}
        out["reply"] = format_video_brief_query(out)
        return out

    # Catalogue reads touch no store, file or network rung.
    if action == "actions":
        return _catalogue(
            [{"name": a, "write": video_brief_is_write(a)}
             for a in VIDEO_BRIEF_QUERY_ACTIONS], "catalogue")
    if action == "sources":
        return _catalogue(
            [{"name": name, "note": note}
             for name, note in _VB_SOURCES.items()], "sources")
    if action == "ref_kinds":
        return _catalogue(
            [{"name": name, "note": note}
             for name, note in _VB_REF_KINDS.items()], "ref_kinds")
    if action == "home":
        try:
            root = _default_home(home)
        except TypeError as exc:
            return _vb_err(str(exc), action=action)
        out = {**base, "home": str(root),
               "store_path": str(root / "data" / BRIEF_FILENAME),
               "window_s": WINDOW_S,
               "note": "briefs live under the Devon home; brief "
                       "takes a YouTube link or a local video "
                       "path, captions first, ASR fallback"}
        out["reply"] = format_video_brief_query(out)
        return out
    if action == "parse":
        from pathlib import Path
        out = {**base, "kind": parsed_ref["kind"],
               "video_id": parsed_ref["video_id"],
               "url": parsed_ref["url"],
               "extension": Path(parsed_ref["path"]).suffix.lower()
               if parsed_ref["path"] else ""}
        out["reply"] = format_video_brief_query(out)
        return out

    if store is None:
        try:
            store = open_video_brief_store(home)
        except TypeError as exc:
            return _vb_err(str(exc), action=action)
        except OSError as exc:
            return _vb_err(f"video-brief store unavailable: {exc}",
                           kind="unavailable", action=action)
    quarantined = str(getattr(store, "quarantined", "") or "")
    if quarantined:
        base["store_quarantined"] = True
        base["note"] = ("the stored briefs were corrupt; the organ "
                        "quarantined them aside and re-seeded — "
                        f"kept at {quarantined}")

    try:
        if action == "status":
            rows = store.list()
            out = {**base, "briefs": len(rows),
                   "latest_id": rows[0]["id"] if rows else "",
                   "store_path": str(getattr(store, "path", "")),
                   "sources": list(_VB_SOURCES),
                   "window_s": WINDOW_S}
            out["reply"] = format_video_brief_query(out)
            return out
        if action == "list":
            rows = [r for r in store.list() if isinstance(r, dict)]
            if fields["source"]:
                rows = [r for r in rows if r.get(
                    "transcript_source") == fields["source"]]
            if q:
                rows = [r for r in rows if q in " ".join(
                    str(r.get(k, "")) for k in
                    ("id", "title", "transcript_source")).lower()]
            page, meta = _vb_page(_vb_scrub(rows), limit, offset)
            out = {**base, "briefs": page, **meta}
            out["reply"] = format_video_brief_query(out)
            return out
        if action == "brief":
            brief = brief_video(
                fields["ref"], home=home, context=context,
                caption_fetcher=caption_fetcher,
                download_fn=download_fn,
                transcribe_fn=transcribe_fn, window_s=window,
                abstractive=abstractive, store=store)
            if not isinstance(brief, VideoBrief):
                return _vb_err("video-brief organ returned an "
                               "unexpected shape",
                               kind="upstream", action=action)
            if not brief.ok:
                kind = brief.error_kind if brief.error_kind in (
                    "bad_input", "not_found", "refused",
                    "unavailable", "upstream") else "upstream"
                return _vb_err(
                    brief.reason or "no transcript to brief from",
                    kind=kind, action=action,
                    brief_id=brief.brief_id,
                    reply=format_brief_reply(brief))
            if not brief.saved:
                return _vb_err(
                    "the brief was built but could not be saved "
                    "to the store",
                    kind="unavailable", action=action,
                    brief_id=brief.brief_id,
                    brief=_vb_scrub(brief.to_dict()),
                    reply=format_brief_reply(brief))
            sections = [s.to_dict() for s in brief.sections]
            page, meta = _vb_page(sections, limit, offset)
            out = {**base, "brief": _vb_scrub(brief.to_dict()),
                   "brief_id": brief.brief_id,
                   "sections": page, **meta,
                   "reply": format_brief_reply(brief)}
            return out

        # Stored-brief reads: latest / show / sections /
        # key_points / limits — stored rows only, no rung runs.
        if action == "latest":
            record = store.latest() if hasattr(store, "latest") \
                else None
            if not isinstance(record, dict):
                return _vb_err("no video briefs yet — brief a "
                               "YouTube link or video file first",
                               kind="not_found", action=action)
        else:
            record = store.get(fields["brief_id"])
            if not isinstance(record, dict):
                return _vb_err(
                    f"no stored brief “{fields['brief_id']}”",
                    kind="not_found", action=action,
                    brief_id=fields["brief_id"])
        brief = VideoBrief.from_dict(_vb_scrub(record))
        if not brief.ok:
            return _vb_err(
                brief.reason or "that stored row is not a brief",
                kind="refused", action=action,
                brief_id=brief.brief_id
                or fields["brief_id"])
        head = {**base, "brief_id": brief.brief_id,
                "title": brief.title,
                "transcript_source": brief.transcript_source,
                "sections_total": len(brief.sections)}
        if action in ("latest", "show"):
            sections = [s.to_dict() for s in brief.sections]
            page, meta = _vb_page(sections, limit, offset)
            out = {**head, "brief": _vb_scrub(brief.to_dict()),
                   "sections": page, **meta,
                   "reply": format_brief_reply(brief)}
            return out
        if action == "sections":
            rows = [{"index": i, "start": s.start, "end": s.end,
                     "stamp": f"{format_ts(s.start)}–"
                              f"{format_ts(s.end)}",
                     "heading": s.heading, "summary": s.summary,
                     "key_points": list(s.key_points),
                     "deep_link": s.deep_link}
                    for i, s in enumerate(brief.sections)]
            if q:
                rows = [r for r in rows if q in " ".join(
                    str(r.get(k, "")) for k in
                    ("heading", "summary")).lower()]
            page, meta = _vb_page(rows, limit, offset)
            out = {**head, "sections": page, **meta}
            out["reply"] = format_video_brief_query(out)
            return out
        if action == "key_points":
            rows = [{"section": i, "start": s.start,
                     "stamp": format_ts(s.start),
                     "heading": s.heading, "point": point}
                    for i, s in enumerate(brief.sections)
                    for point in s.key_points]
            if q:
                rows = [r for r in rows if q in " ".join(
                    str(r.get(k, "")) for k in
                    ("heading", "point")).lower()]
            page, meta = _vb_page(rows, limit, offset)
            out = {**head, "key_points": page, **meta}
            out["reply"] = format_video_brief_query(out)
            return out
        if action == "limits":
            rows = [{"limit": item} for item in brief.limits]
            page, meta = _vb_page(rows, limit, offset)
            out = {**head, "limits": page, **meta}
            out["reply"] = format_video_brief_query(out)
            return out
    except OSError as exc:
        return _vb_err(f"video-brief store unavailable: {exc}",
                       kind="unavailable", action=action)
    except ValueError as exc:
        return _vb_err(str(exc), action=action)
    except Exception as exc:  # noqa: BLE001 — honest upstream
        return _vb_err(f"video brief {action} failed: {exc}",
                       kind="upstream", action=action)
    return _vb_err(f"unhandled action {action!r}", action=action)


def format_video_brief_query(out: dict[str, Any]) -> str:
    """Plain-words reply for TG/WA — no markup, tap-readable."""
    if not isinstance(out, dict):
        return "Video brief: no result."
    if not out.get("ok"):
        return f"Video brief: {out.get('error') or 'failed'}"
    action = out.get("action", "status")
    if action == "home":
        return (f"Video-brief home: {out.get('home')}"
                f"\nBriefs: {out.get('store_path')}"
                f"\n{out.get('note', '')}")
    if action == "status":
        return (f"Video brief: {out.get('briefs', 0)} stored "
                f"brief(s)"
                + (f", latest {out['latest_id']}"
                   if out.get("latest_id") else "")
                + "\nSend a YouTube link or a video file and I "
                  "will brief it section by section.")
    if action == "parse":
        return (f"Video brief: that ref is a {out.get('kind')} "
                f"video"
                + (f" ({out['video_id']})"
                   if out.get("video_id") else "")
                + " — brief it to get the sections.")
    for key, label in (("catalogue", "actions"),
                       ("sources", "transcript sources"),
                       ("ref_kinds", "ref kinds"),
                       ("briefs", "briefs"),
                       ("sections", "sections"),
                       ("key_points", "key points"),
                       ("limits", "limits")):
        if key in out and isinstance(out[key], list):
            rows = out[key]
            lines = [f"Video brief {label}: {out.get('count', 0)}"
                     f" of {out.get('total', 0)}"
                     + (" (more — ask for the next page)"
                        if out.get("has_more") else "")]
            if out.get("title") and key in (
                    "sections", "key_points", "limits"):
                lines.insert(0, f"Video brief: {out['title']}")
            for row in rows:
                if not isinstance(row, dict):
                    lines.append(f"• {row}")
                elif key == "briefs":
                    lines.append(
                        f"• {row.get('id')} — {row.get('title')} "
                        f"({row.get('sections', 0)} sections, "
                        f"{row.get('transcript_source') or 'source unknown'})")
                elif key == "sections":
                    lines.append(
                        f"• {row.get('stamp', '')} — "
                        f"{row.get('heading', '')}")
                    if row.get("summary"):
                        lines.append(f"  {row['summary']}")
                elif key == "key_points":
                    lines.append(
                        f"• {row.get('stamp', '')} "
                        f"{row.get('point', '')}")
                elif key == "limits":
                    lines.append(f"• {row.get('limit', '')}")
                elif key in ("sources", "ref_kinds"):
                    lines.append(f"• {row.get('name')} — "
                                 f"{row.get('note', '')}")
                else:
                    lines.append(
                        f"• {row.get('name')}"
                        + (" (write)" if row.get("write") else ""))
            if not rows:
                lines.append("• none yet")
            return "\n".join(lines)
    if action in ("brief", "show", "latest"):
        return str(out.get("reply") or "Video brief: done.")
    return f"Video brief {action}: done."
