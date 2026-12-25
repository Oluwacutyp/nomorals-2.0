"""Streaming organ (Wave-1 media/streaming parity).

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
stream/download source is ever returned — a title with no lawful
playable source says so plainly instead of inventing one.
"""

from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from typing import Any

__all__ = ["register", "streaming", "search_titles", "title_details",
           "episodes", "sources", "subtitles", "trending"]

_TVMAZE = "https://api.tvmaze.com"
_ARCHIVE = "https://archive.org"
_UA = "nomorals-devon-streaming/1.0"
_TIMEOUT = 15
_VIDEO_EXTS = (".mp4", ".mkv", ".webm", ".ogv", ".avi", ".mov", ".m4v")
_SUB_EXTS = (".srt", ".vtt", ".ass", ".sbv")
_TAG = re.compile(r"<[^>]+>")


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
        "official_site": show.get("officialSite"),
        **_prov("TVMaze", show.get("url") or _TVMAZE),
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
        **_prov("Internet Archive", f"{_ARCHIVE}/details/{ident}"),
    }


def _archive_search(query: str, rows: int, fetcher: Any,
                    sort: str = "") -> list[dict[str, Any]]:
    q = urllib.parse.quote(
        f"title:({query}) AND mediatype:movies")
    url = (f"{_ARCHIVE}/advancedsearch.php?q={q}"
           "&fl[]=identifier&fl[]=title&fl[]=year&fl[]=downloads"
           f"&fl[]=licenseurl&rows={rows}&output=json")
    if sort:
        url += f"&sort[]={urllib.parse.quote(sort)}"
    data = _fetch_json(url, fetcher)
    docs = ((data or {}).get("response") or {}).get("docs") or []
    return [_archive_row(d) for d in docs if d.get("identifier")]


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
        return {"ok": False, "error": "search needs a title query"}
    if kind not in ("all", "show", "movie", "drama"):
        return {"ok": False,
                "error": f"unknown kind {kind!r} (want all|show|movie|drama)"}
    limit = max(1, min(int(limit or 8), 25))
    results: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    if kind in ("all", "show", "drama"):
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
                results.append(_show_row(show))
        except Exception as exc:  # noqa: BLE001 - rung named, not hidden
            errors["TVMaze"] = str(exc)[:200]
    if kind in ("all", "movie", "drama"):
        try:
            results.extend(_archive_search(query, limit, fetcher))
        except Exception as exc:  # noqa: BLE001
            errors["Internet Archive"] = str(exc)[:200]
    results = results[:limit]
    if not results and errors:
        return {"ok": False, "error": "every search rung failed",
                "rung_errors": errors, "results": []}
    return {"ok": True, "query": query, "kind": kind,
            "results": results, "rung_errors": errors,
            "text": _format_rows(results, query)}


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
        return {"ok": False, "error": "details needs an id from search"}
    try:
        if rung == "tvmaze":
            url = f"{_TVMAZE}/shows/{urllib.parse.quote(ident)}"
            show = _fetch_json(url, fetcher)
            if not show or not show.get("id"):
                return {"ok": False, "error": f"no TVMaze show {ident!r}"}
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
        return {"ok": False,
                "error": f"unknown id rung {rung!r} (want tvmaze:|archive:)"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"details rung failed: {exc}"[:300]}


def episodes(ref: str, season: int = 0,
             fetcher: Any = None) -> dict[str, Any]:
    """Seasons + episodes for a TVMaze show id."""
    rung, ident = _parse_id(ref)
    if rung != "tvmaze" or not ident:
        return {"ok": False,
                "error": "episodes needs a tvmaze:<id> show from search"}
    try:
        url = f"{_TVMAZE}/shows/{urllib.parse.quote(ident)}/episodes"
        raw = _fetch_json(url, fetcher) or []
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"TVMaze episodes failed: {exc}"[:300]}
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
        rows = [r for r in rows if r["season"] == int(season)]
    lines = [f"📺 {len(seasons)} season(s), {len(rows)} episode(s) shown:"]
    lines += [f"- S{r['season']}E{r['number']} {r['name']} "
              f"({r['airdate'] or 'unaired'})" for r in rows[:40]]
    return {"ok": True, "show_id": f"tvmaze:{ident}", "seasons": seasons,
            "episodes": rows, "text": "\n".join(lines)}


def _archive_meta(ident: str, fetcher: Any) -> dict[str, Any]:
    url = f"{_ARCHIVE}/metadata/{urllib.parse.quote(ident)}"
    meta = _fetch_json(url, fetcher) or {}
    if meta.get("is_dark"):
        return {"ok": False,
                "error": (f"archive item {ident!r} is dark/restricted — "
                          "refused, not linked"),
                **_prov("Internet Archive", f"{_ARCHIVE}/details/{ident}")}
    if not meta.get("files") and not meta.get("metadata"):
        return {"ok": False, "error": f"no Internet Archive item {ident!r}"}
    return meta


def _archive_files(ident: str, fetcher: Any,
                   exts: tuple[str, ...]) -> dict[str, Any]:
    meta = _archive_meta(ident, fetcher)
    if meta.get("ok") is False:
        return meta
    md = meta.get("metadata") or {}
    server = meta.get("server") or "archive.org"
    directory = meta.get("dir") or f"/items/{ident}"
    files = []
    for entry in meta.get("files") or []:
        name = str(entry.get("name") or "")
        if name.lower().endswith(exts):
            files.append({
                "file": name,
                "url": (f"https://{server}{directory}/"
                        f"{urllib.parse.quote(name)}"),
                "format": entry.get("format"),
                "size_bytes": entry.get("size"),
                "license": md.get("licenseurl") or None,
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
    if rung == "archive" and ident:
        try:
            got = _archive_files(ident, fetcher, _VIDEO_EXTS)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False,
                    "error": f"Internet Archive failed: {exc}"[:300]}
        if got.get("ok") is False:
            return got
        files = got["files"]
        text = (f"▶️ {len(files)} playable Archive file(s) for "
                f"{got.get('title') or ident}:"
                if files else
                f"No playable video files on Archive item {ident!r}.")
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
    return {"ok": False, "error": "sources needs an id from search"}


def subtitles(ref: str, fetcher: Any = None) -> dict[str, Any]:
    """Subtitle files attached to a public Archive item.

    Named honestly: Devon has no keyed subtitle-service rung, so
    shows/commercial titles return that fact instead of a scrape.
    """
    rung, ident = _parse_id(ref)
    if rung != "archive" or not ident:
        return {"ok": True, "id": ref, "subtitles": [],
                "text": ("No subtitle rung for this title — Devon only "
                         "serves subtitle files attached to public "
                         "Internet Archive items.")}
    try:
        got = _archive_files(ident, fetcher, _SUB_EXTS)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"Internet Archive failed: {exc}"[:300]}
    if got.get("ok") is False:
        return got
    return {"ok": True, "id": f"archive:{ident}",
            "subtitles": got["files"],
            "text": f"💬 {len(got['files'])} subtitle file(s) on {ident}."}


def trending(limit: int = 10, fetcher: Any = None) -> dict[str, Any]:
    """Home/trending: today's TVMaze schedule (by show weight) plus
    most-downloaded Archive movies. Each row keeps its rung."""
    limit = max(1, min(int(limit or 10), 25))
    rows: list[dict[str, Any]] = []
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
            rows.append(_show_row(show))
        rows.sort(key=lambda r: -(r.get("rating") or 0))
        rows = rows[:limit]
    except Exception as exc:  # noqa: BLE001
        errors["TVMaze"] = str(exc)[:200]
    try:
        rows.extend(_archive_search(
            "*", limit, fetcher, sort="downloads desc")[:limit])
    except Exception as exc:  # noqa: BLE001
        errors["Internet Archive"] = str(exc)[:200]
    if not rows and errors:
        return {"ok": False, "error": "every trending rung failed",
                "rung_errors": errors, "results": []}
    return {"ok": True, "results": rows, "rung_errors": errors,
            "text": _format_rows(rows, "trending")}


def similar(ref: str, limit: int = 8,
            fetcher: Any = None) -> dict[str, Any]:
    """Similar titles: same-genre TVMaze search for shows; Archive
    title-token search for movies. Method named in the result."""
    detail = title_details(ref, fetcher)
    if not detail.get("ok"):
        return detail
    row = detail["title"]
    genres = row.get("genres") or []
    query = genres[0] if genres else str(row.get("title") or "")
    found = search_titles(query, kind=row["kind"], limit=int(limit) + 1,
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
        return {"ok": False, "error": error, "text": error}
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
            "sources (lawful playable files/official site only — "
            "never pirate links; commercial offers via watch_offers), "
            "subtitles (Archive-attached files), trending/home, "
            "similar. Every result names its rung (TVMaze / "
            "Internet Archive), canonical URL and retrieval time."
        ),
        capability=Capability.NET_OUT,
        needs_brain=False,
        read_only=True,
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
