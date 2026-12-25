"""Streaming organ (Wave-1 media/streaming parity; wave-89 query
composition: ``streaming_query`` adds paging/status/genres over the
same organ, wired to plain ``/streaming …`` verbs on every chat
surface and ``GET /v1/devon/streaming`` — existing tool, command
and endpoint, so the census does not move).

``streaming`` — Devon's native film/show/drama discovery: search,
details, seasons/episodes, similar, trending/home, subtitles and
playable sources, in plain words ("find the show Breaking Bad",
"episodes of Dark season 1", "where can I stream Night of the
Living Dead legally").

Provenance is the contract, not decoration. Every result names the
rung that produced it (TVMaze for shows, Internet Archive for
movies/drama and playable files), the canonical page URL, and when
it was retrieved. Playable sources are only ever Internet Archive
files whose item metadata is public (dark/restricted items are
refused, never linked) plus the title's official site when TVMaze
names one; commercial availability is the ``watch_offers`` organ's
job and is pointed to, never duplicated or guessed. No pirate
stream/download source is ever returned. A public Archive file
whose item states no license is labelled exactly that — public is
not dressed up as a lawfulness claim Devon cannot support.
"""

from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from typing import Any

__all__ = ["register", "streaming", "streaming_query",
           "format_streaming_query", "STREAMING_QUERY_ACTIONS",
           "search_titles", "title_details",
           "episodes", "sources", "subtitles", "trending"]

_TVMAZE = "https://api.tvmaze.com"
_ARCHIVE = "https://archive.org"
_UA = "nomorals-devon-streaming/1.0"
_TIMEOUT = 15
_VIDEO_EXTS = (".mp4", ".mkv", ".webm", ".ogv", ".avi", ".mov", ".m4v")
_SUB_EXTS = (".srt", ".vtt", ".ass", ".sbv")
_TAG = re.compile(r"<[^>]+>")
_IDENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_ARCHIVE_SERVER = re.compile(r"^(?:[a-z0-9-]+\.)*archive\.org$")
_ARCHIVE_DIR = re.compile(r"^(?:/\d+)?/items/([A-Za-z0-9][A-Za-z0-9._-]*)$")


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    """Named failure: ``error_kind`` separates the caller's mistake
    (bad_input / not_found / refused) from an upstream rung failure,
    so HTTP callers can answer 400 vs 502 honestly."""
    return {"ok": False, "error": message, "error_kind": kind, **extra}


def _valid_ident(rung: str, ident: str) -> bool:
    """Identifiers are single path segments, never traversal."""
    if rung == "tvmaze":
        return ident.isdigit()
    return bool(_IDENT.match(ident)) and ".." not in ident


def _http_url(value: Any) -> str | None:
    """Only http(s) URLs with a host are ever surfaced as links."""
    text = str(value or "").strip()
    if not text or any(c.isspace() or ord(c) < 32 for c in text):
        return None
    parts = urllib.parse.urlparse(text)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    if parts.username or parts.password:
        # Credential-bearing URLs are never surfaced: they would leak
        # someone's secret into results and logs.
        return None
    return text


def _license_label(license_url: Any) -> str:
    if license_url:
        return "license as stated by the Archive item"
    return ("license not stated by the Archive item — public file, "
            "lawfulness not claimed")


def _coerce_int(value: Any, name: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be an integer, got {value!r}") from None


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _fetch_json(url: str, fetcher: Any = None) -> Any:
    """One JSON GET. ``fetcher(url) -> parsed`` is injectable so
    tests run on fixtures with no network."""
    if fetcher is not None:
        return fetcher(url)
    request = urllib.request.Request(url, headers={"User-Agent": _UA})
    with urllib.request.urlopen(request, timeout=_TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _prov(source: str, url: str) -> dict[str, str]:
    return {"source": source, "source_url": url, "retrieved_at": _now()}


def _clean(text: Any) -> str:
    return _TAG.sub("", str(text or "")).strip()


def _show_row(show: dict[str, Any]) -> dict[str, Any]:
    network = show.get("network") or show.get("webChannel") or {}
    return {
        "kind": "show",
        "id": f"tvmaze:{show.get('id')}",
        "title": show.get("name"),
        "year": (show.get("premiered") or "")[:4] or None,
        "genres": show.get("genres") or [],
        "status": show.get("status"),
        "runtime_minutes": show.get("averageRuntime") or show.get("runtime"),
        "rating": (show.get("rating") or {}).get("average"),
        "network": network.get("name"),
        "language": show.get("language"),
        "summary": _clean(show.get("summary"))[:600] or None,
        "official_site": _http_url(show.get("officialSite")),
        **_prov("TVMaze", _http_url(show.get("url")) or _TVMAZE),
    }


def _archive_row(doc: dict[str, Any]) -> dict[str, Any]:
    ident = doc.get("identifier")
    return {
        "kind": "movie",
        "id": f"archive:{ident}",
        "title": doc.get("title"),
        "year": doc.get("year"),
        "downloads": doc.get("downloads"),
        "license": doc.get("licenseurl") or None,
        "license_label": _license_label(doc.get("licenseurl")),
        **_prov("Internet Archive",
                f"{_ARCHIVE}/details/{urllib.parse.quote(str(ident), safe='')}"),
    }


def _archive_search(query: str, rows: int, fetcher: Any,
                    sort: str = "", drama: bool = False) -> list[dict[str, Any]]:
    clause = f"title:({query}) AND mediatype:movies"
    if drama:
        clause += " AND subject:(drama)"
    q = urllib.parse.quote(clause)
    url = (f"{_ARCHIVE}/advancedsearch.php?q={q}"
           "&fl[]=identifier&fl[]=title&fl[]=year&fl[]=downloads"
           f"&fl[]=licenseurl&rows={rows}&output=json")
    if sort:
        url += f"&sort[]={urllib.parse.quote(sort)}"
    data = _fetch_json(url, fetcher)
    docs = ((data or {}).get("response") or {}).get("docs") or []
    return [_archive_row(d) for d in docs
            if _valid_ident("archive", str(d.get("identifier") or ""))]


def _merge_rungs(show_rows: list[dict[str, Any]],
                 archive_rows: list[dict[str, Any]],
                 limit: int) -> list[dict[str, Any]]:
    """Merge rungs without crowding: when both rungs returned rows,
    Archive keeps a reserved share (a third of the limit, at least
    one row) so a long TVMaze hit list cannot slice it out entirely.
    Unused slots backfill from the other rung; order within a rung
    is preserved."""
    if not show_rows or not archive_rows or limit < 2:
        return (show_rows + archive_rows)[:limit]
    archive_slots = min(len(archive_rows), max(1, limit // 3))
    show_slots = min(len(show_rows), limit - archive_slots)
    archive_slots = min(len(archive_rows), limit - show_slots)
    return show_rows[:show_slots] + archive_rows[:archive_slots]


def search_titles(query: str, kind: str = "all", limit: int = 8,
                  fetcher: Any = None) -> dict[str, Any]:
    """Search shows (TVMaze) and movies (Internet Archive).

    kind: all|show|movie|drama. ``drama`` is the short-drama lane:
    TVMaze drama-genre shows with a short average runtime plus
    Archive drama titles — labelled as such, never dressed up as a
    dedicated drama service Devon does not run.
    """
    query = (query or "").strip()
    kind = (kind or "all").strip().lower()
    if not query:
        return _err("bad_input", "search needs a title query")
    if kind not in ("all", "show", "movie", "drama"):
        return _err("bad_input",
                    f"unknown kind {kind!r} (want all|show|movie|drama)")
    try:
        limit = max(1, min(_coerce_int(limit or 8, "limit"), 25))
    except ValueError as exc:
        return _err("bad_input", str(exc))
    show_rows: list[dict[str, Any]] = []
    archive_rows: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    attempted: list[str] = []
    if kind in ("all", "show", "drama"):
        attempted.append("TVMaze")
        try:
            url = f"{_TVMAZE}/search/shows?q={urllib.parse.quote(query)}"
            for hit in _fetch_json(url, fetcher) or []:
                show = hit.get("show") or {}
                if kind == "drama":
                    runtime = (show.get("averageRuntime")
                               or show.get("runtime") or 999)
                    if "Drama" not in (show.get("genres") or []):
                        continue
                    if runtime > 30:
                        continue
                row = _show_row(show)
                if kind == "drama":
                    row["lane"] = "short-drama"
                    row["lane_label"] = (
                        "short-runtime drama-genre show (TVMaze) — "
                        "Devon's short-drama lane, not a drama service")
                show_rows.append(row)
        except Exception as exc:  # noqa: BLE001 - rung named, not hidden
            errors["TVMaze"] = str(exc)[:200]
    if kind in ("all", "movie", "drama"):
        attempted.append("Internet Archive")
        try:
            found = _archive_search(query, limit, fetcher,
                                    drama=kind == "drama")
            if kind == "drama":
                for row in found:
                    row["lane"] = "short-drama"
                    row["lane_label"] = (
                        "Archive drama-subject title — Devon's "
                        "short-drama lane, not a drama service")
            archive_rows.extend(found)
        except Exception as exc:  # noqa: BLE001
            errors["Internet Archive"] = str(exc)[:200]
    results = _merge_rungs(show_rows, archive_rows, limit)
    if not results and errors and len(errors) == len(attempted):
        return _err("rung_failed", "every search rung failed",
                    rung_errors=errors, results=[])
    text = _format_rows(results, query)
    if errors:
        text += "\n" + _rung_failure_label(errors)
    return {"ok": True, "query": query, "kind": kind,
            "results": results, "rung_errors": errors,
            "partial": bool(errors), "text": text}


def _rung_failure_label(errors: dict[str, str]) -> str:
    """A surviving rung never silently covers a failed one."""
    named = "; ".join(f"{rung} rung failed ({msg})"
                      for rung, msg in sorted(errors.items()))
    return f"⚠️ Partial results — {named}."


def _format_rows(rows: list[dict[str, Any]], query: str) -> str:
    if not rows:
        return f"No titles found for {query!r} on TVMaze or Internet Archive."
    lines = [f"🎬 {len(rows)} result(s) for {query!r}:"]
    for row in rows:
        bits = [str(row.get("title"))]
        if row.get("year"):
            bits.append(f"({row['year']})")
        bits.append(f"[{row['kind']} · {row['source']}]")
        if row.get("rating"):
            bits.append(f"★{row['rating']}")
        lines.append("- " + " ".join(bits) + f"  id={row['id']}")
    return "\n".join(lines)


def _parse_id(ref: str) -> tuple[str, str]:
    ref = (ref or "").strip()
    if ":" in ref:
        rung, _, ident = ref.partition(":")
        return rung.strip().lower(), ident.strip()
    if ref.isdigit():
        return "tvmaze", ref
    return "archive", ref


def title_details(ref: str, fetcher: Any = None) -> dict[str, Any]:
    rung, ident = _parse_id(ref)
    if not ident:
        return _err("bad_input", "details needs an id from search")
    if rung in ("tvmaze", "archive") and not _valid_ident(rung, ident):
        return _err("bad_input",
                    f"invalid {rung} identifier {ident!r} — identifiers "
                    "are single path segments, traversal refused")
    try:
        if rung == "tvmaze":
            url = f"{_TVMAZE}/shows/{urllib.parse.quote(ident, safe='')}"
            show = _fetch_json(url, fetcher)
            if not show or not show.get("id"):
                return _err("not_found", f"no TVMaze show {ident!r}")
            if str(show.get("id")) != ident:
                return _err("rung_failed",
                            f"TVMaze returned show {show.get('id')!r} for "
                            f"requested id {ident!r} — mismatch refused")
            row = _show_row(show)
            row["premiered"] = show.get("premiered")
            row["ended"] = show.get("ended")
            row["schedule"] = show.get("schedule")
            row["externals"] = show.get("externals") or {}
            return {"ok": True, "title": row,
                    "text": _format_rows([row], str(row["title"]))}
        if rung == "archive":
            meta = _archive_meta(ident, fetcher)
            if meta.get("ok") is False:
                return meta
            md = meta.get("metadata") or {}
            row = _archive_row({"identifier": ident,
                                "title": md.get("title"),
                                "year": md.get("year") or md.get("date"),
                                "licenseurl": md.get("licenseurl")})
            row["description"] = _clean(md.get("description"))[:800] or None
            row["creator"] = md.get("creator")
            row["rights"] = md.get("rights") or None
            return {"ok": True, "title": row,
                    "text": _format_rows([row], str(row["title"]))}
        return _err("bad_input",
                    f"unknown id rung {rung!r} (want tvmaze:|archive:)")
    except Exception as exc:  # noqa: BLE001
        return _err("rung_failed", f"details rung failed: {exc}"[:300])


def episodes(ref: str, season: int = 0,
             fetcher: Any = None) -> dict[str, Any]:
    """Seasons + episodes for a TVMaze show id."""
    rung, ident = _parse_id(ref)
    if rung != "tvmaze" or not ident:
        return _err("bad_input",
                    "episodes needs a tvmaze:<id> show from search")
    if not _valid_ident(rung, ident):
        return _err("bad_input",
                    f"invalid tvmaze identifier {ident!r} — traversal refused")
    try:
        season = _coerce_int(season or 0, "season")
    except ValueError as exc:
        return _err("bad_input", str(exc))
    try:
        url = f"{_TVMAZE}/shows/{urllib.parse.quote(ident, safe='')}/episodes"
        raw = _fetch_json(url, fetcher) or []
    except Exception as exc:  # noqa: BLE001
        return _err("rung_failed", f"TVMaze episodes failed: {exc}"[:300])
    rows = [{
        "season": ep.get("season"), "number": ep.get("number"),
        "name": ep.get("name"), "airdate": ep.get("airdate"),
        "runtime_minutes": ep.get("runtime"),
        "rating": (ep.get("rating") or {}).get("average"),
        "summary": _clean(ep.get("summary"))[:300] or None,
        **_prov("TVMaze", ep.get("url") or url),
    } for ep in raw]
    seasons = sorted({r["season"] for r in rows if r["season"]})
    if season:
        rows = [r for r in rows if r["season"] == season]
    lines = [f"📺 {len(seasons)} season(s), {len(rows)} episode(s) shown:"]
    lines += [f"- S{r['season']}E{r['number']} {r['name']} "
              f"({r['airdate'] or 'unaired'})" for r in rows[:40]]
    return {"ok": True, "show_id": f"tvmaze:{ident}", "seasons": seasons,
            "episodes": rows, "text": "\n".join(lines)}


def _archive_meta(ident: str, fetcher: Any) -> dict[str, Any]:
    if not _valid_ident("archive", ident):
        return _err("bad_input",
                    f"invalid archive identifier {ident!r} — traversal refused")
    url = f"{_ARCHIVE}/metadata/{urllib.parse.quote(ident, safe='')}"
    meta = _fetch_json(url, fetcher) or {}
    if meta.get("is_dark"):
        return _err("refused",
                    f"archive item {ident!r} is dark/restricted — "
                    "refused, not linked",
                    **_prov("Internet Archive",
                            f"{_ARCHIVE}/details/{ident}"))
    if not meta.get("files") and not meta.get("metadata"):
        return _err("not_found", f"no Internet Archive item {ident!r}")
    named = str((meta.get("metadata") or {}).get("identifier") or "")
    if named and named != ident:
        return _err("rung_failed",
                    f"Internet Archive returned item {named!r} for "
                    f"requested id {ident!r} — mismatch refused")
    return meta


def _archive_files(ident: str, fetcher: Any,
                   exts: tuple[str, ...]) -> dict[str, Any]:
    meta = _archive_meta(ident, fetcher)
    if meta.get("ok") is False:
        return meta
    md = meta.get("metadata") or {}
    server = str(meta.get("server") or "archive.org").strip().lower()
    directory = str(meta.get("dir") or f"/items/{ident}")
    dir_match = _ARCHIVE_DIR.match(directory)
    if (not _ARCHIVE_SERVER.match(server) or not dir_match
            or dir_match.group(1) != ident):
        return _err("rung_failed",
                    "Internet Archive metadata named an untrusted "
                    f"server/dir ({server!r} {directory!r}) — refused, "
                    "no file URLs built from it")
    files = []
    for entry in meta.get("files") or []:
        name = str(entry.get("name") or "")
        if "/" in name or "\\" in name or name in (".", ".."):
            continue
        if name.lower().endswith(exts):
            files.append({
                "file": name,
                "url": (f"https://{server}{directory}/"
                        f"{urllib.parse.quote(name, safe='')}"),
                "format": entry.get("format"),
                "size_bytes": entry.get("size"),
                "license": md.get("licenseurl") or None,
                "license_label": _license_label(md.get("licenseurl")),
                "rights": md.get("rights") or None,
                **_prov("Internet Archive",
                        f"{_ARCHIVE}/details/{ident}"),
            })
    return {"ok": True, "files": files, "title": md.get("title")}


def sources(ref: str, fetcher: Any = None) -> dict[str, Any]:
    """Lawful playable sources for a title id.

    Archive ids yield their public video files with license/rights
    as the item states them. TVMaze shows yield the official site
    (when named) and a pointer to ``watch_offers`` for commercial
    availability — never a pirate stream, never a guessed link.
    """
    rung, ident = _parse_id(ref)
    if rung in ("tvmaze", "archive") and ident and not _valid_ident(rung, ident):
        return _err("bad_input",
                    f"invalid {rung} identifier {ident!r} — traversal refused")
    if rung == "archive" and ident:
        try:
            got = _archive_files(ident, fetcher, _VIDEO_EXTS)
        except Exception as exc:  # noqa: BLE001
            return _err("rung_failed",
                        f"Internet Archive failed: {exc}"[:300])
        if got.get("ok") is False:
            return got
        files = got["files"]
        text = (f"▶️ {len(files)} playable Archive file(s) for "
                f"{got.get('title') or ident}:"
                if files else
                f"No playable video files on Archive item {ident!r}.")
        if files and any(not f.get("license") for f in files):
            text += (" License not stated by the item — public file, "
                     "lawfulness not claimed.")
        return {"ok": True, "id": f"archive:{ident}", "sources": files,
                "text": text}
    if rung == "tvmaze" and ident:
        detail = title_details(ref, fetcher)
        if not detail.get("ok"):
            return detail
        row = detail["title"]
        out = []
        if row.get("official_site"):
            out.append({"kind": "official_site",
                        "url": row["official_site"],
                        **_prov("TVMaze", row["source_url"])})
        return {"ok": True, "id": f"tvmaze:{ident}", "sources": out,
                "commercial_availability": (
                    "use the watch_offers tool (title + territory) for "
                    "legal stream/rent/buy offers with checked dates"),
                "text": (f"▶️ Official site for {row['title']}: "
                         f"{row['official_site']}" if out else
                         f"No official site named for {row['title']}; "
                         "ask watch_offers where it streams legally.")}
    return _err("bad_input", "sources needs an id from search")


def subtitles(ref: str, fetcher: Any = None) -> dict[str, Any]:
    """Subtitle files attached to a public Archive item.

    Named honestly: Devon has no keyed subtitle-service rung, so
    shows/commercial titles return that fact instead of a scrape.
    """
    rung, ident = _parse_id(ref)
    if rung == "archive" and ident and not _valid_ident(rung, ident):
        return _err("bad_input",
                    f"invalid archive identifier {ident!r} — traversal refused")
    if rung != "archive" or not ident:
        return {"ok": True, "id": ref, "subtitles": [],
                "text": ("No subtitle rung for this title — Devon only "
                         "serves subtitle files attached to public "
                         "Internet Archive items.")}
    try:
        got = _archive_files(ident, fetcher, _SUB_EXTS)
    except Exception as exc:  # noqa: BLE001
        return _err("rung_failed", f"Internet Archive failed: {exc}"[:300])
    if got.get("ok") is False:
        return got
    return {"ok": True, "id": f"archive:{ident}",
            "subtitles": got["files"],
            "text": f"💬 {len(got['files'])} subtitle file(s) on {ident}."}


def trending(limit: int = 10, fetcher: Any = None) -> dict[str, Any]:
    """Home/trending: today's TVMaze schedule (by show weight) plus
    most-downloaded Archive movies. Each row keeps its rung."""
    try:
        limit = max(1, min(_coerce_int(limit or 10, "limit"), 25))
    except ValueError as exc:
        return _err("bad_input", str(exc))
    show_rows: list[dict[str, Any]] = []
    archive_rows: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    try:
        day = time.strftime("%Y-%m-%d", time.gmtime())
        url = f"{_TVMAZE}/schedule?date={day}"
        seen: set[Any] = set()
        for entry in _fetch_json(url, fetcher) or []:
            show = entry.get("show") or {}
            if show.get("id") in seen:
                continue
            seen.add(show.get("id"))
            show_rows.append(_show_row(show))
        show_rows.sort(key=lambda r: -(r.get("rating") or 0))
    except Exception as exc:  # noqa: BLE001
        errors["TVMaze"] = str(exc)[:200]
    try:
        archive_rows = _archive_search(
            "*", limit, fetcher, sort="downloads desc")
    except Exception as exc:  # noqa: BLE001
        errors["Internet Archive"] = str(exc)[:200]
    rows = _merge_rungs(show_rows, archive_rows, limit)
    if not rows and len(errors) == 2:
        return _err("rung_failed", "every trending rung failed",
                    rung_errors=errors, results=[])
    text = _format_rows(rows, "trending")
    if errors:
        text += "\n" + _rung_failure_label(errors)
    return {"ok": True, "results": rows, "rung_errors": errors,
            "partial": bool(errors), "text": text}


def similar(ref: str, limit: int = 8,
            fetcher: Any = None) -> dict[str, Any]:
    """Similar titles: same-genre TVMaze search for shows; Archive
    title-token search for movies. Method named in the result."""
    try:
        limit = max(1, min(_coerce_int(limit or 8, "limit"), 25))
    except ValueError as exc:
        return _err("bad_input", str(exc))
    detail = title_details(ref, fetcher)
    if not detail.get("ok"):
        return detail
    row = detail["title"]
    genres = row.get("genres") or []
    query = genres[0] if genres else str(row.get("title") or "")
    found = search_titles(query, kind=row["kind"], limit=limit + 1,
                          fetcher=fetcher)
    if not found.get("ok"):
        return found
    rows = [r for r in found["results"] if r["id"] != row["id"]][:limit]
    return {"ok": True, "id": row["id"], "method": f"shared genre/title "
            f"token {query!r} via the same rungs", "results": rows,
            "text": _format_rows(rows, f"similar to {row['title']}")}


_ACTIONS = ("search", "details", "episodes", "seasons", "sources",
            "subtitles", "trending", "home", "similar", "suggest")


def streaming(action: str = "search", query: str = "", ref: str = "",
              kind: str = "all", season: int = 0, limit: int = 8,
              fetcher: Any = None) -> dict[str, Any]:
    action = (action or "search").strip().lower()
    if action not in _ACTIONS:
        error = (f"unknown streaming action {action!r} "
                 f"(want {'|'.join(_ACTIONS)})")
        return _err("bad_input", error, text=error)
    if action in ("search", "suggest"):
        return search_titles(query or ref, kind, limit, fetcher)
    if action == "details":
        return title_details(ref or query, fetcher)
    if action in ("episodes", "seasons"):
        return episodes(ref or query, season, fetcher)
    if action == "sources":
        return sources(ref or query, fetcher)
    if action == "subtitles":
        return subtitles(ref or query, fetcher)
    if action in ("trending", "home"):
        return trending(limit, fetcher)
    return similar(ref or query, limit, fetcher)


STREAMING_QUERY_ACTIONS = _ACTIONS + ("status", "genres")

_KINDS = ("all", "show", "movie", "drama")


def _page(rows: list[Any], limit: int, offset: int) -> dict[str, Any]:
    total = len(rows)
    page = rows[offset:offset + limit]
    return {"count": len(page), "total": total, "limit": limit,
            "offset": offset, "has_more": offset + len(page) < total}


def streaming_query(action: str = "search", *, query: str = "",
                    ref: str = "", kind: str = "all",
                    season: int = 0, limit: int = 8, offset: int = 0,
                    fetcher: Any = None) -> dict[str, Any]:
    """Query composition over the streaming organ (wave 89).

    Same rungs and provenance as :func:`streaming`, plus what a
    phone surface needs: validated paging (``limit``/``offset``
    with ``count``/``total``/``has_more``), a no-network ``status``
    naming the rungs and actions, and ``genres`` derived from the
    trending shelf with its method named. Any title words pass
    through as-is. Empty results are an honest ``ok``; a missing
    title stays ``not_found``; bad shapes are ``bad_input`` —
    never a silent no-reply. ``fetcher`` is injectable so the
    composition is provable on fixtures, no network."""
    act = (action or "search").strip().lower()
    if act in ("list", "find"):
        act = "search"
    if act not in STREAMING_QUERY_ACTIONS:
        return _err("bad_input",
                    f"unknown action {action!r}; actions are "
                    + ", ".join(STREAMING_QUERY_ACTIONS))
    kind = (kind or "all").strip().lower()
    if kind not in _KINDS:
        return _err("bad_input",
                    f"unknown kind {kind!r} (want {'|'.join(_KINDS)})")
    try:
        limit = _coerce_int(limit, "limit")
        offset = _coerce_int(offset, "offset")
        season = _coerce_int(season, "season")
    except ValueError as exc:
        return _err("bad_input", str(exc))
    if limit < 1 or offset < 0 or season < 0:
        return _err("bad_input", "limit >= 1, offset/season >= 0")
    limit = min(limit, 25)
    if act == "status":
        return {"ok": True, "action": "status",
                "rungs": ["TVMaze (shows)", "Internet Archive "
                          "(movies/drama, playable files)"],
                "actions": list(STREAMING_QUERY_ACTIONS),
                "kinds": list(_KINDS),
                "text": ("🎬 Streaming: search/details/episodes/"
                         "sources/subtitles/trending/similar over "
                         "TVMaze + Internet Archive. Try: "
                         "/streaming trending · /streaming search "
                         "dark · /streaming episodes tvmaze:169")}
    if act == "genres":
        shelf = trending(25, fetcher)
        if not shelf.get("ok"):
            return shelf
        counts: dict[str, int] = {}
        for row in shelf.get("results") or []:
            for genre in row.get("genres") or []:
                counts[str(genre)] = counts.get(str(genre), 0) + 1
        rows = [{"genre": g, "titles": n} for g, n in
                sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
        page = _page(rows, limit, offset)
        return {"ok": True, "action": "genres",
                "method": "genre counts over the trending shelf",
                "genres": rows[offset:offset + limit], **page,
                "text": "🎭 Genres on the trending shelf: "
                        + (", ".join(f"{r['genre']} ({r['titles']})"
                                     for r in rows[:12])
                           or "none named")}
    # Fetch the full shelf (organ cap 25) then page: rung merging
    # interleaves by limit, so a smaller fetch would reshuffle
    # pages and repeat rows across offsets.
    fetch = 25
    out = streaming(action=act, query=query, ref=ref, kind=kind,
                    season=season, limit=fetch, fetcher=fetcher)
    if not out.get("ok"):
        return out
    out = dict(out)
    out["action"] = act
    for key in ("results", "episodes", "files"):
        rows = out.get(key)
        if isinstance(rows, list):
            page = _page(rows, limit, offset)
            out[key] = rows[offset:offset + limit]
            out.update(page)
            if key == "results" and (offset or page["has_more"]):
                out["text"] = _format_rows(
                    out[key], str(out.get("query") or act))
            break
    return out


def format_streaming_query(report: dict[str, Any]) -> str:
    """Plain-words rendering for every chat surface."""
    if not report.get("ok"):
        return f"🎬 {report.get('error') or 'streaming failed'}"
    text = str(report.get("text") or "").strip()
    if text:
        if report.get("has_more"):
            text += ("\n…more available — ask with a higher "
                     "offset/page.")
        return text
    return "🎬 Nothing came back for that."


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "streaming",
        description=(
            "Native film/show/short-drama discovery with honest "
            "provenance. Plain words: 'find the show Dark', "
            "'episodes of Breaking Bad season 1', 'stream Night of "
            "the Living Dead', 'what's trending'. Actions: search "
            "(query, kind=all|show|movie|drama), details (ref id "
            "from search), episodes/seasons (tvmaze id, season), "
            "sources (public Archive files with license as stated / official site only — "
            "never pirate links; commercial offers via watch_offers), "
            "subtitles (Archive-attached files), trending/home, "
            "similar. Every result names its rung (TVMaze / "
            "Internet Archive), canonical URL and retrieval time."
        ),
        capability=Capability.NET_OUT,
        needs_brain=False,
        read_only=True,
        annotations={"idempotent": True},
        parameters={
            "action": "str — search|details|episodes|seasons|sources|"
                      "subtitles|trending|home|similar|suggest",
            "query": "str — title words for search/suggest",
            "ref": "str — id from search, e.g. tvmaze:169 or "
                   "archive:night_of_the_living_dead",
            "kind": "str — all|show|movie|drama (search)",
            "season": "int — season filter for episodes (0 = all)",
            "limit": "int — max results (default 8, cap 25)",
        },
        examples=["find the show Dark",
                  "episodes of Breaking Bad season 1",
                  "stream Night of the Living Dead",
                  "what shows are trending"],
    )
    def streaming_tool(action: str = "search", query: str = "",
                       ref: str = "", kind: str = "all",
                       season: int = 0,
                       limit: int = 8) -> dict[str, Any]:
        return streaming(action=action, query=query, ref=ref, kind=kind,
                         season=season, limit=limit)
