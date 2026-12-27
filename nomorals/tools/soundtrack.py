"""Soundtrack tool: ``soundtrack`` — the brain's soundtrack index.

Devon asks what song plays in a film or TV scene and gets the song,
the artist, the scene it plays in and the way to hear it — straight
into her own /play chain. The tool is a thin surface over
:mod:`nomorals.music_sources.placements`; the organ owns the
catalogue, the trust model and the honest refusal when a work or a
song is not recorded. A clip can be identified first through her own
fingerprint memory, then answered from the catalogue.

Wave 187 composes the organ into one validated query surface —
``soundtrack_query`` + ``format_soundtrack_query`` — for endpoint /
brain / plain-words parity. No second catalogue or store: lookup,
song, works, placements and catalogue read the organ's store
exactly, add/vote write through it, clip identifies through an
injected fingerprint leg then answers from the catalogue. Reads
are paged and create nothing on a fresh home (the seed catalogue
answers from memory until the first write lands the store);
add/vote/clip are POST-only so a clip path never rides a query
string. Provenance and confidence ride on every placement, and an
unknown work or song is refused honestly, never invented.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.policy import Capability

__all__ = ["register", "SOUNDTRACK_QUERY_ACTIONS",
           "soundtrack_is_write", "soundtrack_query",
           "format_soundtrack_query"]

SOUNDTRACK_QUERY_ACTIONS = (
    "status", "home", "actions", "catalogue", "works",
    "placements", "lookup", "song", "clip", "add", "vote")
_SOUNDTRACK_ALIASES = {"catalog": "catalogue", "list": "placements",
                       "reverse": "song", "identify": "clip"}
_SOUNDTRACK_WRITE_ACTIONS = frozenset(("clip", "add", "vote"))
_SOUNDTRACK_KINDS = ("tv", "film", "game")
_SOUNDTRACK_SOURCE = (
    "Devon soundtrack organ (placement catalogue seeded from "
    "curated public soundtrack listings, grown by the owner's own "
    "watching and community votes; every placement carries its "
    "provenance and confidence, curated entries are labelled "
    "never supervisor-verified, an unknown work or song is "
    "refused honestly and never invented)")


def soundtrack_is_write(action: Any) -> bool:
    """True when the action writes/identifies (POST-only)."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _SOUNDTRACK_ALIASES.get(act, act) \
        in _SOUNDTRACK_WRITE_ACTIONS


def _identify_clip(path: str) -> dict[str, Any]:
    """The production clip leg: Devon's own fingerprint memory.

    Lazy import — the tool and the audio organ are both L4, so this
    stays inside the layer.
    """
    from ..audio.fingerprint import identify

    return identify(path)


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    if settings is None:
        return None
    home = getattr(settings, "home_path", None) or getattr(
        settings, "home", None)
    if isinstance(home, (str, Path)) and str(home).strip():
        return str(home)
    return None


def _st_err(message: str, kind: str = "bad_input",
            action: str = "") -> dict[str, Any]:
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "reply": message,
            "source": _SOUNDTRACK_SOURCE}


def _st_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _st_home(home: Any, context: Any) -> Path:
    if home and str(home).strip():
        return Path(str(home)).expanduser()
    found = _home_from_context(context) if context is not None \
        else None
    if found:
        return Path(found).expanduser()
    from ..core.paths import nm_home

    return nm_home()


def _st_with_play(row: dict[str, Any]) -> dict[str, Any]:
    from ..music_sources.placements import play_handoff

    return {**row, "play": play_handoff(
        row.get("track_title") or "", row.get("track_artist") or "")}


def soundtrack_query(action: str = "status", *, query: str = "",
                     track: str = "", artist: str = "",
                     path: str = "", work: str = "",
                     kind: str = "", season: Any = None,
                     episode: Any = None, scene: str = "",
                     confirm: Any = True, limit: Any = 20,
                     offset: Any = 0, home: Any = None,
                     context: Any = None,
                     identify_fn: Any = None) -> dict[str, Any]:
    """Compose the soundtrack organ exactly. All validation
    (unknown action/kind, bool or non-int paging/season/episode,
    non-string fields, non-bool confirm, a missing query/track/
    work/artist/scene/path for the action that needs it, a
    season/episode asked of a film/game add) runs before any
    store/file touch; an unknown work, episode, song or vote
    target is not_found, a missing clip identifier is
    unavailable, and a failed identification or store is
    upstream — never an invented placement."""
    if action is not None and not isinstance(action, str):
        return _st_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _SOUNDTRACK_ALIASES.get(raw, raw)
    if action not in SOUNDTRACK_QUERY_ACTIONS:
        return _st_err(
            f"unknown action {action!r} — one of "
            f"{', '.join(SOUNDTRACK_QUERY_ACTIONS)}; I can tell you "
            "what song plays in a film or TV scene, where a song "
            "plays, or record and vote on a placement",
            action=action)
    for label, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _st_err(f"{label} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _st_err("limit must be >= 1 and offset >= 0",
                       action=action)
    for label, value in (("query", query), ("track", track),
                         ("artist", artist), ("path", path),
                         ("work", work), ("kind", kind),
                         ("scene", scene)):
        if value is not None and not isinstance(value, str):
            return _st_err(f"{label} must be a string",
                           action=action)
    for label, value in (("season", season), ("episode", episode)):
        if value is not None and (isinstance(value, bool)
                                  or not isinstance(value, int)):
            return _st_err(f"{label} must be an integer",
                           action=action)
        if value is not None and value < 0:
            return _st_err(f"{label} must be >= 0", action=action)
    if not isinstance(confirm, bool):
        return _st_err("confirm must be true or false",
                       action=action)
    if home is not None and not isinstance(home, (str, Path)):
        return _st_err("home must be a string", action=action)
    if identify_fn is not None and identify_fn is not False \
            and not callable(identify_fn):
        return _st_err("identify_fn must be callable", action=action)
    query = (query or "").strip()
    track = (track or "").strip()
    artist = (artist or "").strip()
    path = (path or "").strip()
    work = (work or "").strip()
    scene = (scene or "").strip()
    kind = (kind or "").strip().lower()
    if kind and kind not in _SOUNDTRACK_KINDS:
        return _st_err(
            f"kind must be one of {', '.join(_SOUNDTRACK_KINDS)}, "
            f"not {kind!r}", action=action)
    if action == "lookup" and not query and not work:
        return _st_err(
            "lookup needs a query — a show or film, optionally "
            "S1E2 — or work=<title> with season/episode",
            action=action)
    if action == "song" and not track:
        return _st_err("song needs a track title", action=action)
    if action == "clip" and not path:
        return _st_err("clip needs an audio path", action=action)
    if action == "add":
        missing = [label for label, value in
                   (("work", work), ("track", track),
                    ("artist", artist), ("scene", scene))
                   if not value]
        if missing:
            return _st_err(
                "add needs " + ", ".join(
                    f"{label}=<...>" for label in missing)
                + " — a placement names its work, song, artist "
                  "and the scene it plays in", action=action)
        if (kind or "tv") != "tv" and (season is not None
                                       or episode is not None):
            return _st_err(
                f"a {kind} placement has no season/episode — "
                "leave them off, or kind=tv", action=action)
        if (season is None) != (episode is None):
            return _st_err(
                "add takes season and episode together (S1E2), "
                "or neither for a whole work", action=action)
    if action == "vote" and (not work or not track):
        return _st_err(
            "vote needs work=<title> and track=<title>",
            action=action)

    from ..music_sources.placements import (
        SEED_PLACEMENTS,
        Placement,
        PlacementStore,
        default_store_path,
        format_placement_reply,
        format_reverse_reply,
        open_store,
        placements_for_clip,
    )
    from ..music_sources.placements import (
        lookup as organ_lookup,
    )

    home_path = _st_home(home, context)
    store_path = default_store_path(home_path)
    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(SOUNDTRACK_QUERY_ACTIONS),
        "post_only": [a for a in SOUNDTRACK_QUERY_ACTIONS
                      if soundtrack_is_write(a)],
        "source": _SOUNDTRACK_SOURCE}

    # Writes (and clip identification) open the durable store
    # exactly as the brain tool does — created and seeded. Reads
    # create nothing: a fresh home answers from the seed catalogue
    # in memory, named as such, until the first write lands it.
    store_present = store_path.is_file()
    try:
        if action in _SOUNDTRACK_WRITE_ACTIONS:
            store = open_store(home_path)
            store_present = True
        elif store_present:
            store = PlacementStore(store_path)
        else:
            store = PlacementStore(":memory:")
            store.seed()
    except Exception as exc:  # noqa: BLE001 — named, not faked
        return _st_err(f"soundtrack store unavailable: {exc}",
                       kind="unavailable", action=action)
    recovered = bool(getattr(store, "recovered_from_corruption",
                             False))
    corrupt_backup = str(getattr(store, "corrupt_backup", "") or "")
    if recovered and action not in _SOUNDTRACK_WRITE_ACTIONS:
        # The corrupt file was moved aside and a fresh store
        # opened; refill the seed so reads answer the catalogue
        # the brain would see, and name the recovery.
        store.seed()
        store_present = True
    store_meta = {"store_present": store_present,
                  "store_path": str(store_path),
                  "recovered_from_corruption": recovered,
                  "corrupt_backup": corrupt_backup}

    def all_rows() -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for entry in store.all_works():
            for placement in store.songs_for_work(
                    entry["work_title"], entry["work_kind"]):
                rows.append(_st_with_play(placement.to_dict()))
        rows.sort(key=lambda r: (str(r["work_title"]).lower(),
                                 r["season"], r["episode"],
                                 str(r["track_title"]).lower(),
                                 str(r["track_artist"]).lower()))
        return rows

    def filtered(rows: list[dict[str, Any]]):
        needle = query.lower()
        out = []
        for row in rows:
            if kind and row["work_kind"] != kind:
                continue
            if work and work.lower() not in \
                    str(row["work_title"]).lower():
                continue
            if track and track.lower() not in \
                    str(row["track_title"]).lower():
                continue
            if artist and artist.lower() not in \
                    str(row["track_artist"]).lower():
                continue
            if season is not None and row["season"] != season:
                continue
            if episode is not None and row["episode"] != episode:
                continue
            if needle and needle not in " ".join(
                    str(row[key]) for key in
                    ("work_title", "track_title", "track_artist",
                     "scene_note", "episode_title")).lower():
                continue
            out.append(row)
        return out

    try:
        if action in ("status", "home", "actions"):
            rows = [{"name": a, "write": soundtrack_is_write(a)}
                    for a in SOUNDTRACK_QUERY_ACTIONS]
            if query:
                rows = [r for r in rows
                        if query.lower() in r["name"]]
            page, meta = _st_page(rows, limit, offset)
            works = store.all_works()
            return {**base, "catalogue": page, **meta, **store_meta,
                    "placements": store.count(),
                    "works": len(works),
                    "seed_placements": len(SEED_PLACEMENTS),
                    "kinds": list(_SOUNDTRACK_KINDS),
                    "note": ("lookup takes query=<work [S1E2]>; "
                             "song takes track=<title>; "
                             "catalogue/works/placements page the "
                             "recorded placements; add/vote/clip "
                             "are POST-only"
                             + ("" if store_present else
                                "; no store yet — the seed "
                                "catalogue answers until the "
                                "first add lands it")),
                    "reply": "Soundtrack actions: " + ", ".join(
                        r["name"] + (" (POST-only)"
                                     if r["write"] else "")
                        for r in page)}
        if action == "works":
            counts: dict[tuple[str, str], int] = {}
            for row in all_rows():
                key = (row["work_id"], row["work_kind"])
                counts[key] = counts.get(key, 0) + 1
            rows = [{**entry,
                     "placements": counts.get(
                         (entry["work_id"], entry["work_kind"]), 0)}
                    for entry in store.all_works()]
            if kind:
                rows = [r for r in rows if r["work_kind"] == kind]
            if query:
                rows = [r for r in rows if query.lower() in
                        r["work_title"].lower()]
            page, meta = _st_page(rows, limit, offset)
            lines = [f"Soundtrack works ({meta['total']}):"] + [
                f"• {r['work_title']} ({r['work_kind']}) — "
                f"{r['placements']} placement(s)" for r in page]
            return {**base, "works": page, **meta, **store_meta,
                    "reply": "\n".join(lines)}
        if action in ("catalogue", "placements"):
            rows = filtered(all_rows())
            page, meta = _st_page(rows, limit, offset)
            label = "catalogue" if action == "catalogue" \
                else "placements"
            lines = [f"Soundtrack {label} ({meta['total']}):"]
            for row in page:
                where = str(row["work_title"])
                if row["season"] >= 0 and row["episode"] >= 0:
                    where += f" S{row['season']}E{row['episode']}"
                lines.append(
                    f"• {row['track_title']} — "
                    f"{row['track_artist']} in {where} "
                    f"[{row['trust_label']}]")
            return {**base, "placements": page, **meta,
                    **store_meta, "reply": "\n".join(lines)}
        if action == "lookup":
            asked = query
            if not asked:
                asked = work
                if season is not None and episode is not None:
                    asked += f" S{season}E{episode}"
                elif season is not None:
                    asked += f" season {season}"
                elif episode is not None:
                    asked += f" episode {episode}"
            answer = organ_lookup(store, asked)
            if not answer.get("ok"):
                return {**_st_err(
                    str(answer.get("error")
                        or "soundtrack lookup failed"),
                    kind=str(answer.get("error_kind")
                             or "not_found"), action=action),
                    "suggestions": answer.get("suggestions") or [],
                    **store_meta,
                    "reply": format_placement_reply(answer)}
            rows = [_st_with_play(dict(row))
                    for row in answer.get("placements") or []]
            page, meta = _st_page(rows, limit, offset)
            out = {**base, **answer, "ok": True,
                   "placements": page, **meta, **store_meta}
            out["reply"] = format_placement_reply(
                {**answer, "placements": page})
            return out
        if action == "song":
            rows = [_st_with_play(dict(row)) for row in
                    store.works_for_track(track, artist or None)]
            if not rows:
                message = (f"no placements recorded for "
                           f"“{track}” yet — add one with "
                           "/soundtrack add.")
                return {**_st_err(message, kind="not_found",
                                  action=action),
                        "track": track, "artist": artist,
                        "placements": [], **store_meta}
            page, meta = _st_page(rows, limit, offset)
            return {**base, "track": track, "artist": artist,
                    "placements": page, **meta, **store_meta,
                    "reply": format_reverse_reply(page)}
        if action == "clip":
            # identify_fn=None is the production fingerprint leg;
            # False means this surface has no identifier, named
            # unavailable by the organ rather than faked.
            answer = placements_for_clip(
                store, path,
                identify_fn=(None if identify_fn is False
                             else identify_fn or _identify_clip))
            if not answer.get("ok"):
                return {**_st_err(
                    str(answer.get("error")
                        or "soundtrack clip lookup failed"),
                    kind=str(answer.get("error_kind")
                             or "not_found"), action=action),
                    "track": answer.get("track", ""),
                    "artist": answer.get("artist", ""),
                    "placements": [], **store_meta,
                    "reply": format_placement_reply(answer)}
            rows = [_st_with_play(dict(row))
                    for row in answer.get("placements") or []]
            page, meta = _st_page(rows, limit, offset)
            return {**base, **answer, "ok": True,
                    "placements": page, **meta, **store_meta,
                    "reply": format_reverse_reply(page)}
        if action == "add":
            placement = Placement(
                work_kind=kind or "tv", work_title=work,
                season=season if season is not None else -1,
                episode=episode if episode is not None else -1,
                scene_note=scene, track_title=track,
                track_artist=artist, provenance="owner",
                confidence=0.95)
            added = store.add(placement)
            row = _st_with_play(placement.to_dict())
            return {**base, "added": added, "placement": row,
                    "placements": [row], "count": 1, "total": 1,
                    "has_more": False, **store_meta,
                    "reply": (f"recorded: {track} — {artist} in "
                              f"{work}"
                              + (" — already recorded"
                                 if not added else ""))}
        # vote
        resolved = store.resolve_work(work)
        if not resolved:
            return {**_st_err(
                f"“{work}” is not in the catalogue",
                kind="not_found", action=action), **store_meta}
        existing = [p for p in store.songs_for_work(
            resolved[0]["work_title"])
            if p.track_title.strip().lower() == track.lower()]
        updated = store.vote(resolved[0]["work_id"], track,
                             confirm=confirm)
        if updated is None:
            if existing:
                return {**_st_err(
                    f"“{track}” in {resolved[0]['work_title']} is "
                    f"{existing[0].provenance}, not community — "
                    "only community placements take votes",
                    kind="refused", action=action), **store_meta}
            return {**_st_err(
                f"no community placement for “{track}” in "
                f"{resolved[0]['work_title']} to vote on",
                kind="not_found", action=action), **store_meta}
        row = _st_with_play(updated.to_dict())
        return {**base, "placement": row, "placements": [row],
                "count": 1, "total": 1, "has_more": False,
                **store_meta,
                "reply": (f"{updated.track_title} — "
                          f"{updated.trust_label()} "
                          f"(confidence {updated.confidence:.2f})")}
    except Exception as exc:  # noqa: BLE001 — named, not faked
        return _st_err(f"soundtrack {action} failed: {exc}",
                       kind="upstream", action=action)
    finally:
        store.close()


def format_soundtrack_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not isinstance(out, dict) or not out.get("ok"):
        error = out.get("error") if isinstance(out, dict) else ""
        return f"Soundtrack: {error or 'failed'}"
    lines: list[str] = []
    action = out.get("action")
    if action in ("status", "home", "actions"):
        lines.append("Soundtrack actions:")
        lines += [f"• {r['name']}"
                  + (" (POST-only)" if r.get("write") else "")
                  for r in out.get("catalogue") or []]
        lines.append(
            f"Catalogue: {out.get('placements')} placement(s) "
            f"across {out.get('works')} work(s)"
            + ("" if out.get("store_present")
               else " (seed catalogue — no store yet)") + ".")
        if out.get("note"):
            lines.append(str(out["note"]))
    elif out.get("reply"):
        lines.append(str(out["reply"]))
        if action in ("lookup", "song", "clip"):
            for row in out.get("placements") or []:
                lines.append(
                    f"  {row.get('track_title')} — "
                    f"{row.get('track_artist')} "
                    f"[{row.get('provenance')}, confidence "
                    f"{row.get('confidence')}]")
    if out.get("has_more"):
        lines.append("…more — ask for the next page.")
    lines.append(f"Provenance: {out.get('source')}")
    return "\n".join(lines)


def register(registry: Any) -> None:
    """Attach the ``soundtrack`` tool to a registry."""
    context = registry.context

    @registry.register(
        "soundtrack",
        description=(
            "What song plays in a film or TV scene — the soundtrack "
            "index. Ask for a work and an episode and get the songs, "
            "the artists, the scene each plays in, its provenance and "
            "confidence, and the /play command that hears it. A clip "
            "can be identified first through Devon's own fingerprint "
            "memory, then answered from the catalogue. An unknown work "
            "or song is refused honestly, never invented. "
            "action=<status|home|actions|catalogue|works|placements|"
            "lookup|song|clip|add|vote>; lookup takes "
            "query=<work [S1E2]>; song takes track=<title> and "
            "artist=<artist>; clip takes path=<audio file>; add takes "
            "work=<title>, kind=<tv|film|game>, season, episode, "
            "scene=<scene note>, track=<title>, artist=<artist>; vote "
            "takes work=<title>, track=<title>, confirm=<true|false>; "
            "catalogue/works/placements page with limit/offset and "
            "query/kind/season/episode filters. "
            "Returns ok, work, kind, season, episode, placements "
            "(each with track_title, track_artist, scene_note, "
            "provenance, confidence, verified, trust_label and "
            "play), or error."
        ),
        capability=Capability.DB_READ,
    )
    def soundtrack_tool(
        query: str = "",
        action: str = "lookup",
        track: str = "",
        artist: str = "",
        path: str = "",
        work: str = "",
        kind: str = "",
        season: Any = None,
        episode: Any = None,
        scene: str = "",
        confirm: bool = True,
        limit: int = 100000,
        offset: int = 0,
    ) -> dict[str, Any]:
        # One composition (wave 187): the tool delegates to
        # soundtrack_query exactly — an unknown action is refused
        # there instead of falling through to lookup, a garbage
        # kind/confirm/season is refused instead of silently
        # coerced, and every field is validated before any store
        # touch. The brain surface keeps its full-list shapes via
        # a large default page; add defaults kind to tv in the
        # query, other actions read kind as a filter.
        return soundtrack_query(
            action, query=query, track=track, artist=artist,
            path=path, work=work, kind=kind,
            season=season, episode=episode, scene=scene,
            confirm=confirm, limit=limit, offset=offset,
            context=context, identify_fn=_identify_clip)
