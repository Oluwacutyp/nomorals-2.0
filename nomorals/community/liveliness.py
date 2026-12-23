"""The liveliness league: groups compete on how alive they are.

Slice 16 — the agreed group-liveliness scope (games/leaderboards,
listening party, welcome quests, events/challenges) was built piece
by piece but never ranked *across* groups: the economy already runs
quarterly seasons with badges (``group_economy``), events already
carry RSVPs (``events``), parties already record attendance
(``parties``), and welcome quests already pay sparks
(``group_growth``) — but no surface ever said which group is the
liveliest this season, or by how much.

This module is only the ranking: it reads those existing stores and
scores each group from the same signals the economy already pays
for, so a point here is always backed by a real act somewhere else.
No new season system (the economy's quarterly ``season_key`` is
the season), no parallel balances, no hard caps — points are
additive and the weights are data (``LEAGUE_POINTS``), overridable
per call.

Scoring (per season, per group):
* 1 pt per message activity the economy recorded
* 5 pts per distinct member active in the season (breadth)
* 40 pts per event held, 10 pts per yes-RSVP who showed up
  (``event_attend`` activities — the same rows the earn table pays,
  so party attendance counts here too, once, not twice)
* 40 pts per party ended in the season
* 20 pts per quest completed (ledger entries whose ref is a QUESTS id)
* 15 pts per member who joined in the season

Standings snapshots persist per season (``liveliness/`` under the
community root) so the board can show movement (▲/▼/–) against the
previous season and ``history`` can name past winners.
"""

from __future__ import annotations

import calendar
import json
import time
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from .group_economy import QUESTS, current_season

_log = get_logger("nomorals.community.liveliness")

#: Points per unit of liveliness. Data, not code paths — callers
#: may pass their own ``weights`` mapping to ``score_group`` /
#: ``standings``; the defaults mirror the earn table where a
#: signal already has a price (event_host 40, event_attend 10).
LEAGUE_POINTS: dict[str, int] = {
    "message": 1,
    "active_member": 5,
    "event_held": 40,
    "event_attend": 10,
    "party_held": 40,
    "quest": 20,
    "join": 15,
}

_DATA_DIR = Path.home() / ".devon" / "community" / "liveliness"


def season_bounds(season: str) -> tuple[float, float]:
    """(start, end) epoch for a ``YYYY-QN`` season key."""
    try:
        year_s, q_s = season.split("-Q")
        year, quarter = int(year_s), int(q_s)
    except (ValueError, AttributeError):
        year, quarter = time.localtime().tm_year, 1
    if not 1 <= quarter <= 4:
        quarter = 1
    start_month = (quarter - 1) * 3 + 1
    start = calendar.timegm((year, start_month, 1, 0, 0, 0))
    end_month = start_month + 3
    end_year = year + (1 if end_month > 12 else 0)
    end_month = end_month - 12 if end_month > 12 else end_month
    end = calendar.timegm((end_year, end_month, 1, 0, 0, 0))
    return float(start), float(end)


def _in_season(ts: float, start: float, end: float) -> bool:
    return start <= float(ts or 0.0) < end


def score_group(*, group_id: str, activities: list[dict[str, Any]],
                ledger: list[Any], events: list[Any],
                parties: list[Any], joins: list[float],
                season: str, now: float | None = None,
                weights: dict[str, int] | None = None,
                ) -> dict[str, Any]:
    """Score one group for one season from already-recorded rows.

    ``activities`` are economy activity rows (``member``/``kind``/
    ``ts``); ``ledger`` are ledger entries (``.ts``/``.ref``/
    ``.amount``/``.season``); ``events`` are CommunityEvents;
    ``parties`` are Party rows; ``joins`` are member join
    timestamps. Only rows inside the season count; nothing here
    writes anything.
    """
    w = dict(LEAGUE_POINTS)
    if weights:
        w.update({k: int(v) for k, v in weights.items()})
    start, end = season_bounds(season)
    now = now if now is not None else time.time()
    season_acts = [a for a in activities
                   if _in_season(float(a.get("ts") or 0.0), start, end)]
    messages = sum(1 for a in season_acts
                   if str(a.get("kind") or "") == "message")
    attends = sum(1 for a in season_acts
                  if str(a.get("kind") or "") == "event_attend")
    active = {str(a.get("member") or "") for a in season_acts
              if str(a.get("member") or "")}
    quests = 0
    for entry in ledger:
        ref = str(getattr(entry, "ref", "") or "")
        amount = float(getattr(entry, "amount", 0) or 0)
        entry_season = str(getattr(entry, "season", "") or "")
        entry_ts = float(getattr(entry, "ts", 0) or 0)
        in_season = (entry_season == season) if entry_season \
            else _in_season(entry_ts, start, end)
        if ref in QUESTS and amount > 0 and in_season:
            quests += 1
    held = sum(1 for e in events
               if _in_season(float(getattr(e, "starts_at", 0) or 0),
                             start, end)
               and float(getattr(e, "starts_at", 0) or 0) <= now)
    party_held = 0
    for p in parties:
        ended = float(getattr(p, "ended_at", 0) or 0)
        started = float(getattr(p, "started_at", 0) or 0)
        when = ended or started
        if str(getattr(p, "state", "") or "") == "ended" \
                and _in_season(when, start, end):
            party_held += 1
    new_joins = sum(1 for ts in joins if _in_season(ts, start, end))
    breakdown = {
        "messages": messages,
        "active_members": len(active),
        "events_held": held,
        "event_attends": attends,
        "parties_held": party_held,
        "quests": quests,
        "joins": new_joins,
    }
    total = (messages * w["message"]
             + len(active) * w["active_member"]
             + held * w["event_held"]
             + attends * w["event_attend"]
             + party_held * w["party_held"]
             + quests * w["quest"]
             + new_joins * w["join"])
    return {"group_id": str(group_id), "season": season,
            "points": total, "breakdown": breakdown}


def _community_root(context: Any) -> Path | None:
    settings = getattr(context, "settings", None)
    root = getattr(settings, "community_dir", None)
    return Path(root) if root else None


def _store_roots(context: Any) -> dict[str, Path | None]:
    """Where each store lives for this deployment.

    Mirrors what the stores themselves do: ``community_dir`` when
    the settings carry one, else each module's own default — except
    the economy, which (like ``parties._economy_root``) falls back
    to the GroupSurface's ``<workspace>/data/social/group_economy``.
    """
    root = _community_root(context)
    if root is not None:
        return {"economy": root / "group_economy",
                "events": root / "events",
                "parties": root / "parties",
                "groups": root / "themed_groups",
                "league": root / "liveliness"}
    workspace = None
    settings = getattr(context, "settings", None)
    if settings is not None:
        workspace = getattr(settings, "workspace_dir", None)
    economy = None
    if workspace:
        economy = Path(workspace) / "data" / "social" / "group_economy"
    return {"economy": economy, "events": None, "parties": None,
            "groups": None, "league": None}


class LivelinessLeague:
    """Cross-group seasonal standings over the existing stores."""

    def __init__(self, context: Any = None,
                 data_dir: Path | str | None = None) -> None:
        self.context = context
        roots = _store_roots(context)
        if data_dir is not None:
            base = Path(data_dir)
            roots = {"economy": base / "group_economy",
                     "events": base / "events",
                     "parties": base / "parties",
                     "groups": base / "themed_groups",
                     "league": base / "liveliness"}
        self._roots = roots

    # ── collection ────────────────────────────────────────────────
    def _economy(self) -> Any:
        from .group_economy import GroupEconomy

        root = self._roots["economy"]
        return GroupEconomy(data_dir=root) if root else GroupEconomy()

    def _events(self) -> Any:
        from .events import EventStore

        root = self._roots["events"]
        return EventStore(data_dir=root) if root else EventStore()

    def _parties(self) -> Any:
        from .parties import PartyStore

        root = self._roots["parties"]
        return PartyStore(data_dir=root) if root else PartyStore()

    def _groups(self) -> Any:
        from .groups import GroupStore

        root = self._roots["groups"]
        return GroupStore(data_dir=root) if root else GroupStore()

    def group_ids(self) -> list[str]:
        """Every group any store knows — themed groups plus any
        group with economy, event or party rows."""
        ids: set[str] = set()
        try:
            for g in self._groups().list_groups():
                ids.add(str(g.id))
        except Exception as exc:  # noqa: BLE001 - one store's failure never hides the rest
            _log.warning("league group list failed: %s", exc)
        economy = self._economy()
        try:
            data_dir = economy.data_dir
            if data_dir.exists():
                for child in data_dir.iterdir():
                    if child.is_dir():
                        ids.add(child.name)
        except Exception as exc:  # noqa: BLE001 - same: partial board beats no board
            _log.warning("league economy scan failed: %s", exc)
        try:
            for e in self._events().list_events(upcoming_only=False):
                ids.add(str(e.group_id))
        except Exception as exc:  # noqa: BLE001
            _log.warning("league event scan failed: %s", exc)
        return sorted(i for i in ids if i)

    def group_name(self, group_id: str) -> str:
        try:
            g = self._groups().get(group_id)
        except Exception:  # noqa: BLE001 - a name is a nicety, never a blocker
            g = None
        return str(getattr(g, "name", "") or "") or str(group_id)

    def collect(self, group_id: str, season: str, *,
                now: float | None = None,
                weights: dict[str, int] | None = None) -> dict[str, Any]:
        """Score one group: gather its rows, then score them."""
        economy = self._economy()
        try:
            activities = economy.activities(group_id)
        except Exception as exc:  # noqa: BLE001 - a group whose ledger won't read scores 0 with the reason on the row
            _log.warning("league activities failed for %s: %s",
                         group_id, exc)
            return {"group_id": str(group_id), "season": season,
                    "points": 0, "breakdown": {},
                    "error": f"economy unreadable: {exc}"}
        try:
            ledger = economy.ledger_entries(group_id)
        except Exception as exc:  # noqa: BLE001
            _log.warning("league ledger failed for %s: %s", group_id, exc)
            ledger = []
        try:
            events = self._events().list_events(
                group_id, upcoming_only=False)
        except Exception as exc:  # noqa: BLE001
            _log.warning("league events failed for %s: %s", group_id, exc)
            events = []
        try:
            parties = self._parties().load(group_id)
        except Exception as exc:  # noqa: BLE001
            _log.warning("league parties failed for %s: %s", group_id, exc)
            parties = []
        joins: list[float] = []
        try:
            g = self._groups().get(group_id)
            if g is not None:
                joins = [float(ts) for ts in
                         (getattr(g, "joined_at", None) or {}).values()]
        except Exception as exc:  # noqa: BLE001
            _log.warning("league joins failed for %s: %s", group_id, exc)
        return score_group(group_id=group_id, activities=activities,
                           ledger=ledger, events=events,
                           parties=parties, joins=joins,
                           season=season, now=now, weights=weights)

    # ── standings ─────────────────────────────────────────────────
    def _snapshot_path(self, season: str) -> Path:
        root = self._roots["league"]
        base = Path(root) if root else _DATA_DIR
        safe = "".join(c if c.isalnum() or c in ("-", "_") else "_"
                       for c in str(season))
        return base / f"standings-{safe}.json"

    def save_standings(self, season: str,
                       rows: list[dict[str, Any]]) -> None:
        path = self._snapshot_path(season)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(
                {"season": season, "rows": rows},
                ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(path)
        except OSError as exc:
            _log.warning("league snapshot save failed: %s", exc)

    def load_standings(self, season: str) -> list[dict[str, Any]]:
        try:
            raw = json.loads(
                self._snapshot_path(season).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(raw, dict):
            return []
        rows = raw.get("rows") or []
        return [dict(r) for r in rows if isinstance(r, dict)]

    def previous_season(self, season: str) -> str:
        try:
            year_s, q_s = season.split("-Q")
            year, quarter = int(year_s), int(q_s)
        except (ValueError, AttributeError):
            return ""
        if quarter > 1:
            return f"{year}-Q{quarter - 1}"
        return f"{year - 1}-Q4"

    def standings(self, season: str, *, now: float | None = None,
                  weights: dict[str, int] | None = None,
                  save: bool = True,
                  pipeline: Any = None) -> list[dict[str, Any]]:
        """Ranked rows for one season, with movement vs the
        previous season's snapshot (▲/▼/–/new).

        Groups are scored in PARALLEL on the department lanes
        (per-group FIFO): collect() is per-group file reads, so
        a hundred groups no longer queue behind each other's
        ledgers.  Ranking/movement stay deterministic."""
        import time as _time

        started = _time.perf_counter()
        from .department import map_parallel, record_community_outcome

        gids = self.group_ids()
        rows = map_parallel(
            gids,
            lambda gid: self.collect(gid, season, now=now,
                                     weights=weights),
            keys=[f"group:{g}" for g in gids],
            background=True, pipeline=pipeline)
        if gids:
            errors = sum(1 for r in rows if r.get("error"))
            record_community_outcome(
                "liveliness_standings", errors == 0,
                detail=f"groups={len(gids)} errors={errors}",
                status=None if errors == 0 else "errored",
                latency_ms=(_time.perf_counter() - started) * 1000)
        rows.sort(key=lambda r: (-int(r.get("points") or 0),
                                 str(r.get("group_id") or "")))
        prev = {str(r.get("group_id") or ""): i
                for i, r in enumerate(self.load_standings(
                    self.previous_season(season)))}
        for rank, row in enumerate(rows, start=1):
            row["rank"] = rank
            row["name"] = self.group_name(str(row["group_id"]))
            old = prev.get(str(row["group_id"]))
            if old is None:
                row["movement"] = "new"
            elif old + 1 == rank:
                row["movement"] = "–"
            elif old + 1 > rank:
                row["movement"] = f"▲{old + 1 - rank}"
            else:
                row["movement"] = f"▼{rank - (old + 1)}"
        if save:
            self.save_standings(season, rows)
        return rows

    def history(self) -> list[dict[str, Any]]:
        """Past seasons' winners, newest first, from snapshots."""
        root = self._roots["league"]
        base = Path(root) if root else _DATA_DIR
        out: list[dict[str, Any]] = []
        try:
            files = sorted(base.glob("standings-*.json"))
        except OSError:
            return []
        for path in files:
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            rows = raw.get("rows") or [] if isinstance(raw, dict) else []
            if not rows or not isinstance(rows[0], dict):
                continue
            top = rows[0]
            out.append({"season": str(raw.get("season") or ""),
                        "winner": str(top.get("name")
                                      or top.get("group_id") or ""),
                        "points": int(top.get("points") or 0)})
        out.sort(key=lambda r: r["season"], reverse=True)
        return out


def render_standings(rows: list[dict[str, Any]], season: str) -> str:
    """The board as chat text — ranks, points, and what earned them."""
    if not rows:
        return (f"🏆 Liveliness league — {season}\n\n"
                "No groups on the board yet. Groups earn points "
                "from real life: messages, new members, events and "
                "parties held, quests finished.")
    move_mark = {"new": "✨", "–": "–"}
    lines = [f"🏆 Liveliness league — {season}",
             "Points from messages, joins, events, parties, quests.",
             ""]
    for row in rows:
        move = str(row.get("movement") or "–")
        mark = move_mark.get(move, move)
        b = row.get("breakdown") or {}
        detail = (f"{b.get('messages', 0)} msgs · "
                  f"{b.get('active_members', 0)} active · "
                  f"{b.get('events_held', 0)} events · "
                  f"{b.get('parties_held', 0)} parties · "
                  f"{b.get('quests', 0)} quests · "
                  f"{b.get('joins', 0)} joins")
        name = str(row.get("name") or row.get("group_id") or "?")
        err = str(row.get("error") or "")
        lines.append(f"{row.get('rank', '?')}. {mark} **{name}** — "
                     f"{row.get('points', 0)} pts")
        lines.append(f"   {detail}" + (f"  ⚠️ {err}" if err else ""))
    return "\n".join(lines)


def control(tail: str, context=None, chat=None,
            sender: str = "", sender_id: str = "") -> str:
    """``/cgroup league …`` — the board. Never raises."""
    try:
        return _control(tail, context, chat, sender, sender_id)
    except Exception as exc:  # noqa: BLE001 — chat must never blow up
        _log.warning("league control failed: %s", exc)
        return "The league board hit a snag — try again."


def _control(tail: str, context, chat, sender: str, sender_id: str) -> str:
    rest = (tail or "").strip()
    if rest.lower().startswith("league"):
        rest = rest[6:].strip()
    parts = rest.split()
    league = LivelinessLeague(context)
    if parts and parts[0].lower() == "history":
        rows = league.history()
        if not rows:
            return ("🏆 Liveliness league — no past seasons yet. "
                    "This season's board: /cgroup league")
        lines = ["🏆 Liveliness league — past champions:"]
        for row in rows:
            lines.append(f"• {row['season']}: **{row['winner']}** "
                         f"({row['points']} pts)")
        return "\n".join(lines)
    season = ""
    if parts:
        season = parts[0].strip()
        if (len(season) != 7 or not season[:4].isdigit()
                or season[4:6] != "-Q" or season[6] not in "1234"):
            return ("Usage: /cgroup league [YYYY-QN] · "
                    "/cgroup league history")
    season = season or current_season()
    rows = league.standings(season)
    return render_standings(rows, season)
