"""Sports organ (Wave-1 sports parity: cricket + football).

``sports`` — live scores, fixtures, results and standings in
plain words ("premier league scores", "ipl live score",
"la liga table", "search team Arsenal").

Provenance and freshness are the contract. Every result names
its rung and when it was retrieved, and every match carries the
rung's own status (scheduled / live with clock / final) plus its
kickoff time — Devon never dresses a stale or scheduled row up
as live, and an empty scoreboard is said plainly ("no matches
on this scoreboard"), never padded. Rungs:

* ESPN's public site JSON (undocumented, keyless — labelled as
  such in every result) for football league scoreboards and
  cricket series scoreboards. Football leagues are named slugs
  (premier-league, la-liga, …); cricket series are the numeric
  ESPN series ids (ipl, bbl, sa20, mlc, cpl). A raw slug/id the
  caller supplies is validated to a single path segment before
  it ever reaches a URL.
* TheSportsDB's free test-key API for team search (fixtures and
  results there are community-maintained and can lag; livescores
  are a paid tier there, so Devon does not claim them from it).

No odds, no betting lines: scores and fixtures only.
"""

from __future__ import annotations

import datetime
import json
import re
import time
import urllib.parse
import urllib.request
from typing import Any

__all__ = ["register", "sports", "sports_query",
           "format_sports_query", "scoreboard", "standings",
           "team_search", "FOOTBALL_LEAGUES", "CRICKET_SERIES",
           "SPORTS_QUERY_ACTIONS"]

_ESPN = "https://site.api.espn.com/apis/site/v2/sports"
_ESPN_V2 = "https://site.api.espn.com/apis/v2/sports"
_SPORTSDB = "https://www.thesportsdb.com/api/v1/json/123"
_UA = "nomorals-devon-sports/1.0"
_TIMEOUT = 15
_SLUG = re.compile(r"^[a-z0-9]+(?:[.-][a-z0-9]+)*$")

#: Plain-word league name -> ESPN soccer slug.
FOOTBALL_LEAGUES = {
    "premier-league": "eng.1",
    "epl": "eng.1",
    "la-liga": "esp.1",
    "serie-a": "ita.1",
    "bundesliga": "ger.1",
    "ligue-1": "fra.1",
    "champions-league": "uefa.champions",
    "ucl": "uefa.champions",
    "europa-league": "uefa.europa",
    "mls": "usa.1",
    "world-cup": "fifa.world",
    "fa-cup": "eng.fa",
    "championship": "eng.2",
    "eredivisie": "ned.1",
    "primeira-liga": "por.1",
    "super-lig": "tur.1",
    "saudi-pro-league": "ksa.1",
    "nigeria-premier": "nga.1",
    "all": "all",
}

#: Plain-word series name -> ESPN cricket series id.
CRICKET_SERIES = {
    "ipl": "8048",
    "bbl": "8044",
    "big-bash": "8044",
    "sa20": "21275",
    "mlc": "21266",
    "cpl": "8623",
}


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "error": message, "error_kind": kind, **extra}


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _prov(source: str, url: str) -> dict[str, str]:
    return {"source": source, "source_url": url,
            "retrieved_at": _now()}


def _fetch_json(url: str, fetcher: Any = None) -> Any:
    if fetcher is not None:
        return fetcher(url)
    request = urllib.request.Request(url, headers={"User-Agent": _UA})
    with urllib.request.urlopen(request, timeout=_TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _resolve(sport: str, league: str) -> tuple[str, str, str] | dict:
    """(espn_path_segment, display_name, expected_slug_or_id)
    or an error dict. The expected identity is verified against
    the payload so a rung drift cannot mislabel the board."""
    league = (league or "").strip().lower().replace("_", "-") \
        .replace(" ", "-")
    if sport == "football":
        if not league:
            league = "premier-league"
        slug = FOOTBALL_LEAGUES.get(league, league)
        if not _SLUG.match(slug):
            return _err("bad_input",
                        f"league must be a known name "
                        f"({', '.join(sorted(FOOTBALL_LEAGUES))}) or "
                        f"a single ESPN slug, got {league!r}")
        return f"soccer/{slug}", league, slug
    if sport == "cricket":
        if not league:
            league = "ipl"
        series = CRICKET_SERIES.get(league, league)
        if not series.isdigit():
            return _err("bad_input",
                        f"cricket league must be a known series "
                        f"({', '.join(sorted(CRICKET_SERIES))}) or a "
                        f"numeric ESPN series id, got {league!r}")
        return f"cricket/{series}", league, series
    return _err("bad_input",
                f"sport must be football or cricket, got {sport!r}")


def _clean(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _competitor_row(competitor: dict[str, Any]) -> dict[str, Any]:
    team = competitor.get("team")
    if not isinstance(team, dict):
        team = {}
    return {
        "name": _clean(team.get("displayName"))
        or _clean(team.get("name")),
        "short": _clean(team.get("shortDisplayName"))
        or _clean(team.get("abbreviation")),
        "home_away": competitor.get("homeAway") or "",
        "score": competitor.get("score"),
        "winner": bool(competitor.get("winner")),
        "linescores": [
            ls.get("displayValue", ls.get("value"))
            for ls in (competitor.get("linescores")
                       if isinstance(competitor.get("linescores"),
                                     list) else [])
            if isinstance(ls, dict)],
    }


def _event_row(event: dict[str, Any]) -> dict[str, Any]:
    competitions = event.get("competitions")
    if not isinstance(competitions, list) or not competitions \
            or not isinstance(competitions[0], dict):
        competitions = [{}]
    competition = competitions[0]
    status = competition.get("status") or event.get("status") or {}
    if not isinstance(status, dict):
        status = {}
    status_type = status.get("type") or {}
    if not isinstance(status_type, dict):
        status_type = {}
    state = str(status_type.get("state") or "")
    raw_competitors = competition.get("competitors")
    competitors = [row for row in (
        _competitor_row(c)
        for c in (raw_competitors
                  if isinstance(raw_competitors, list) else [])
        if isinstance(c, dict)) if row["name"] or row["short"]]
    venue_obj = competition.get("venue")
    venue = _clean(venue_obj.get("fullName")) \
        if isinstance(venue_obj, dict) else ""
    description = str(status_type.get("description") or "")
    halted = any(word in description.lower() for word in
                 ("postponed", "cancelled", "canceled", "suspended",
                  "abandoned", "delayed"))
    return {
        "id": _clean(event.get("id"))
        or (str(event["id"]) if isinstance(event.get("id"),
                                           (int, float)) else ""),
        "name": _clean(event.get("name"))
        or _clean(event.get("shortName")),
        "date": event.get("date"),
        "state": state,  # pre | in | post, as the rung states it
        # state "in" + Postponed/Cancelled is not live.
        "live": state == "in" and not halted,
        "status": status_type.get("description")
        or status_type.get("detail") or "",
        "detail": status_type.get("shortDetail")
        or status_type.get("detail") or "",
        "clock": status.get("displayClock") or "",
        "venue": venue,
        "competitors": competitors,
        "note": competition.get("note") or "",
    }


def scoreboard(sport: str = "football", league: str = "",
               date: str = "", view: str = "scoreboard",
               limit: int = 25,
               fetcher: Any = None) -> dict[str, Any]:
    """League/series scoreboard; view filters by rung state."""
    resolved = _resolve(sport, league)
    if isinstance(resolved, dict):
        return resolved
    segment, display, expected = resolved
    raw_date = (date or "").strip()
    date = raw_date.replace("-", "")
    if raw_date:
        # Strict shape first: strptime leniency would turn
        # 2026-2-3 into dates=202623, a different/no date.
        if not (re.fullmatch(r"\d{8}", raw_date)
                or re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_date)):
            return _err("bad_input",
                        "date must be YYYYMMDD or YYYY-MM-DD, "
                        f"got {raw_date!r}")
        try:
            datetime.datetime.strptime(date, "%Y%m%d")
        except ValueError:
            return _err("bad_input",
                        "date must be a real YYYYMMDD or "
                        f"YYYY-MM-DD date, got {raw_date!r}")
    url = f"{_ESPN}/{segment}/scoreboard"
    if date:
        url += f"?dates={date}"
    try:
        payload = _fetch_json(url, fetcher)
    except Exception as exc:  # noqa: BLE001 - rung failure named
        return _err("rung_failed",
                    f"ESPN scoreboard fetch failed for {display}: "
                    f"{type(exc).__name__}: {exc}"[:300])
    events = payload.get("events") if isinstance(payload, dict) \
        else None
    if not isinstance(events, list):
        return _err("rung_failed",
                    f"ESPN scoreboard for {display} returned no "
                    "events list — shape changed or league unknown")
    leagues = payload.get("leagues") or []
    if expected != "all":
        identity = ""
        if leagues and isinstance(leagues[0], dict):
            identity = str(leagues[0].get("slug")
                           or leagues[0].get("id") or "")
        if identity != expected:
            return _err(
                "rung_failed",
                f"ESPN payload identity mismatch for {display}: "
                f"expected slug/id {expected!r}, payload says "
                f"{identity or 'nothing'!r} — board not "
                "mislabelled")
    # Live proof 2026-12-25: ESPN cricket off-season returns
    # events=[{}] placeholder. An event with no stripped id/name
    # and no competitor with a non-empty name/short is not a
    # match (Striker Breaker 8107910942: empty competitor identity
    # one nesting level down dressed an empty board as a match).
    rows = [row for row in (_event_row(e) for e in events
                            if isinstance(e, dict))
            if row["id"] or row["name"] or row["competitors"]]
    wanted = {"live": "in", "fixtures": "pre",
              "results": "post"}.get(view)
    total = len(rows)
    if wanted:
        rows = [r for r in rows if r["state"] == wanted]
    rows = rows[:limit]
    league_name = ""
    if leagues and isinstance(leagues[0], dict):
        league_name = leagues[0].get("name") or ""
    live = sum(1 for r in rows if r["live"])
    if not rows:
        text = (f"no {view} matches on the {display} scoreboard"
                + (f" for {date}" if date else "")
                + f" ({total} event(s) on the board, none in "
                  f"state {wanted or 'any'})")
    else:
        text = (f"{len(rows)} {display} match(es)"
                + (f", {live} live now" if live else "")
                + " — status/clock as ESPN states them")
    return {"ok": True, "action": view, "sport": sport,
            "league": display, "league_name": league_name,
            "league_slug": expected,
            "date": date or None, "matches": rows,
            "count": len(rows), "board_total": total,
            "live_count": live, "text": text,
            "freshness": ("retrieved just now; match status and "
                          "clock are ESPN's at retrieval time — "
                          "ESPN's public JSON is undocumented and "
                          "can lag or change without notice"),
            **_prov("ESPN public site JSON (undocumented, keyless)",
                    url)}


def _standing_rows(payload: Any) -> list[dict[str, Any]]:
    """Flatten ESPN standings groups into ranked rows."""
    rows: list[dict[str, Any]] = []

    def walk(node: Any, group: str) -> None:
        if not isinstance(node, dict):
            return
        standings = node.get("standings") or {}
        entries = standings.get("entries") or []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            team = entry.get("team") or {}
            stats = {str(s.get("name") or ""): s.get("displayValue",
                                                      s.get("value"))
                     for s in (entry.get("stats") or [])
                     if isinstance(s, dict)}
            rows.append({
                "group": group,
                "team_id": str(team.get("id") or ""),
                "team": team.get("displayName")
                or team.get("name") or "",
                "rank": stats.get("rank"),
                "played": stats.get("gamesPlayed"),
                "won": stats.get("wins"),
                "drawn": stats.get("ties"),
                "lost": stats.get("losses"),
                "points": stats.get("points"),
                "goal_difference": stats.get("pointDifferential"),
            })
        for child in node.get("children") or []:
            walk(child, str(child.get("name") or group)
                 if isinstance(child, dict) else group)

    walk(payload, "")
    # Root + child groups can repeat one team; keep one row,
    # preferring the named (child) group over the root.
    deduped: dict[str, dict[str, Any]] = {}
    for row in rows:
        key = row["team_id"] or row["team"].strip().lower()
        if not key:
            continue
        prior = deduped.get(key)
        if prior is None or (row["group"] and not prior["group"]):
            deduped[key] = row
    return list(deduped.values())


def standings(sport: str = "football", league: str = "",
              limit: int = 30,
              fetcher: Any = None) -> dict[str, Any]:
    resolved = _resolve(sport, league)
    if isinstance(resolved, dict):
        return resolved
    segment, display, expected = resolved
    if sport == "cricket":
        # Cricket standings ride inside the series scoreboard.
        url = f"{_ESPN}/{segment}/scoreboard"
        try:
            payload = _fetch_json(url, fetcher)
        except Exception as exc:  # noqa: BLE001 - rung failure named
            return _err("rung_failed",
                        f"ESPN cricket scoreboard fetch failed: "
                        f"{type(exc).__name__}: {exc}"[:300])
        rows = _standing_rows(payload)[:limit]
        if not rows:
            return {"ok": True, "action": "standings",
                    "sport": sport, "league": display, "table": [],
                    "count": 0,
                    "text": (f"ESPN's {display} scoreboard carries "
                             "no standings table right now — said "
                             "plainly, not guessed"),
                    **_prov("ESPN public site JSON (undocumented, "
                            "keyless)", url)}
        return {"ok": True, "action": "standings", "sport": sport,
                "league": display, "table": rows, "count": len(rows),
                "text": f"{display} standings, {len(rows)} team(s)",
                **_prov("ESPN public site JSON (undocumented, "
                        "keyless)", url)}
    url = f"{_ESPN_V2}/{segment}/standings"
    try:
        payload = _fetch_json(url, fetcher)
    except Exception as exc:  # noqa: BLE001 - rung failure named
        return _err("rung_failed",
                    f"ESPN standings fetch failed for {display}: "
                    f"{type(exc).__name__}: {exc}"[:300])
    slug = str(payload.get("slug") or "") \
        if isinstance(payload, dict) else ""
    if slug and slug != expected:
        return _err("rung_failed",
                    f"ESPN standings identity mismatch for "
                    f"{display}: expected {expected!r}, payload "
                    f"says {slug!r}")
    rows = _standing_rows(payload)[:limit]
    if not rows:
        return _err("rung_failed",
                    f"ESPN standings for {display} returned no "
                    "table entries — shape changed or league unknown")
    return {"ok": True, "action": "standings", "sport": sport,
            "league": display, "table": rows, "count": len(rows),
            "text": f"{display} table, {len(rows)} team(s)",
            "freshness": ("retrieved just now; table is ESPN's at "
                          "retrieval time"),
            **_prov("ESPN public site JSON (undocumented, keyless)",
                    url)}


def team_search(query: str, limit: int = 10,
                fetcher: Any = None) -> dict[str, Any]:
    """Team lookup via TheSportsDB's free test-key API."""
    query = (query or "").strip()
    if not query:
        return _err("bad_input", "query is required for team search")
    url = (f"{_SPORTSDB}/searchteams.php?t="
           f"{urllib.parse.quote(query, safe='')}")
    try:
        payload = _fetch_json(url, fetcher)
    except Exception as exc:  # noqa: BLE001 - rung failure named
        return _err("rung_failed",
                    f"TheSportsDB search failed: "
                    f"{type(exc).__name__}: {exc}"[:300])
    teams = payload.get("teams") if isinstance(payload, dict) \
        else None
    if teams is not None and not isinstance(teams, list):
        return _err("rung_failed",
                    "TheSportsDB teams payload is not a list — "
                    "shape changed, not zero teams")
    if not teams:
        return {"ok": True, "action": "team", "query": query,
                "teams": [], "count": 0,
                "text": f"no team matching {query!r} on TheSportsDB",
                **_prov("TheSportsDB free test-key API", url)}
    rows = [{
        "id": str(t.get("idTeam") or ""),
        "name": t.get("strTeam") or "",
        "sport": t.get("strSport") or "",
        "league": t.get("strLeague") or "",
        "country": t.get("strCountry") or "",
        "stadium": t.get("strStadium") or "",
        "formed": t.get("intFormedYear"),
    } for t in teams if isinstance(t, dict)][:limit]
    return {"ok": True, "action": "team", "query": query,
            "teams": rows, "count": len(rows),
            "text": f"{len(rows)} team(s) matching {query!r}",
            "freshness": ("community-maintained database; identity "
                          "fields are stable, form/fixtures can lag "
                          "— live scores come from the ESPN rung"),
            **_prov("TheSportsDB free test-key API", url)}


def sports(action: str = "scoreboard", sport: str = "football",
           league: str = "", query: str = "", date: str = "",
           limit: int = 25, fetcher: Any = None) -> dict[str, Any]:
    action = (action or "scoreboard").strip().lower()
    sport = (sport or "football").strip().lower()
    if sport in ("soccer",):
        sport = "football"
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        return _err("bad_input",
                    f"limit must be an integer, got {limit!r}")
    limit = max(1, min(limit, 50))
    if action in ("leagues", "series"):
        return {"ok": True, "action": "leagues",
                "football_leagues": sorted(FOOTBALL_LEAGUES),
                "cricket_series": sorted(CRICKET_SERIES),
                "text": ("football: "
                         + ", ".join(sorted(FOOTBALL_LEAGUES))
                         + "; cricket: "
                         + ", ".join(sorted(CRICKET_SERIES))),
                **_prov("Devon sports league registry (ESPN "
                        "slugs/series ids)",
                        "https://site.api.espn.com")}
    if action in ("scoreboard", "live", "fixtures", "results",
                  "scores"):
        view = "scoreboard" if action == "scores" else action
        return scoreboard(sport, league, date, view, limit, fetcher)
    if action in ("standings", "table"):
        return standings(sport, league, limit, fetcher)
    if action in ("team", "search"):
        return team_search(query or league, limit, fetcher)
    return _err("bad_input",
                f"unknown action {action!r}; actions are "
                "scoreboard, live, fixtures, results, standings, "
                "team, leagues")


SPORTS_QUERY_ACTIONS = ("scoreboard", "live", "fixtures", "results",
                        "standings", "team", "leagues", "status",
                        "home")


def _coerce_int(value: Any, name: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be an integer, got {value!r}")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(
            f"{name} must be an integer, got {value!r}") from None


def _page(rows: list, limit: int, offset: int) -> dict[str, Any]:
    return {"count": len(rows[offset:offset + limit]),
            "total": len(rows), "limit": limit, "offset": offset,
            "has_more": offset + limit < len(rows)}


def sports_query(action: str = "scoreboard", *, sport: str = "football",
                 league: str = "", query: str = "", date: str = "",
                 limit: int = 25, offset: int = 0,
                 fetcher: Any = None) -> dict[str, Any]:
    """Query composition over the sports organ (wave 90).

    Same rungs/provenance/freshness as :func:`sports`, plus what a
    phone surface needs: validated paging (``limit``/``offset``
    with ``count``/``total``/``has_more`` — full-board fetch then
    page, so pages never repeat or skip rows), a no-network
    ``status`` naming rungs/actions/leagues, and ``home``: one
    all-football board composed into live-now rows plus fixture/
    result counts, states exactly as ESPN states them. Empty
    boards stay honest ``ok``; bad shapes are ``bad_input``.
    ``fetcher`` injectable: provable on fixtures, no network."""
    act = (action or "scoreboard").strip().lower()
    act = {"scores": "scoreboard", "table": "standings",
           "search": "team", "series": "leagues"}.get(act, act)
    if act not in SPORTS_QUERY_ACTIONS:
        return _err("bad_input",
                    f"unknown action {action!r}; actions are "
                    + ", ".join(SPORTS_QUERY_ACTIONS))
    try:
        limit = _coerce_int(limit, "limit")
        offset = _coerce_int(offset, "offset")
    except ValueError as exc:
        return _err("bad_input", str(exc))
    if limit < 1 or offset < 0:
        return _err("bad_input", "limit >= 1, offset >= 0")
    limit = min(limit, 50)
    if act == "status":
        return {"ok": True, "action": "status",
                "rungs": ["ESPN public site JSON (undocumented, "
                          "keyless) — scoreboards/tables",
                          "TheSportsDB free test-key API — team "
                          "identity"],
                "actions": list(SPORTS_QUERY_ACTIONS),
                "football_leagues": sorted(FOOTBALL_LEAGUES),
                "cricket_series": sorted(CRICKET_SERIES),
                "text": ("⚽ Sports: live/fixtures/results/"
                         "standings/team over ESPN + TheSportsDB. "
                         "Try: 'premier league scores' · 'ipl live "
                         "score' · 'la liga table' · 'search team "
                         "Arsenal'")}
    if act == "home":
        board = scoreboard("football", "all", date, "scoreboard",
                           50, fetcher)
        if not board.get("ok"):
            return board
        rows = board.get("matches") or []
        live = [r for r in rows if r.get("live")]
        counts = {state: sum(1 for r in rows
                              if r.get("state") == state)
                  for state in ("pre", "in", "post")}
        page = _page(live, limit, offset)
        return {"ok": True, "action": "home", "sport": "football",
                "league": "all", "date": board.get("date"),
                "matches": live[offset:offset + limit], **page,
                "board_total": board.get("board_total"),
                "live_count": len(live), "state_counts": counts,
                "text": (f"⚽ {len(live)} live now across all "
                         f"football ({counts['pre']} upcoming, "
                         f"{counts['post']} finished on this board)"
                         if live else
                         "⚽ No football live right now on this "
                         f"board ({counts['pre']} upcoming, "
                         f"{counts['post']} finished) — said "
                         "plainly, not padded"),
                "freshness": board.get("freshness"),
                "source": board.get("source"),
                "source_url": board.get("source_url"),
                "retrieved_at": board.get("retrieved_at")}
    # Full-board fetch (organ cap 50) then page: a smaller fetch
    # would make total/has_more lie and reshuffle later pages.
    out = sports(action=act, sport=sport, league=league,
                 query=query, date=date, limit=50, fetcher=fetcher)
    if not out.get("ok"):
        return out
    out = dict(out)
    out["action"] = act
    for key in ("matches", "table", "teams"):
        rows = out.get(key)
        if isinstance(rows, list):
            page = _page(rows, limit, offset)
            out[key] = rows[offset:offset + limit]
            out.update(page)
            if key == "matches":
                out["live_count"] = sum(
                    1 for r in out[key] if r.get("live"))
            break
    return out


def format_sports_query(report: dict[str, Any]) -> str:
    """Plain-words rendering for every chat surface."""
    if not report.get("ok"):
        return f"⚽ {report.get('error') or 'sports failed'}"
    text = str(report.get("text") or "").strip()
    if not text:
        return "⚽ Nothing came back for that."
    if report.get("has_more"):
        text += "\n…more available — ask with a higher offset/page."
    return text


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "sports",
        description=(
            "Live football + cricket scores, fixtures, results "
            "and standings with honest freshness. Plain words: "
            "'premier league scores', 'ipl live score', 'la liga "
            "table', 'search team Arsenal'. Actions: scoreboard / "
            "live / fixtures / results (sport=football|cricket, "
            "league name like premier-league or ipl, optional "
            "date), standings/table, team search, leagues. Rungs "
            "named in every result: ESPN public JSON (undocumented, "
            "keyless) for scoreboards/tables, TheSportsDB free API "
            "for team identity. Match state/clock are the rung's "
            "own — a scheduled match is never dressed as live, an "
            "empty board is said plainly. Scores only, no odds."
        ),
        capability=Capability.NET_OUT,
        needs_brain=False,
        read_only=True,
        annotations={"idempotent": True},
        parameters={
            "action": "str — scoreboard|live|fixtures|results|"
                      "standings|team|leagues|status|home",
            "sport": "str — football|cricket (default football)",
            "league": "str — premier-league|la-liga|serie-a|"
                      "bundesliga|champions-league|ipl|bbl|sa20|"
                      "cpl|… or a raw ESPN slug/series id",
            "query": "str — team name for team search",
            "date": "str — YYYYMMDD scoreboard date (optional)",
            "limit": "int — max matches/rows (default 25, cap 50)",
            "offset": "int — paging offset (default 0)",
        },
        examples=["premier league scores",
                  "ipl live score",
                  "la liga table",
                  "search team Arsenal"],
    )
    def sports_tool(action: str = "scoreboard",
                    sport: str = "football", league: str = "",
                    query: str = "", date: str = "",
                    limit: int = 25,
                    offset: int = 0) -> dict[str, Any]:
        return sports_query(action=action, sport=sport,
                            league=league, query=query, date=date,
                            limit=limit, offset=offset)
