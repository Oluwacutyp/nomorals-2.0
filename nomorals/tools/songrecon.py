"""SongRecon brain tool — identify the song in an audio file.

The brain-callable face of the same recognition ``/sham`` runs in
chat: Devon's local fingerprint catalog first, melodic hypotheses
for covers and hums second, the AudD external catalogue last —
every answer built from the receipt, never from a guess. A local
hit reports its coherent-offset fraction (an uncalibrated
alignment measure, never a probability); the word "confidence"
never appears in recognition copy.
"""

from __future__ import annotations

from typing import Any

from ..core.failures import record_failure


def register(registry: Any) -> None:
    """Attach the SongRecon tool to a registry."""
    from ..core.policy import Capability

    context = registry.context

    @registry.register(
        "songrecon",
        description=(
            "SongRecon — identify the song in an audio file or voice "
            "note, the same recognition /sham runs in chat. Actions: "
            "identify <audio> (full pipeline: Devon's local "
            "fingerprint catalog first, then melodic hypotheses for "
            "covers and hums, then the AudD external catalogue; "
            "honest receipts, never a guess), enroll <audio> [title] "
            "[artist] (index a track into the local catalog so it is "
            "recognized next time), match <audio> (local catalog "
            "only), lineage <audio> (sample/lineage scan: regions + "
            "originality band), catalog (local catalog stats)."
        ),
        capability=Capability.MODEL_CALL,
        # "ok" is the domain verdict (hit/miss/unknown action with
        # stage/text/receipt), not a tool failure: under dict_ok a
        # miss collapsed to Err and the receipt text was lost.
        result_protocol="raw",
        parameters={
            "action": "str — identify|enroll|match|lineage|catalog "
                      "(default identify)",
            "audio": "str — audio file path for identify|enroll|"
                     "match|lineage",
            "title": "str — title for enroll",
            "artist": "str — artist for enroll",
        },
    )
    def songrecon(action: str = "identify", audio: str = "",
                  title: str = "", artist: str = "") -> dict[str, Any]:
        action = (action or "identify").strip().lower()
        audio = (audio or "").strip()
        try:
            if action == "identify":
                return _identify(audio, context)
            if action == "enroll":
                return _enroll(audio, title, artist)
            if action == "match":
                return _match(audio)
            if action == "lineage":
                return _lineage(audio)
            if action == "catalog":
                return _catalog()
            return {"ok": False, "reason": f"unknown songrecon action '{action}'",
                    "text": f"unknown songrecon action '{action}'"}
        except Exception as exc:  # noqa: BLE001 - never raises
            record_failure("tools.songrecon.songrecon", exc)
            return {"ok": False, "reason": str(exc),
                    "text": f"songrecon failed: {exc}"}


def _identify(audio: str, context: Any) -> dict[str, Any]:
    if not audio:
        return {"ok": False, "reason": "audio is required",
                "text": "songrecon identify needs an audio file path"}
    from ..audio.songrecon import recognize
    from ..connectors.audd import open_audd

    db = getattr(context, "db", None) if context is not None else None
    audd, unavailable = open_audd(db, context, actor="songrecon")
    return recognize(audio, audd=audd, audd_unavailable=unavailable)


def _enroll(audio: str, title: str, artist: str) -> dict[str, Any]:
    if not audio:
        return {"ok": False, "reason": "audio is required",
                "text": "songrecon enroll needs an audio file path"}
    from ..audio.songrecon import enroll_track

    res = enroll_track(audio, title=title or "",
                       artist=(artist or "local").strip() or "local")
    out = {"ok": bool(res.get("ok")), "text": str(res.get("text") or ""),
           "title": str(res.get("title") or ""),
           "hashes": res.get("hashes"),
           "melody": res.get("melody") or {}}
    if not res.get("ok"):
        out["reason"] = str(res.get("reason") or "enroll failed")
    return out


def _match(audio: str) -> dict[str, Any]:
    if not audio:
        return {"ok": False, "reason": "audio is required",
                "text": "songrecon match needs an audio file path"}
    from ..audio.fingerprint import match_local_db
    from ..audio.songrecon import catalog_stats, local_match_reply

    local = match_local_db(audio)
    if local.get("ok"):
        return {"ok": True, "stage": "local",
                "text": local_match_reply(local),
                "artist": str(local.get("artist") or ""),
                "title": str(local.get("title") or ""),
                "score": local.get("score"),
                "receipt": local.get("receipt") or {}}
    stats = catalog_stats()
    reason = str(local.get("reason") or "no local match")
    return {"ok": False, "stage": "no_match",
            "text": (f"no local match for '{audio}' ({reason}) — local "
                     f"catalog holds {stats.get('tracks', 0)} track(s); "
                     "use identify for the full pipeline "
                     "(melody, then AudD)."),
            "reason": reason,
            "receipt": local.get("receipt") or {}}


def _lineage(audio: str) -> dict[str, Any]:
    if not audio:
        return {"ok": False, "reason": "audio is required",
                "text": "songrecon lineage needs an audio file path"}
    from ..audio.lineage import render_lineage_lines, scan_lineage_db

    res = scan_lineage_db(audio)
    if not res.get("ok"):
        return {"ok": False, "reason": str(res.get("reason") or "scan failed"),
                "text": (f"lineage scan unavailable: "
                         f"{res.get('reason', 'no match')}")}
    lines = render_lineage_lines(res)
    return {"ok": True, "stage": "lineage",
            "text": "\n".join(lines), "lines": lines,
            "result": {k: v for k, v in res.items()}}


def _catalog() -> dict[str, Any]:
    from ..audio.songrecon import catalog_stats

    stats = catalog_stats()
    return {"ok": bool(stats.get("ok")), "stage": "catalog",
            "text": str(stats.get("text") or ""),
            "tracks": stats.get("tracks", 0),
            "hashes": stats.get("hashes", 0),
            "version": stats.get("version", ""),
            "reason": str(stats.get("reason") or "")}


# --- Wave 162: composed parity query -------------------------------------
# Same organ the brain tool / /sham chat run (local fingerprint ->
# melodic hypotheses -> AudD -> honest ears), composed into a paged,
# validated query + plain-words format so TG/WA/endpoint share one
# surface. No second recognizer, no second catalog.

SONGRECON_QUERY_ACTIONS = (
    "status", "home", "actions", "stages", "catalog",
    "identify", "match", "lineage", "enroll",
)
_SQ_CATALOGUE = (
    ("status", "actions + stages named, no catalog/audio touch"),
    ("home", "same as status"),
    ("actions", "paged action catalogue"),
    ("stages", "paged recognition-stage catalogue"),
    ("catalog", "local fingerprint catalog stats"),
    ("identify", "full pipeline for an audio file (receipt-carrying)"),
    ("match", "local fingerprint catalog only"),
    ("lineage", "sample/lineage scan: regions + originality band"),
    ("enroll", "index a track into the local catalog (write)"),
)
_SQ_STAGES = (
    ("local", "Devon's local fingerprint catalog (zero API)"),
    ("melodic", "melodic hypotheses for covers/hums — ranked, "
                "never identifications"),
    ("audd", "AudD external catalogue, only when configured; "
             "unavailability named, never a faked search"),
    ("honest_ears", "tempo/key/loudness actually heard when "
                    "nothing can name it"),
    ("lineage", "sample/lineage regions + originality band"),
)
_SQ_AUDIO_ACTIONS = ("identify", "match", "lineage", "enroll")
_SQ_PROVENANCE = ("local fingerprint catalog first, melodic "
                  "hypotheses second, AudD external catalogue last; "
                  "every answer from the receipt, never a guess; "
                  "local score is an uncalibrated alignment "
                  "fraction, not a probability")


def _sq_err(msg, kind="bad_input", action=""):
    return {"ok": False, "action": action, "error": msg,
            "error_kind": kind, "provenance": _SQ_PROVENANCE}


def _sq_page(rows, limit, offset):
    total = len(rows)
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": total,
                  "has_more": offset + len(page) < total,
                  "limit": limit, "offset": offset}


def _sq_default_runner(action, audio, title, artist):
    if action == "identify":
        return _identify(audio, None)
    if action == "enroll":
        return _enroll(audio, title, artist)
    if action == "match":
        return _match(audio)
    if action == "lineage":
        return _lineage(audio)
    return _catalog()


def songrecon_query(action="status", *, home="", audio="",
                    title="", artist="", limit=20, offset=0,
                    runner=None):
    """Composed songrecon surface; validation before any touch.

    ``home`` confines ``audio`` to that tree (endpoint passes
    NM_HOME; relative paths resolve under ``<home>/workspace``).
    ``runner(action, audio, title, artist)`` is injectable for
    tests; default delegates to the exact brain-tool organ.
    A recognition miss is an answered query (``found=False`` with
    stage/receipt), never an invented identification.
    """
    if not isinstance(action, str):
        return _sq_err("action must be a string")
    action = (action or "status").strip().lower()
    if action not in SONGRECON_QUERY_ACTIONS:
        return _sq_err(
            f"unknown songrecon action {action!r} — one of "
            f"{', '.join(SONGRECON_QUERY_ACTIONS)}", action=action)
    for name, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _sq_err(f"{name} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _sq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    for name, val in (("home", home), ("audio", audio),
                      ("title", title), ("artist", artist)):
        if val is not None and not isinstance(val, str):
            return _sq_err(f"{name} must be a string", action=action)
    home = (home or "").strip()
    audio = (audio or "").strip()
    title = (title or "").strip()
    artist = (artist or "").strip()
    if action in _SQ_AUDIO_ACTIONS and not audio:
        return _sq_err(f"{action} needs an audio file path",
                       action=action)
    if action in _SQ_AUDIO_ACTIONS and home:
        import os
        base = os.path.realpath(os.path.join(home, "workspace"))
        cand = audio if os.path.isabs(audio) else os.path.join(
            base, audio)
        cand = os.path.realpath(cand)
        if cand != base and not cand.startswith(base + os.sep):
            return _sq_err("audio path escapes the workspace",
                           action=action)
        audio = cand
    base_out = {"ok": True, "action": action,
                "provenance": _SQ_PROVENANCE}
    if action in ("status", "home"):
        return {**base_out,
                "actions": list(SONGRECON_QUERY_ACTIONS),
                "stages": [name for name, _ in _SQ_STAGES],
                "note": "identify/match/lineage/enroll take an "
                        "audio path; enroll is the only write."}
    if action in ("actions", "stages"):
        rows = [{"name": n, "detail": d} for n, d in (
            _SQ_CATALOGUE if action == "actions" else _SQ_STAGES)]
        page, meta = _sq_page(rows, limit, offset)
        return {**base_out, "catalogue": page, **meta}
    run = runner or _sq_default_runner
    try:
        res = run(action, audio, title, artist)
    except Exception as exc:  # noqa: BLE001 - honest upstream
        record_failure("tools.songrecon.songrecon_query", exc)
        return _sq_err(f"songrecon {action} failed: {exc}",
                       kind="upstream", action=action)
    if not isinstance(res, dict):
        return _sq_err(f"songrecon {action} returned no result",
                       kind="upstream", action=action)
    if action == "catalog":
        if not res.get("ok"):
            return _sq_err(
                str(res.get("reason") or "catalog unavailable"),
                kind="unavailable", action=action)
        return {**base_out, "tracks": res.get("tracks", 0),
                "hashes": res.get("hashes", 0),
                "version": res.get("version", ""),
                "text": str(res.get("text") or "")}
    if action == "enroll":
        if not res.get("ok"):
            return _sq_err(
                str(res.get("reason") or "enroll failed"),
                kind="upstream", action=action)
        return {**base_out, "found": True,
                "title": str(res.get("title") or title),
                "artist": artist or "local",
                "hashes": res.get("hashes"),
                "melody": res.get("melody") or {},
                "text": str(res.get("text") or "")}
    # identify / match / lineage: a miss is an answered query.
    return {**base_out, "found": bool(res.get("ok")),
            "stage": str(res.get("stage") or ""),
            "artist": str(res.get("artist") or ""),
            "title": str(res.get("title") or ""),
            "score": res.get("score"),
            "reason": str(res.get("reason") or ""),
            "receipt": res.get("receipt") or {},
            "lines": res.get("lines") or [],
            "text": str(res.get("text") or "")}


def format_songrecon_query(out):
    """Plain-words rendering, same on Telegram and WhatsApp."""
    if not out.get("ok"):
        return f"SongRecon: {out.get('error', 'failed')}"
    action = out.get("action")
    if action in ("status", "home"):
        return ("SongRecon: " + ", ".join(out["actions"])
                + ". Stages: " + ", ".join(out["stages"])
                + ". " + out["note"])
    if action in ("actions", "stages"):
        return "\n".join(f"{r['name']}: {r['detail']}"
                         for r in out["catalogue"]) \
            or "Nothing on this page."
    if action == "catalog":
        return out.get("text") or (
            f"Local catalog: {out.get('tracks', 0)} track(s), "
            f"{out.get('hashes', 0)} hashes.")
    if action == "enroll":
        return out.get("text") or (
            f"Enrolled {out.get('title') or 'track'} "
            f"({out.get('hashes')} hashes) — recognized next time.")
    # identify / match / lineage carry the organ's receipt text.
    return out.get("text") or (
        f"SongRecon {action}: found={out.get('found')} "
        f"stage={out.get('stage') or 'unknown'}")
