"""Group tournaments + seasons + async multiplayer + group trivia.

* **Seasons** — quarterly seasons (Q1–Q4 by calendar quarter) with a
  persistent leaderboard. Points accumulate per game result; the
  leaderboard sums across games and breaks ties by wins, then name.
  Prizes come from the economy through an *injected* ledger callable —
  this module never touches a wallet itself, so a season can pay coins,
  gems, roles, or nothing, depending on what the caller wires in.
* **Async multiplayer** — games that run over days inside a group, not
  minutes: murder mystery, scavenger hunt, and election. Each is an
  explicit state machine (phases, legal actions, deadlines); illegal
  actions return ``(False, reason)`` instead of corrupting state.
  State persists to JSON per group under the community home
  (``$NM_HOME/community/seasons`` / ``async_games``; slice 57 — the
  old ``~/.devon/community/`` location is read-only legacy).
* **Trivia from the group's own material** — questions are built from
  *injected* group messages (``guess who said this`` / wisdom / book),
  never from owner data. Deterministic given ``(messages, seed)``.

Production wiring (AA-16): the engine folds every finished group
game's results into the group's season board
(:func:`record_season_results`, persisted by :class:`SeasonStore`),
a durable hourly scheduler job (:func:`ensure_season_tick_job` →
``__season_tick__`` tool → :func:`run_season_tick_once`) rolls each
group into the current quarter and pays closed seasons' prizes
through the group economy — the one purse — and ``/game season``
renders the live board. Before this wiring the season system had
no production caller at all: no game ever scored, no season ever
closed, no prize ever moved.

Only stdlib + ``nomorals.core``. No owner-data imports.
"""

from __future__ import annotations

import calendar
import hashlib
import json
import random
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..core.ids import new_short_id
from ..core.limits import cap_value, register_cap
from ..core.logging_setup import get_logger
from ..scheduler.ensure import ensure_job
from .store_home import (
    _under_pytest as _store_under_pytest,
)
from .store_home import (
    env_override as _env_override,
)
from .store_home import (
    resolve_store_dir as _resolve_store_dir,
)

_log = get_logger(__name__)

__all__ = [
    "Season", "SeasonLeaderboard", "SeasonPrize", "quarter_of",
    "season_id_for", "AsyncGameStore", "MurderMysteryGame",
    "ScavengerHuntGame", "ElectionGame", "TriviaQuestion",
    "build_trivia", "ASYNC_GAMES",
    "SeasonStore", "seasons_root", "record_season_results",
    "current_season", "current_all_time", "run_season_tick_once",
    "ensure_season_tick_job",
    "SEASON_JOB", "SEASON_SPEC", "SEASON_TOOL",
    # async-game command wiring (group games): rehydration + settle
    "async_store", "active_async_game", "rehydrate_async_game",
    "save_async_game", "async_settle_results",
    "ASYNC_WIN_POINTS", "ELECTION_WIN_POINTS", "ASYNC_TERMINAL",
]

ASYNC_GAMES = ("murder_mystery", "scavenger_hunt", "election")


# ───────────────────────── seasons ──────────────────────────────────────────

def quarter_of(ts: float | None = None) -> tuple[int, int]:
    """(year, quarter) for a unix timestamp (UTC)."""
    dt = datetime.fromtimestamp(ts if ts is not None else time.time(),
                                tz=UTC)
    return dt.year, (dt.month - 1) // 3 + 1


def season_id_for(ts: float | None = None) -> str:
    year, quarter = quarter_of(ts)
    return f"{year}-Q{quarter}"


@dataclass
class Season:
    """One quarterly season for one group."""

    id: str                       # e.g. "2026-Q4"
    group_id: str
    name: str = ""
    starts_at: float = 0.0
    ends_at: float = 0.0
    status: str = "active"        # active | closed

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SeasonLeaderboard:
    """Season points. ``add_result`` is the only mutator; ``standings``
    is the single source of truth for ranking."""

    season_id: str
    group_id: str
    points: dict[str, int] = field(default_factory=dict)
    wins: dict[str, int] = field(default_factory=dict)
    games: dict[str, int] = field(default_factory=dict)
    history: list[dict[str, Any]] = field(default_factory=list)

    def add_result(self, player: str, points: int, *, game: str = "",
                   won: bool = False) -> None:
        self.points[player] = self.points.get(player, 0) + int(points)
        self.games[player] = self.games.get(player, 0) + 1
        if won:
            self.wins[player] = self.wins.get(player, 0) + 1
        self.history.append({"player": player, "points": int(points),
                             "game": game, "won": won, "at": time.time()})

    def total_points(self) -> int:
        return sum(self.points.values())

    def standings(self) -> list[dict[str, Any]]:
        """Ranked: points desc, wins desc, name asc (fully deterministic)."""
        rows = [{"player": p, "points": pts, "wins": self.wins.get(p, 0),
                 "games": self.games.get(p, 0)}
                for p, pts in self.points.items()]
        rows.sort(key=lambda r: (-r["points"], -r["wins"], r["player"]))
        for i, row in enumerate(rows, 1):
            row["rank"] = i
        return rows

    def render(self) -> str:
        lines = [f"🏆 season {self.season_id} leaderboard "
                 f"({self.total_points()} pts total)"]
        rows = self.standings()
        if not rows:
            return lines[0] + "\n  (no results yet)"
        from ..social.chat.output_style import render_table
        lines.append(render_table(
            ["#", "Player", "Pts", "W", "G"],
            [[str(r['rank']), r['player'], str(r['points']),
              str(r['wins']), str(r['games'])] for r in rows],
            aligns=["right", "left", "right", "right", "right"]))
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> SeasonLeaderboard:
        return cls(season_id=str(d["season_id"]), group_id=str(d["group_id"]),
                   points={str(k): int(v) for k, v in d.get("points", {}).items()},
                   wins={str(k): int(v) for k, v in d.get("wins", {}).items()},
                   games={str(k): int(v) for k, v in d.get("games", {}).items()},
                   history=list(d.get("history", [])))


@dataclass
class SeasonPrize:
    """Prize table + payout through an injected ledger.

    ``prize_table`` maps rank → amount. ``ledger`` is a callable
    ``(player, amount, reason) -> bool`` supplied by the caller (e.g. a
    wrapper around the game economy). No ledger → dry run that reports
    what *would* be paid, paying nothing.
    """

    season_id: str
    prize_table: dict[int, int] = field(default_factory=lambda: {1: 500, 2: 250, 3: 100})

    def distribute(self, board: SeasonLeaderboard,
                   ledger: Callable[[str, int, str], bool] | None = None) -> list[dict[str, Any]]:
        payouts: list[dict[str, Any]] = []
        for row in board.standings():
            amount = self.prize_table.get(row["rank"], 0)
            if amount <= 0:
                continue
            paid = False
            if ledger is not None:
                try:
                    paid = bool(ledger(row["player"], amount,
                                       f"season {self.season_id} rank {row['rank']}"))
                except Exception as exc:  # noqa: BLE001 — ledger is caller code
                    _log.warning("season prize ledger failed: %s", exc)
            payouts.append({"player": row["player"], "rank": row["rank"],
                            "amount": amount, "paid": paid,
                            "dry_run": ledger is None})
        return payouts


# ─────────────────── production wiring (AA-16) ─────────────────────────────
# The classes above are the organ; everything below is its production
# life: persistence, the engine's result feed, the quarterly rollover
# + prize tick, and the durable scheduler job.

#: Durable season job: name, tool payload, cadence. Hourly is plenty
#: for a quarterly boundary — the tick is a cheap directory scan, and
#: the rollover also happens lazily on the next recorded result or
#: board read, so a boundary is never missed by more than the tick.
SEASON_JOB = "season tick"
SEASON_TOOL = "__season_tick__"
SEASON_SPEC = "every 1h"


def _seasons_default_root() -> Path:
    """Where seasons live: ``$NM_SEASONS_DIR``, else a per-process
    temp dir under pytest, else ``$NM_HOME/community/seasons`` in
    production — see ``nomorals/games/store_home.py``. The store is
    the community dir's ``seasons`` folder, so the production home
    keeps the community shape (slice 57); the old
    ``~/.devon/community/seasons`` default is read-only legacy."""
    return _resolve_store_dir("NM_SEASONS_DIR", "seasons",
                              family="community")


def _legacy_seasons_root() -> Path:
    """The pre-slice-57 location under ``~/.devon/community``.
    Read-only legacy — loads still read it, nothing is ever
    written there."""
    return Path.home() / ".devon" / "community" / "seasons"


def _legacy_seasons_enabled() -> bool:
    """Whether the legacy location may be consulted at all.

    Under pytest the real home is off-limits: test runs must never
    read, migrate, or delete the user's real season data. Tests use
    the same group ids as real data (``telegram:g1`` …), so a bare
    load + save through an explicit temp root would otherwise
    migrate a real file into a temp dir that tearDown deletes —
    which is exactly what the first combined run after this move
    did to ``~/.devon/community/seasons`` (see
    git history). Only an explicitly patched legacy
    root (the migration tests) is consulted under pytest; in
    production the real legacy is always consulted."""
    if not _store_under_pytest():
        return True
    return _legacy_seasons_root() != (
        Path.home() / ".devon" / "community" / "seasons")


def seasons_root(context: Any = None) -> Path:
    """The season store root: ``$NM_SEASONS_DIR`` first, then the
    community dir's ``seasons`` folder when the runtime context
    carries one (the same resolution the community orchestration
    uses — a real production mechanism, unchanged), else the
    default community root. The directory is created."""
    override = _env_override("NM_SEASONS_DIR")
    if override is not None:
        override.mkdir(parents=True, exist_ok=True)
        return override
    settings = getattr(context, "settings", None)
    root = getattr(settings, "community_dir", None)
    if root:
        p = Path(root) / "seasons"
        p.mkdir(parents=True, exist_ok=True)
        return p
    return _seasons_default_root()


def _quarter_bounds(ts: float) -> tuple[float, float]:
    """(starts_at, ends_at) unix bounds of the quarter holding ``ts``
    (UTC, computed with calendar arithmetic — no tz objects)."""
    tm = time.gmtime(ts)
    start_month = 3 * ((tm.tm_mon - 1) // 3) + 1  # 1, 4, 7, 10
    start = calendar.timegm((tm.tm_year, start_month, 1, 0, 0, 0, 0, 0, 0))
    if start_month == 10:
        end = calendar.timegm((tm.tm_year + 1, 1, 1, 0, 0, 0, 0, 0, 0))
    else:
        end = calendar.timegm(
            (tm.tm_year, start_month + 3, 1, 0, 0, 0, 0, 0, 0))
    return float(start), float(end)


class SeasonStore:
    """JSON persistence for group seasons, one file per group.

    The file holds the active ``season`` + ``board``, a
    display-name → member-id map (prize payouts credit through it —
    member ids are routing data and never reach member-facing text),
    and the ``archive`` of closed seasons with their payout records
    (``payouts`` is None until the tick has attempted them;
    ``settled`` flips only when every prize actually landed).
    """

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root is not None else _seasons_default_root()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, group_id: str) -> Path:
        safe = group_id.replace("/", "_").replace("\\", "_").strip() or "group"
        return self.root / f"{safe}.json"

    def _legacy_path(self, group_id: str) -> Path:
        safe = group_id.replace("/", "_").replace("\\", "_").strip() or "group"
        return _legacy_seasons_root() / f"{safe}.json"

    def load(self, group_id: str) -> dict[str, Any]:
        """Load a group's seasons: the live store first, the legacy
        ``~/.devon`` location second (slice 57 — a corrupt live
        file still wins over legacy, as before; the legacy location
        is never consulted under pytest unless a test patched it
        — see :func:`_legacy_seasons_enabled`)."""
        path = self._path(group_id)
        if not path.exists() and _legacy_seasons_enabled():
            legacy = self._legacy_path(group_id)
            if legacy.exists():
                path = legacy
        if not path.exists():
            return {"group_id": group_id, "season": None, "board": None,
                    "members": {}, "archive": []}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {"group_id": group_id, "season": None, "board": None,
                    "members": {}, "archive": []}
        data.setdefault("group_id", group_id)
        data.setdefault("season", None)
        data.setdefault("board", None)
        data.setdefault("members", {})
        data.setdefault("archive", [])
        return data

    def save(self, group_id: str, data: dict[str, Any]) -> None:
        path = self._path(group_id)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        tmp.replace(path)
        # First save of a legacy group migrates it: the live file
        # now holds the data, the legacy file goes away. Only when
        # the legacy location is enabled (never the real home
        # under pytest — see _legacy_seasons_enabled).
        if _legacy_seasons_enabled():
            legacy = self._legacy_path(group_id)
            if legacy != path:
                legacy.unlink(missing_ok=True)

    def group_ids(self) -> list[str]:
        """Groups with a season file, by the id stored inside each
        file (the filename is only a sanitized routing key). Live
        first, legacy second — a group that exists in both is
        listed once, live wins. The legacy location is listed only
        when enabled (never the real home under pytest)."""
        out: list[str] = []
        bases = [self.root]
        if _legacy_seasons_enabled():
            bases.append(_legacy_seasons_root())
        for base in bases:
            for path in sorted(base.glob("*.json")):
                try:
                    gid = json.loads(path.read_text(encoding="utf-8")).get("group_id")
                except (json.JSONDecodeError, OSError):
                    continue
                if gid and str(gid) not in out:
                    out.append(str(gid))
        return out


def _rollover(data: dict[str, Any], group_id: str, now: float) -> bool:
    """Close a stale active season into the archive and open the
    current quarter's. A stale season with points is archived for
    prize payout; an empty one simply lapses. Returns True when a
    season with results was closed."""
    cur_id = season_id_for(now)
    season = data.get("season")
    if season and season.get("id") == cur_id \
            and season.get("status") == "active":
        return False
    closed = False
    if season:
        board = data.get("board") or {}
        if board.get("points"):
            archived = dict(season)
            archived["status"] = "closed"
            data.setdefault("archive", []).append({
                "season": archived, "board": board,
                "members": dict(data.get("members") or {}),
                "payouts": None, "settled": False})
            closed = True
    starts, ends = _quarter_bounds(now)
    data["season"] = Season(id=cur_id, group_id=group_id,
                            name=f"Season {cur_id}", starts_at=starts,
                            ends_at=ends, status="active").to_dict()
    data["board"] = SeasonLeaderboard(
        season_id=cur_id, group_id=group_id).to_dict()
    data["members"] = {}
    return closed


def record_season_results(group_id: str, game: str,
                          results: list[tuple[str, str, int, bool]], *,
                          context: Any = None, root: Path | str | None = None,
                          now: float | None = None) -> dict[str, Any]:
    """Fold one finished group game's results into the season board.

    ``results`` are ``(player_name, member_id, points, won)`` tuples —
    the engine's settle produces them per human at the table. Points
    only: no money moves here. Prizes are the tick's job, paid
    through the group economy when the season closes.

    Every result also folds into the group's **all-time** board (same
    shape, ``season_id="all-time"``), so a group always has a
    standing table that survives the quarterly rollover — the
    per-group leaderboard ``/game leaderboard`` renders in groups.
    """
    now = now if now is not None else time.time()
    store = SeasonStore(root if root is not None else seasons_root(context))
    data = store.load(group_id)
    _rollover(data, group_id, now)
    board = SeasonLeaderboard.from_dict(data["board"])
    all_time = SeasonLeaderboard.from_dict(
        data.get("all_time") or {"season_id": "all-time",
                                 "group_id": group_id})
    members = dict(data.get("members") or {})
    recorded = 0
    for name, member_id, points, won in results:
        if not name:
            continue
        board.add_result(str(name), int(points), game=game, won=bool(won))
        all_time.add_result(str(name), int(points), game=game,
                            won=bool(won))
        if member_id and str(name) not in members:
            members[str(name)] = str(member_id)
        recorded += 1
    data["board"] = board.to_dict()
    data["all_time"] = all_time.to_dict()
    data["members"] = members
    store.save(group_id, data)
    return {"season": board.season_id, "recorded": recorded,
            "players": len(board.standings())}


def current_season(group_id: str, *, context: Any = None,
                   root: Path | str | None = None,
                   now: float | None = None) -> tuple[dict[str, Any], SeasonLeaderboard]:
    """The group's (season, board) for the current quarter — the
    store rolls over first, so a surface never renders a stale
    season as the live one."""
    now = now if now is not None else time.time()
    store = SeasonStore(root if root is not None else seasons_root(context))
    data = store.load(group_id)
    before = (data.get("season") or {}).get("id")
    _rollover(data, group_id, now)
    if (data.get("season") or {}).get("id") != before:
        store.save(group_id, data)
    return data["season"], SeasonLeaderboard.from_dict(data["board"])


def current_all_time(group_id: str, *, context: Any = None,
                     root: Path | str | None = None) -> SeasonLeaderboard:
    """The group's all-time board — every finished group game ever
    folded in, across quarters. This is the per-group leaderboard:
    unlike the engine's global ``Leaderboard`` over the player
    ledger (which carries no room attribution and cannot be scoped
    honestly), the season store records results per group, so the
    all-time board is group-scoped by construction."""
    store = SeasonStore(root if root is not None else seasons_root(context))
    data = store.load(group_id)
    board = data.get("all_time")
    if not board:
        return SeasonLeaderboard(season_id="all-time", group_id=group_id)
    return SeasonLeaderboard.from_dict(board)


def _prize_economy(context: Any = None) -> Any:
    """The group economy at the surface's root (workspace
    ``data/social/group_economy`` — the root GroupSurface uses), or
    the economy's own default root when no workspace is known."""
    from ..community.group_economy import GroupEconomy

    settings = getattr(context, "settings", None)
    ws = getattr(settings, "workspace_dir", None)
    if ws:
        return GroupEconomy(Path(ws) / "data" / "social" / "group_economy")
    return GroupEconomy()


def _ledger_for(econ: Any, group_id: str, members: dict[str, str],
                ) -> Callable[[str, int, str], bool]:
    """A SeasonPrize ledger over the group economy — the one purse.

    A season prize is a competition *payout*, not an earn, so it
    settles the way the token-economy facade (AA-21) settles its
    non-earn movements: appended straight to the group's ledger as
    kind ``prize``. Routing it through ``award()`` would make the
    top prizes unpayable forever — award()'s daily earn cap (200)
    sits below the rank-1 prize (500), and a blocked earn never
    lands no matter how often it is retried. The winner is verified
    on first credit, exactly as ``GroupSurface.game_award`` verifies
    a member before crediting game winnings."""

    def ledger(player: str, amount: int, reason: str) -> bool:
        member = members.get(player)
        if not member or int(amount) <= 0:
            return False
        try:
            if not econ.is_verified(group_id, member):
                econ.verify_member(group_id, member)
            econ._append(group_id, econ._new_entry(
                group_id, member, "prize", int(amount), reason,
                ref="season-prize"))
            return True
        except Exception as exc:  # noqa: BLE001 — one prize never kills the tick
            _log.warning("season prize payout failed for %s in %s: %s",
                         player, group_id, exc)
            return False

    return ledger


def run_season_tick_once(context: Any = None, *,
                         root: Path | str | None = None,
                         ledger_for: Callable[[str, dict[str, str]],
                                                Callable[[str, int, str], bool]] | None = None,
                         now: float | None = None) -> dict[str, Any]:
    """One production season tick: roll every known group into the
    current quarter, then pay every closed season's outstanding
    prizes through the group economy.

    Returns a summary for the scheduler journal — the tick posts
    nothing anywhere (a routine job with nothing to report stays
    silent). ``ledger_for`` is injectable for tests; production
    builds the group-economy ledger per closed season.
    """
    now = now if now is not None else time.time()
    store = SeasonStore(root if root is not None else seasons_root(context))
    summary: dict[str, Any] = {"ok": True, "groups": 0, "closed": [],
                               "paid": [], "unpaid": []}
    econ: Any = None
    for group_id in store.group_ids():
        data = store.load(group_id)
        if _rollover(data, group_id, now):
            closed_id = data["archive"][-1]["season"]["id"]
            summary["closed"].append(
                {"group": group_id, "season": closed_id})
            # the game season rolled over: close the sparks season
            # too. close_season was dead code before this — called
            # only by tests — so balances never reset and season
            # badges never minted. It is idempotent (badge dedupe +
            # zero-balance no-ops), so a retried tick is safe.
            try:
                if econ is None:
                    econ = _prize_economy(context)
                closed = econ.close_season(group_id, closed_id, now=now)
                summary.setdefault("season_closes", []).append(
                    {"group": group_id, "season": closed_id,
                     "closed": len(closed.get("closed") or [])})
            except Exception as exc:  # noqa: BLE001 - prizes still pay
                _log.warning("season close failed for %s: %s",
                             group_id, exc)
        for entry in data.get("archive", []):
            if entry.get("settled"):
                continue
            board = SeasonLeaderboard.from_dict(entry["board"])
            members = dict(entry.get("members") or {})
            # A member id learned AFTER the season closed (the
            # winner played any game in the new season) still
            # routes the prize: the archived snapshot never
            # updates on its own, so overlay the live map. Without
            # this the retry could never succeed — the payout
            # stayed unpaid forever while the id sat one file over.
            for _name, _mid in (data.get("members") or {}).items():
                members.setdefault(_name, _mid)
            entry["members"] = members
            if ledger_for is not None:
                ledger = ledger_for(group_id, members)
            else:
                if econ is None:
                    econ = _prize_economy(context)
                ledger = _ledger_for(econ, group_id, members)
            payouts = SeasonPrize(
                season_id=entry["season"]["id"]).distribute(board, ledger)
            entry["payouts"] = payouts
            entry["settled"] = all(p.get("paid") for p in payouts)
            for p in payouts:
                row = {"group": group_id, "season": entry["season"]["id"],
                       "player": p["player"], "rank": p["rank"],
                       "amount": p["amount"]}
                if p.get("paid"):
                    summary["paid"].append(row)
                else:
                    # Never a bare unpaid line: the reason decides
                    # the next action (find the member id vs fix
                    # the ledger), and the warning lands in the log
                    # every tick it stays unpaid.
                    row["reason"] = (
                        "no member id on file"
                        if p["player"] not in members
                        else "ledger refused payout")
                    _log.warning(
                        "season prize unpaid for %s in %s (%s, rank %s, "
                        "amount %s): %s",
                        p["player"], group_id, entry["season"]["id"],
                        p["rank"], p["amount"], row["reason"])
                    summary["unpaid"].append(row)
        store.save(group_id, data)
        summary["groups"] += 1
    return summary


def _job_field(job: Any, name: str) -> Any:
    if isinstance(job, dict):
        return job.get(name, "")
    return getattr(job, name, "")


def _spec_matches(stored: Any, spec: str) -> bool:
    return str(stored or "") == spec


def ensure_season_tick_job(scheduler: Any, *,
                           spec: str = SEASON_SPEC) -> Any:
    """Register the durable season tick job. Idempotent — mirrors
    ``ensure_failure_loop_job``: an existing job at the requested
    cadence is returned as-is, a stale one is replaced. Best-effort:
    never raises (a missing scheduler just means no scheduled tick
    runs; rollover still happens lazily on recorded results). The
    job is ``routine=True`` — runs journal with AA-67 honesty
    (skipped/missed runs record ok=False) and never page."""
    if scheduler is None:
        return None
    try:
        return ensure_job(scheduler, SEASON_JOB, spec, "tool",
                             {"tool": SEASON_TOOL, "args": {}},
                             routine=True)
    except Exception:  # noqa: BLE001 - scheduling is best-effort
        return None


# ───────────────────────── async multiplayer ────────────────────────────────

def _async_root() -> Path:
    """Where async games live: ``$NM_ASYNC_GAMES_DIR``, else a
    per-process temp dir under pytest, else
    ``$NM_HOME/community/async_games`` in production — the same
    community-family shape as the seasons store (slice 57). The
    old ``~/.devon/community/async_games`` default is read-only
    legacy."""
    return _resolve_store_dir("NM_ASYNC_GAMES_DIR", "async_games",
                              family="community")


def _legacy_async_root() -> Path:
    """The pre-slice-57 location under ``~/.devon/community``.
    Read-only legacy — loads still read it, nothing is ever
    written there."""
    return Path.home() / ".devon" / "community" / "async_games"


def _legacy_async_enabled() -> bool:
    """Whether the legacy location may be consulted at all — the
    async twin of :func:`_legacy_seasons_enabled`: under pytest
    only an explicitly patched legacy root is consulted, never the
    user's real home."""
    if not _store_under_pytest():
        return True
    return _legacy_async_root() != (
        Path.home() / ".devon" / "community" / "async_games")


@dataclass
class AsyncGameState:
    """Serialized state for one async game. ``phase`` is the state machine.

    ``members`` maps player display name → member id (the
    platform-scoped id the season prize payout routes through).
    It is filled from the game's own records — whoever joins or
    acts in the game — never from engine-game history, so a
    pure async-game winner still has a payable identity at
    settle time. Legacy files without it load as empty."""

    id: str
    game: str
    group_id: str
    players: list[str]
    phase: str
    state: dict[str, Any] = field(default_factory=dict)
    members: dict[str, str] = field(default_factory=dict)
    created_ts: float = 0.0
    updated_ts: float = 0.0
    deadline_ts: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> AsyncGameState:
        return cls(id=str(d["id"]), game=str(d["game"]),
                   group_id=str(d["group_id"]), players=list(d.get("players", [])),
                   phase=str(d["phase"]), state=dict(d.get("state", {})),
                   members={str(k): str(v)
                            for k, v in (d.get("members") or {}).items()},
                   created_ts=float(d.get("created_ts", 0)),
                   updated_ts=float(d.get("updated_ts", 0)),
                   deadline_ts=d.get("deadline_ts"))

    def note_member(self, name: str, member_id: str) -> None:
        """Record a player's member id from the game's own
        records. Only players of this game are recorded, and a
        later sighting wins (a re-pair can change the id)."""
        if name and member_id and name in self.players:
            self.members[str(name)] = str(member_id)


class AsyncGameStore:
    """JSON persistence for async games, one file per group."""

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root is not None else _async_root()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, group_id: str) -> Path:
        safe = group_id.replace("/", "_").replace("\\", "_").strip() or "group"
        return self.root / f"{safe}.json"

    def _legacy_path(self, group_id: str) -> Path:
        safe = group_id.replace("/", "_").replace("\\", "_").strip() or "group"
        return _legacy_async_root() / f"{safe}.json"

    def save(self, game: AsyncGameState) -> None:
        path = self._path(game.group_id)
        items = self.load_all(game.group_id)
        items = [g for g in items if g.id != game.id] + [game]
        # Atomic write, like the quiz/season stores: a crash
        # mid-write must never leave a torn file that loads as
        # "no game running".
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps([g.to_dict() for g in items], indent=1),
                       encoding="utf-8")
        tmp.replace(path)
        # First save of a legacy group migrates it: the live file
        # now holds the games, the legacy file goes away. Only when
        # the legacy location is enabled (never the real home
        # under pytest — see _legacy_async_enabled).
        if _legacy_async_enabled():
            legacy = self._legacy_path(game.group_id)
            if legacy != path:
                legacy.unlink(missing_ok=True)

    def load_all(self, group_id: str) -> list[AsyncGameState]:
        """Load a group's async games: the live store first, the
        legacy ``~/.devon`` location second (slice 57 — a corrupt
        live file still wins over legacy, as before; the legacy
        location is never consulted under pytest unless a test
        patched it — see :func:`_legacy_async_enabled`)."""
        path = self._path(group_id)
        if not path.exists() and _legacy_async_enabled():
            legacy = self._legacy_path(group_id)
            if legacy.exists():
                path = legacy
        if not path.exists():
            return []
        try:
            return [AsyncGameState.from_dict(d) for d in json.loads(path.read_text(encoding="utf-8"))]
        except (json.JSONDecodeError, OSError, KeyError, TypeError, ValueError) as exc:
            # Loud, not silent: a corrupt file used to read as an
            # empty list, and every live game in the group simply
            # vanished from view with no trace.
            _log.warning("async games: bad file %s: %s", path.name, exc)
            return []

    def load(self, group_id: str, game_id: str) -> AsyncGameState | None:
        for game in self.load_all(group_id):
            if game.id == game_id:
                return game
        return None


class MurderMysteryGame:
    """Multi-day murder mystery. Phases: setup → investigating → accusation → solved.

    Constructed with players it starts investigating at once (the
    original shape — the culprit is picked at construction). Built
    with no players it opens in ``setup``: members join with
    :meth:`add_player`, then :meth:`begin` picks the culprit and
    opens the investigation. That is the shape the group command
    path uses — a mystery needs a signup, not a pre-made roster.
    """

    PHASES = ("setup", "investigating", "accusation", "solved")

    def __init__(self, group_id: str, players: list[str], seed: int = 0,
                 clues: list[str] | None = None,
                 members: dict[str, str] | None = None) -> None:
        rng = random.Random(seed or hash(group_id) & 0xFFFFFFFF)
        players = list(players)
        culprit = rng.choice(players) if players else ""
        self.state = AsyncGameState(
            id=new_short_id(), game="murder_mystery", group_id=group_id,
            players=players,
            phase="investigating" if players else "setup",
            state={"culprit": culprit,
                   "clues": list(clues or ["a muddy footprint", "a torn invitation",
                                           "a missing key", "a whispered name"]),
                   "revealed": [], "accusations": {}, "solved_by": None},
            members=dict(members or {}),
            created_ts=time.time(), updated_ts=time.time())

    @classmethod
    def from_state(cls, state: AsyncGameState) -> MurderMysteryGame:
        """Rehydrate a stored game without re-picking the culprit."""
        obj = cls.__new__(cls)
        obj.state = state
        return obj

    def add_player(self, name: str, member_id: str = "") -> tuple[bool, str]:
        if self.state.phase != "setup":
            return False, "signups are closed — the mystery is already running"
        if name in self.state.players:
            return False, f"{name} is already in"
        self.state.players.append(name)
        self.state.note_member(name, member_id)
        self.state.updated_ts = time.time()
        return True, f"🕵️ {name} joined the mystery ({len(self.state.players)} in)"

    def begin(self, seed: int = 0) -> tuple[bool, str]:
        if self.state.phase != "setup":
            return False, f"the mystery is already {self.state.phase}"
        if len(self.state.players) < 2:
            return False, "need at least 2 players — more to join first"
        rng = random.Random(seed or hash(self.state.group_id) & 0xFFFFFFFF)
        self.state.state["culprit"] = rng.choice(self.state.players)
        self.state.phase = "investigating"
        self.state.updated_ts = time.time()
        return True, ("🕵️ the mystery begins! Someone in this group is "
                      "the culprit. Reveal clues with /game mystery clue, "
                      "then accuse with /game mystery accuse <name>.")

    def reveal_clue(self) -> tuple[bool, str]:
        st = self.state.state
        if self.state.phase != "investigating":
            return False, f"no clues to reveal in phase {self.state.phase}"
        remaining = [c for c in st["clues"] if c not in st["revealed"]]
        if not remaining:
            self.state.phase = "accusation"
            return False, "all clues revealed — time to accuse"
        clue = remaining[0]
        st["revealed"].append(clue)
        if len(st["revealed"]) >= len(st["clues"]):
            self.state.phase = "accusation"
        self.state.updated_ts = time.time()
        return True, f"🔍 clue: {clue}"

    def accuse(self, player: str, suspect: str,
               member_id: str = "") -> tuple[bool, str]:
        if self.state.phase not in ("investigating", "accusation"):
            return False, f"cannot accuse in phase {self.state.phase}"
        if player not in self.state.players:
            return False, f"{player} is not playing"
        self.state.note_member(player, member_id)
        self.state.state["accusations"][player] = suspect
        if suspect == self.state.state["culprit"]:
            self.state.phase = "solved"
            self.state.state["solved_by"] = player
            self.state.updated_ts = time.time()
            return True, f"🎉 {player} solved it! The culprit was {suspect}."
        return False, f"❌ {player} accused {suspect} — wrong. The mystery continues."

    def status(self) -> str:
        st = self.state.state
        return (f"🕵️ murder mystery — {self.state.phase} · "
                f"{len(st['revealed'])}/{len(st['clues'])} clues revealed · "
                f"{len(st['accusations'])} accusations")


class ScavengerHuntGame:
    """Multi-day scavenger hunt. Phases: hunting → finished.

    Photo proof: a photo submission carries a hash (of the photo's
    file id / bytes) that is registered hunt-wide — the same photo
    can never prove two finds, for two items or two players. Hunts
    run in one of two verify modes: ``auto`` (a hash-unique photo
    counts at once) or ``confirm`` (photo finds sit pending until a
    hunt admin confirms them). Scoring pays for speed and for
    verified proof: 10 per find, +5 when you are the first to find
    that item, +5 more when the find is photo-verified.
    """

    #: Photo-like proof kinds — the attachment IS the evidence, and
    #: it is the kind that carries a hash and can pend for confirm.
    PHOTO_KINDS = frozenset({"photo", "image", "picture"})

    def __init__(self, group_id: str, players: list[str],
                 items: list[str] | None = None,
                 members: dict[str, str] | None = None,
                 verify_mode: str = "auto") -> None:
        mode = (verify_mode or "auto").strip().lower()
        if mode not in ("auto", "confirm"):
            mode = "auto"
        self.state = AsyncGameState(
            id=new_short_id(), game="scavenger_hunt", group_id=group_id,
            players=list(players), phase="hunting",
            state={"items": list(items or ["a photo of a cat", "a local proverb",
                                           "a screenshot of today's weather",
                                           "a voice note saying hello"]),
                   "found": {}, "first_finish": None,
                   # photo-proof bookkeeping
                   "verify_mode": mode,
                   "admins": list(players[:1]),
                   "pending": {}, "photo_hashes": {},
                   "first_finder": {}},
            members=dict(members or {}),
            created_ts=time.time(), updated_ts=time.time())

    @classmethod
    def from_state(cls, state: AsyncGameState) -> ScavengerHuntGame:
        """Rehydrate a stored hunt without resetting finds."""
        obj = cls.__new__(cls)
        obj.state = state
        return obj

    def add_player(self, name: str, member_id: str = "") -> tuple[bool, str]:
        if self.state.phase != "hunting":
            return False, f"the hunt is {self.state.phase}"
        if name in self.state.players:
            return False, f"{name} is already hunting"
        self.state.players.append(name)
        self.state.note_member(name, member_id)
        self.state.updated_ts = time.time()
        return True, f"🧭 {name} joined the hunt ({len(self.state.players)} in)"

    # ── photo proof: hash / dedup / admin confirm / scoring ──────

    @staticmethod
    def photo_hash_for(proof: str) -> str:
        """The dedup hash for one photo: sha256 of the file id (or
        the raw bytes repr) the chat layer hands over. Two
        submissions with the same hash are the same photo."""
        return hashlib.sha256(
            str(proof or "").strip().encode("utf-8")).hexdigest()

    @staticmethod
    def photo_hash_for_bytes(data: bytes) -> str:
        """The dedup hash for a photo's actual bytes — the strong
        form: two uploads of the same picture hash alike even when
        the platform hands out different file ids (re-uploads,
        WhatsApp bridge downloads). The file-id hash above is the
        fallback when only the platform handle survives."""
        return hashlib.sha256(bytes(data or b"")).hexdigest()

    @classmethod
    def is_photo_kind(cls, proof_kind: str = "") -> bool:
        return (proof_kind or "").strip().lower() in cls.PHOTO_KINDS

    def verify_mode(self) -> str:
        return str(self.state.state.get("verify_mode") or "auto")

    def set_verify_mode(self, admin: str, mode: str) -> tuple[bool, str]:
        mode = (mode or "").strip().lower()
        if mode not in ("auto", "confirm"):
            return False, "verify mode is 'auto' or 'confirm'"
        if self.state.state.get("found"):
            return False, "the hunt already has finds — mode is locked in"
        if admin not in self.state.state.get("admins", []):
            return False, f"only a hunt admin can set the verify mode ({admin} isn't one)"
        self.state.state["verify_mode"] = mode
        self.state.updated_ts = time.time()
        return True, (f"🧭 verify mode is now '{mode}'"
                      + (" — photo finds wait for an admin to confirm them"
                         if mode == "confirm"
                         else " — hash-unique photos count at once"))

    def add_admin(self, admin: str, name: str) -> tuple[bool, str]:
        if admin not in self.state.state.get("admins", []):
            return False, f"only a hunt admin can add admins ({admin} isn't one)"
        admins = self.state.state.setdefault("admins", [])
        if name in admins:
            return False, f"{name} is already a hunt admin"
        admins.append(name)
        self.state.updated_ts = time.time()
        return True, f"🧭 {name} is now a hunt admin"

    def pending_list(self) -> list[dict[str, Any]]:
        """Photo finds waiting for an admin confirm."""
        out: list[dict[str, Any]] = []
        for player, items in (self.state.state.get("pending") or {}).items():
            for item, rec in (items or {}).items():
                out.append({"player": player, "item": item, **dict(rec)})
        out.sort(key=lambda r: float(r.get("ts") or 0))
        return out

    def _register_find(self, player: str, item: str,
                       proof: str, proof_kind: str, why: str,
                       photo_hash: str | None, verified: bool,
                       now: float, photo_file_id: str | None = None
                       ) -> None:
        found = self.state.state["found"].setdefault(player, [])
        if item not in found:
            found.append(item)
        if item not in self.state.state.setdefault("first_finder", {}):
            self.state.state["first_finder"][item] = player
        if photo_hash:
            self.state.state.setdefault("photo_hashes", {})[photo_hash] = {
                "player": player, "item": item, "ts": now}
        proofs = self.state.state.setdefault("proofs", {})
        proofs.setdefault(player, {})[item] = {
            "proof": (proof or "").strip(),
            "kind": (proof_kind or "text").strip().lower(),
            "why": why, "verified": bool(verified),
            "photo_hash": photo_hash,
            # the platform handle, when the chat layer supplied one:
            # the bot re-fetches the photo by it later; the hash is
            # the dedup key, the file id is the retrieval key.
            "photo_file_id": (photo_file_id or "").strip() or None,
            "ts": now}
        self.state.updated_ts = now

    def confirm(self, admin: str, player: str, item: str,
                approve: bool = True,
                now: float | None = None) -> tuple[bool, str]:
        """An admin rules on a pending photo find. Approve → the
        find counts (photo-verified, hash registered). Reject → the
        find is dropped and the hash is freed for a real photo."""
        if admin not in self.state.state.get("admins", []):
            return False, f"only a hunt admin can confirm finds ({admin} isn't one)"
        pending = self.state.state.setdefault("pending", {})
        rec = (pending.get(player) or {}).get(item)
        if rec is None:
            return False, f"no pending photo find for {player} on {item!r}"
        now = time.time() if now is None else float(now)
        del pending[player][item]
        if not pending[player]:
            del pending[player]
        if not approve:
            self.state.updated_ts = now
            return True, (f"❌ {admin} rejected {player}'s photo for "
                          f"{item!r} — the find doesn't count")
        self._register_find(player, item, str(rec.get("proof") or ""),
                            str(rec.get("kind") or "photo"),
                            "admin-confirmed photo", rec.get("photo_hash"),
                            True, now,
                            photo_file_id=rec.get("photo_file_id"))
        if len(self.state.state["found"].get(player, [])) >= len(
                self.state.state["items"]):
            self.state.phase = "finished"
            self.state.state["first_finish"] = player
            return True, (f"✅ {admin} confirmed {player}'s photo for "
                          f"{item!r} — 🏁 {player} found everything!")
        return True, (f"✅ {admin} confirmed {player}'s photo for "
                      f"{item!r} "
                      f"({len(self.state.state['found'].get(player, []))}/"
                      f"{len(self.state.state['items'])})")

    def score(self, player: str) -> int:
        """10 per find, +5 for being first to an item, +5 per
        photo-verified find. Pending finds score nothing — an
        unconfirmed photo is not a find yet."""
        found = self.state.state.get("found", {}).get(player, [])
        proofs = (self.state.state.get("proofs", {}).get(player, {}))
        first = self.state.state.get("first_finder", {})
        total = 0
        for item in found:
            total += 10
            if first.get(item) == player:
                total += 5
            if (proofs.get(item) or {}).get("verified"):
                total += 5
        return total

    def scores(self) -> list[tuple[str, int]]:
        """Every hunter by score, best first (ties: most finds, then name)."""
        found = self.state.state.get("found", {})
        return sorted(
            ((p, self.score(p)) for p in self.state.players),
            key=lambda r: (-r[1], -len(found.get(r[0], [])), r[0]))

    #: Words in a hunt item that carry no evidence on their own
    #: ("a", "photo of", …) — a text proof must name at least one of
    #: the item's remaining content words to count as evidence.
    _PROOF_STOPWORDS = frozenset({
        "a", "an", "the", "of", "and", "or", "my", "your", "his", "her",
        "its", "this", "that", "with", "for", "from", "photo", "picture",
        "screenshot", "voice", "note", "saying", "hello", "today",
        "todays", "local", "find", "found",
    })

    @classmethod
    def validate_proof(cls, item: str, proof: str = "",
                       proof_kind: str = "text") -> tuple[bool, str]:
        """Does this proof actually evidence ``item``?

        Media proof (a photo / voice note / video attached — the
        chat layer passes ``proof_kind``) is evidence in itself: the
        attachment IS the thing found. Text proof has to earn it:
        it must name at least one of the item's content words, or
        be a long descriptive account (40+ chars) that plausibly
        describes the find. Empty, one-word-generic ("found it",
        "done", "yes") and copy-of-the-item text is rejected
        honestly, naming what is missing — a claim is not a find.
        """
        kind = (proof_kind or "text").strip().lower()
        if kind in {"photo", "image", "voice", "video", "audio",
                    "media", "attachment"}:
            return True, "media proof attached"
        text = (proof or "").strip()
        if not text:
            return False, ("no proof — attach a photo/voice note, or "
                           "describe where and when you found it "
                           "(name the thing itself, not just “found it”).")
        content = [w.strip(".,!?\"'").lower()
                   for w in str(item).split()
                   if w.strip(".,!?\"'").lower()
                   and w.strip(".,!?\"'").lower()
                   not in cls._PROOF_STOPWORDS]
        lowered = text.lower()
        if not content:
            # the item is all generic words ("a voice note saying
            # hello") — any proof that repeats one of its words
            # and says something real about it counts.
            item_words = {w.strip(".,!?\"'").lower()
                          for w in str(item).split()}
            if any(w and w in lowered for w in item_words) \
                    and len(text) >= 8:
                return True, "proof matches the item"
        named = [w for w in content if w and w in lowered]
        if named:
            return True, f"proof names {', '.join(named)}"
        if len(text) >= 40:
            return True, "descriptive proof accepted"
        return False, (f"that doesn't evidence {item!r} — the proof "
                       f"has to name the thing ({', '.join(content) or 'describe it'}), "
                       "attach a photo/voice note, or describe the "
                       "find in your own words (40+ chars).")

    def submit(self, player: str, item: str, proof: str = "",
               member_id: str = "", proof_kind: str = "text",
               photo_hash: str | None = None,
               photo_file_id: str | None = None,
               now: float | None = None
               ) -> tuple[bool, str]:
        if self.state.phase != "hunting":
            return False, f"hunt is {self.state.phase}"
        if player not in self.state.players:
            return False, f"{player} is not playing"
        self.state.note_member(player, member_id)
        if item not in self.state.state["items"]:
            return False, f"{item!r} is not on the hunt list"
        found = self.state.state["found"].setdefault(player, [])
        if item in found:
            return False, f"{player} already found {item!r}"
        now = time.time() if now is None else float(now)
        kind = (proof_kind or "text").strip().lower()
        # ── photo proof: hash + dedup + (in confirm mode) pend ──
        if self.is_photo_kind(kind):
            photo_id = (photo_file_id or "").strip() or (proof or "").strip()
            if not photo_id and not (photo_hash or "").strip():
                return False, ("a photo find needs the photo itself — "
                               "attach it, don't just name it.")
            phash = (photo_hash or "").strip() or self.photo_hash_for(photo_id)
            prior = (self.state.state.get("photo_hashes") or {}).get(phash)
            if prior is not None:
                return False, (f"that photo was already used — "
                               f"{prior.get('player')} proved "
                               f"{prior.get('item')!r} with it. One "
                               f"photo, one find.")
            pending = self.state.state.setdefault("pending", {})
            if (pending.get(player) or {}).get(item) is not None:
                return False, (f"{player}'s photo for {item!r} is "
                               f"already waiting for an admin to confirm")
            if self.verify_mode() == "confirm":
                pending.setdefault(player, {})[item] = {
                    "proof": (proof or "").strip(),
                    "kind": kind, "photo_hash": phash, "ts": now,
                    "photo_file_id": (photo_file_id or "").strip()
                                     or None,
                    "why": "photo proof — awaiting admin confirm"}
                self.state.updated_ts = now
                return True, (f"📸 {player}'s photo for {item!r} is in — "
                              f"waiting for a hunt admin to confirm it "
                              f"(/game hunt confirm {player} {item})")
            self._register_find(player, item, proof, kind,
                                "photo proof (hash-unique)", phash, True, now,
                                photo_file_id=photo_file_id)
        else:
            ok, why = self.validate_proof(item, proof,
                                          proof_kind=proof_kind)
            if not ok:
                return False, why
            self._register_find(player, item, proof, kind, why, None,
                                False, now)
        if len(self.state.state["found"].get(player, [])) >= len(
                self.state.state["items"]):
            self.state.phase = "finished"
            self.state.state["first_finish"] = player
            return True, f"🏁 {player} found everything — hunt complete!"
        return True, f"✅ {player} found {item!r} ({len(self.state.state['found'].get(player, []))}/{len(self.state.state['items'])})"

    def standings(self) -> list[tuple[str, int]]:
        found = self.state.state["found"]
        return sorted(((p, len(found.get(p, []))) for p in self.state.players),
                      key=lambda r: (-r[1], r[0]))

    def status(self) -> str:
        top = self.scores()
        lead = (f"leading: {top[0][0]} ({top[0][1]} pts)"
                if top and top[0][1] else "no finds yet")
        pend = len(self.pending_list())
        pend_note = f" · {pend} photo(s) awaiting confirm" if pend else ""
        return (f"🧭 scavenger hunt — {self.state.phase} · {lead}"
                f"{pend_note} · verify: {self.verify_mode()}")


#: Offices a group can elect. Each office has distinct powers —
#: the policies its holder may enact — and a default term in days
#: (0 = unlimited: a term length is a knob, never a hard cap).
#: An election for an office outside this table is a custom office:
#: it elects a holder with no policies of its own.
OFFICES: dict[str, dict[str, Any]] = {
    "mayor": {"blurb": "runs the town — festivals and double-XP days",
              "policies": ("double_xp", "quest_boost"), "term_days": 7},
    "treasurer": {"blurb": "holds the purse — coin rushes and shop sales",
                  "policies": ("coin_rush", "shop_sale"), "term_days": 7},
    "quizmaster": {"blurb": "runs quiz night — double XP and quest boosts",
                   "policies": ("double_xp", "quest_boost"), "term_days": 7},
    "sheriff": {"blurb": "keeps the peace — bounties on arena and duel wins",
                "policies": ("bounty",), "term_days": 7},
}

#: Policies an office-holder can enact. ``kind`` is the economy
#: dial it moves; ``days`` is the default duration (0 = lasts
#: until revoked or the holder is recalled).
POLICIES: dict[str, dict[str, Any]] = {
    "double_xp": {"kind": "xp", "mult": 2.0, "days": 3,
                  "blurb": "every game pays double XP while active"},
    "coin_rush": {"kind": "coins", "mult": 1.5, "days": 3,
                  "blurb": "every game pays +50% coins while active"},
    "shop_sale": {"kind": "shop", "pct": 10, "days": 3,
                  "blurb": "the shop sells at 10% off while active"},
    "quest_boost": {"kind": "quest", "mult": 1.25, "days": 3,
                    "blurb": "season-quest payouts pay +25% while active"},
    "bounty": {"kind": "bounty", "bonus": 25, "days": 3,
               "blurb": "arena and duel wins pay +25 🪙 while active"},
}


def offices_text() -> str:
    """The offices catalogue — one line per office, powers included."""
    lines = ["🏛️ offices — elect one per election; the holder's "
             "policies move the group economy:"]
    for office, spec in OFFICES.items():
        powers = ", ".join(
            f"{slug} ({POLICIES[slug]['blurb']})"
            for slug in spec["policies"])
        term = spec["term_days"]
        term_note = f"{term}-day term" if term else "unlimited term"
        lines.append(f"  • {office} — {spec['blurb']} · {term_note}\n"
                     f"    powers: {powers}")
    return "\n".join(lines)


class ElectionGame:
    """Group election over days. Phases: nominations → voting → closed.

    A closed election seats a holder for a term: the holder's
    office carries real powers — policies that move the group
    economy (double XP, coin rush, shop sale, quest boost, bounty)
    while they are active. The group can take the office back: a
    recall vote by a strict majority of the roster removes the
    holder and revokes every policy they enacted.
    """

    def __init__(self, group_id: str, players: list[str], office: str = "mayor",
                 members: dict[str, str] | None = None,
                 term_days: int | None = None,
                 now: float | None = None) -> None:
        office = (office or "mayor").strip().lower()
        spec = OFFICES.get(office)
        term = (int(spec["term_days"]) if term_days is None and spec
                else (7 if term_days is None else int(term_days)))
        self.state = AsyncGameState(
            id=new_short_id(), game="election", group_id=group_id,
            players=list(players), phase="nominations",
            state={"office": office, "candidates": [], "votes": {},
                   "winner": None, "holder": None,
                   "term_days": max(0, term),
                   "term_started_ts": None, "term_ends_ts": None,
                   "policies": [], "recall": None, "recalled": False},
            members=dict(members or {}),
            created_ts=time.time(), updated_ts=time.time())

    @classmethod
    def from_state(cls, state: AsyncGameState) -> ElectionGame:
        """Rehydrate a stored election without resetting votes."""
        obj = cls.__new__(cls)
        obj.state = state
        # legacy files predate terms/policies/recall — fill the
        # missing keys so old elections read, not crash.
        st = obj.state.state
        st.setdefault("holder", st.get("winner"))
        st.setdefault("term_days", 7)
        st.setdefault("term_started_ts", None)
        st.setdefault("term_ends_ts", None)
        st.setdefault("policies", [])
        st.setdefault("recall", None)
        st.setdefault("recalled", False)
        return obj

    def add_player(self, name: str, member_id: str = "") -> tuple[bool, str]:
        """Join the election (any phase before it closes). The
        command path used to append to ``players`` directly and
        never recorded the member id — the winner's prize then
        had nowhere to go."""
        if self.state.phase == "closed":
            return False, "this election is closed"
        if name in self.state.players:
            return False, f"{name} is already in this election."
        self.state.players.append(name)
        self.state.note_member(name, member_id)
        self.state.updated_ts = time.time()
        return True, f"🗳️ {name} joined the election."

    def nominate(self, nominator: str, candidate: str,
                 member_id: str = "") -> tuple[bool, str]:
        if self.state.phase != "nominations":
            return False, "nominations are closed"
        self.state.note_member(nominator, member_id)
        if candidate not in self.state.state["candidates"]:
            self.state.state["candidates"].append(candidate)
        return True, f"🗳️ {nominator} nominated {candidate} for {self.state.state['office']}"

    def open_voting(self) -> tuple[bool, str]:
        if self.state.phase != "nominations":
            return False, f"cannot open voting from {self.state.phase}"
        if not self.state.state["candidates"]:
            return False, "no candidates — nominate someone first"
        self.state.phase = "voting"
        return True, f"🗳️ voting open for {self.state.state['office']}: " + \
            ", ".join(self.state.state["candidates"])

    def vote(self, voter: str, candidate: str,
             member_id: str = "") -> tuple[bool, str]:
        if self.state.phase != "voting":
            return False, f"voting is not open (phase: {self.state.phase})"
        if candidate not in self.state.state["candidates"]:
            return False, f"{candidate} is not a candidate"
        if voter in self.state.state["votes"]:
            return False, f"{voter} already voted"
        self.state.note_member(voter, member_id)
        self.state.state["votes"][voter] = candidate
        return True, f"✅ {voter} voted for {candidate}"

    def close(self, now: float | None = None) -> tuple[bool, str]:
        if self.state.phase != "voting":
            return False, f"cannot close from {self.state.phase}"
        now = time.time() if now is None else float(now)
        tally: dict[str, int] = {}
        for cand in self.state.state["votes"].values():
            tally[cand] = tally.get(cand, 0) + 1
        self.state.phase = "closed"
        self.state.updated_ts = now
        if not tally:
            return True, "election closed — no votes cast"
        winner = sorted(tally.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        self.state.state["winner"] = winner
        self.state.state["holder"] = winner
        self.state.state["term_started_ts"] = now
        term_days = int(self.state.state.get("term_days") or 0)
        self.state.state["term_ends_ts"] = (
            now + term_days * 86400 if term_days > 0 else None)
        term_note = (f" — {term_days}-day term"
                     if term_days > 0 else " — unlimited term")
        return True, (f"🏆 {winner} wins {self.state.state['office']} "
                      f"with {tally[winner]} vote(s){term_note}. "
                      f"As {self.state.state['office']} they can enact "
                      f"policies — /game election offices to see them.")

    # ── terms ──────────────────────────────────────────────────────

    def term_expired(self, now: float | None = None) -> bool:
        ends = self.state.state.get("term_ends_ts")
        if ends is None:
            return False
        now = time.time() if now is None else float(now)
        return now >= float(ends)

    def term_status(self, now: float | None = None) -> str:
        st = self.state.state
        holder = st.get("holder")
        if not holder:
            return "the office is vacant — no holder in term"
        now = time.time() if now is None else float(now)
        ends = st.get("term_ends_ts")
        if ends is None:
            return (f"{holder} holds {st.get('office')} — unlimited term")
        left = float(ends) - now
        if left <= 0:
            return (f"{holder}'s term as {st.get('office')} has expired — "
                    f"a new election can open")
        days = left / 86400
        return (f"{holder} holds {st.get('office')} — "
                f"{days:.1f} day(s) left of a "
                f"{int(st.get('term_days') or 0)}-day term")

    # ── policies: the office's real powers ─────────────────────────

    def office_policies(self) -> tuple[str, ...]:
        spec = OFFICES.get(str(self.state.state.get("office") or ""))
        return tuple(spec["policies"]) if spec else ()

    def active_policies(self, now: float | None = None
                        ) -> list[dict[str, Any]]:
        """Live policies, expired ones pruned as they are found."""
        now = time.time() if now is None else float(now)
        live: list[dict[str, Any]] = []
        changed = False
        for rec in self.state.state.get("policies") or []:
            ends = rec.get("ends_ts")
            if ends is not None and now >= float(ends):
                changed = True
                continue
            live.append(rec)
        if changed:
            self.state.state["policies"] = live
            self.state.updated_ts = now
        return live

    def enact_policy(self, holder: str, slug: str,
                     duration_days: int | None = None,
                     now: float | None = None) -> tuple[bool, str]:
        """The holder enacts one of their office's policies. Only
        the sitting holder, only their own office's policies, one
        live copy of each policy at a time."""
        st = self.state.state
        if self.state.phase != "closed":
            return False, "policies come from a seated holder — this election hasn't closed"
        if st.get("holder") != holder:
            return False, f"only the sitting {st.get('office')} ({st.get('holder')}) can enact policies"
        slug = (slug or "").strip().lower()
        spec = POLICIES.get(slug)
        if spec is None:
            return False, f"no such policy {slug!r} — see /game election offices"
        if slug not in self.office_policies():
            return False, (f"a {st.get('office')} cannot enact {slug} — "
                           f"their policies are: "
                           f"{', '.join(self.office_policies()) or 'none'}")
        now = time.time() if now is None else float(now)
        live = self.active_policies(now)
        if any(r.get("slug") == slug for r in live):
            return False, f"{slug} is already active — revoke it first to re-enact"
        days = (int(spec["days"]) if duration_days is None
                else max(0, int(duration_days)))
        rec = {"slug": slug, "kind": str(spec["kind"]),
               "by": holder, "office": str(st.get("office") or ""),
               "enacted_ts": now,
               "ends_ts": now + days * 86400 if days > 0 else None}
        live.append(rec)
        st["policies"] = live
        self.state.updated_ts = now
        dur = f"for {days} day(s)" if days > 0 else "until revoked"
        return True, (f"📜 {holder} ({st.get('office')}) enacts {slug} "
                      f"{dur} — {spec['blurb']}")

    def revoke_policy(self, holder: str, slug: str,
                      now: float | None = None) -> tuple[bool, str]:
        st = self.state.state
        if st.get("holder") != holder:
            return False, f"only the sitting {st.get('office')} ({st.get('holder')}) can revoke policies"
        slug = (slug or "").strip().lower()
        now = time.time() if now is None else float(now)
        live = self.active_policies(now)
        kept = [r for r in live if r.get("slug") != slug]
        if len(kept) == len(live):
            return False, f"{slug} is not active"
        st["policies"] = kept
        self.state.updated_ts = now
        return True, f"📜 {holder} revoked {slug}"

    # ── recall / impeachment: the group takes the office back ─────

    def start_recall(self, caller: str,
                     now: float | None = None) -> tuple[bool, str]:
        st = self.state.state
        if self.state.phase != "closed" or not st.get("holder"):
            return False, "there is no sitting holder to recall"
        if st.get("recall") is not None:
            return False, "a recall is already running — vote on it"
        now = time.time() if now is None else float(now)
        st["recall"] = {"started_by": caller, "started_ts": now,
                        "votes": {}}
        self.state.updated_ts = now
        return True, (f"⚠️ {caller} opened a recall against "
                      f"{st['holder']} ({st.get('office')}). Every "
                      f"player votes: /game election recall yes (remove "
                      f"them) or /game election recall no (keep them). "
                      f"A strict majority of the roster removes them.")

    def recall_vote(self, voter: str, approve: bool,
                    now: float | None = None) -> tuple[bool, str]:
        st = self.state.state
        rec = st.get("recall")
        if rec is None:
            return False, "no recall is running — open one with /game election recall"
        if voter not in self.state.players:
            return False, f"{voter} is not in this election"
        if voter in rec["votes"]:
            return False, f"{voter} already voted in this recall"
        now = time.time() if now is None else float(now)
        rec["votes"][voter] = bool(approve)
        self.state.updated_ts = now
        yes = sum(1 for v in rec["votes"].values() if v)
        no = len(rec["votes"]) - yes
        roster = len(self.state.players)
        if yes > roster // 2:
            holder = st.get("holder")
            st["holder"] = None
            st["policies"] = []
            st["recall"] = None
            st["recalled"] = True
            return True, (f"🏛️ recall passes {yes}–{no}: {holder} is "
                          f"removed as {st.get('office')} and every "
                          f"policy they enacted is revoked. The office "
                          f"is vacant — a new election can open.")
        if no > roster // 2:
            st["recall"] = None
            self.state.updated_ts = now
            return True, (f"🏛️ recall fails {yes}–{no}: "
                          f"{st.get('holder')} keeps the office.")
        return True, (f"🗳️ {voter} voted "
                      f"{'to remove' if approve else 'to keep'} — "
                      f"recall stands {yes}–{no} "
                      f"(majority of {roster} decides)")

    def recall_status(self) -> str:
        rec = self.state.state.get("recall")
        if rec is None:
            return "no recall is running"
        yes = sum(1 for v in rec["votes"].values() if v)
        no = len(rec["votes"]) - yes
        return (f"recall against {self.state.state.get('holder')} "
                f"({self.state.state.get('office')}) — {yes} to remove, "
                f"{no} to keep, majority of "
                f"{len(self.state.players)} decides")

    def status(self) -> str:
        st = self.state.state
        base = (f"🗳️ election — {st.get('office')} · {self.state.phase}")
        if st.get("winner"):
            base += f" · winner: {st['winner']}"
        if st.get("holder"):
            base += f" · holder: {st['holder']}"
        live = self.active_policies()
        if live:
            base += " · policies: " + ", ".join(
                r.get("slug", "?") for r in live)
        if st.get("recall") is not None:
            base += f" · {self.recall_status()}"
        if st.get("recalled"):
            base += " · last holder was recalled"
        return base


# ── election policies: the economy dials a holder moves ─────────────
# Policies live on closed elections (one record per office held).
# These readers scan the group's stored elections and answer what
# is live right now — the engine and the shop call them at settle
# time, so a policy enacted in chat really does move payouts.

def policies_for_group(store: AsyncGameStore, group_id: str,
                       now: float | None = None) -> list[dict[str, Any]]:
    """Every live policy in this group, across all offices held."""
    now = time.time() if now is None else float(now)
    live: list[dict[str, Any]] = []
    try:
        games = store.load_all(group_id)
    except Exception:  # noqa: BLE001 - no store, no policies
        return []
    for game in games:
        if game.game != "election" or game.phase != "closed":
            continue
        holder = game.state.get("holder")
        if not holder:
            continue
        for rec in game.state.get("policies") or []:
            ends = rec.get("ends_ts")
            if ends is not None and now >= float(ends):
                continue
            live.append({**dict(rec), "holder": holder,
                         "office": str(game.state.get("office") or ""),
                         "group_id": str(group_id)})
    return live


def policy_multiplier(store: AsyncGameStore, group_id: str, kind: str,
                      now: float | None = None) -> float:
    """The live multiplier for one economy dial (``xp`` / ``coins`` /
    ``quest``). Policies of the same kind do not stack — the best
    live one wins, so two mayors cannot quadruple XP."""
    kind = (kind or "").strip().lower()
    best = 1.0
    for rec in policies_for_group(store, group_id, now=now):
        spec = POLICIES.get(str(rec.get("slug") or ""), {})
        if str(spec.get("kind") or "") != kind:
            continue
        best = max(best, float(spec.get("mult") or 1.0))
    return best


def policy_shop_discount_pct(store: AsyncGameStore, group_id: str,
                             now: float | None = None) -> float:
    """The live shop discount percent (best live ``shop_sale``)."""
    best = 0.0
    for rec in policies_for_group(store, group_id, now=now):
        spec = POLICIES.get(str(rec.get("slug") or ""), {})
        if str(spec.get("kind") or "") != "shop":
            continue
        best = max(best, float(spec.get("pct") or 0))
    return best


def bounty_active(store: AsyncGameStore, group_id: str,
                  now: float | None = None) -> bool:
    """Is a bounty policy live in this group right now?"""
    return any(str(POLICIES.get(str(rec.get("slug") or ""), {}).get(
        "kind") or "") == "bounty"
        for rec in policies_for_group(store, group_id, now=now))


#: Coins a live bounty pays on an arena/duel win
#: (``NM_GAMES_BOUNTY_BONUS``; 0 = the bounty pays nothing).
#: Registered so the cap census sees it; read live so the knob
#: stays live. The settle used to hardcode 25 here — the amount
#: now comes from the live policy through :func:`bounty_bonus`.
_BOUNTY_BONUS_CAP = register_cap(
    "NM_GAMES_BOUNTY_BONUS", 25, area="games",
    what="coins a live bounty policy pays on an arena/duel win "
         "(0 = the bounty pays nothing)")


def bounty_bonus_amount() -> int:
    """Live bounty payout; 0 = the bounty pays nothing."""
    try:
        return max(0, int(cap_value("NM_GAMES_BOUNTY_BONUS", 25)
                          or 0))
    except Exception:  # noqa: BLE001 - a bad knob never breaks the game
        return 25


def bounty_bonus(store: AsyncGameStore, group_id: str,
                 now: float | None = None) -> int:
    """The bounty payout live in this group right now: the
    configured bonus when a bounty policy is active, else 0."""
    if not bounty_active(store, group_id, now=now):
        return 0
    return bounty_bonus_amount()


def policy_multipliers_for_chat(context: Any, chat_key: str,
                                now: float | None = None
                                ) -> dict[str, Any]:
    """The live policy dials for one chat, fail-soft to no-ops.

    Only resolves the async store when the context names a
    community dir — in a bare test context there is no store to
    read, and the default root must not be created as a side
    effect of a game finish.
    """
    out = {"xp": 1.0, "coins": 1.0, "quest": 1.0,
           "shop_sale": 0.0, "bounty": False, "bounty_bonus": 0}
    try:
        settings = getattr(context, "settings", None)
        base = getattr(settings, "community_dir", None)
        if not base:
            return out
        store = async_store(context)
        now = time.time() if now is None else float(now)
        out["xp"] = policy_multiplier(store, chat_key, "xp", now=now)
        out["coins"] = policy_multiplier(store, chat_key, "coins", now=now)
        out["quest"] = policy_multiplier(store, chat_key, "quest", now=now)
        out["shop_sale"] = policy_shop_discount_pct(store, chat_key, now=now)
        out["bounty"] = bounty_active(store, chat_key, now=now)
        out["bounty_bonus"] = bounty_bonus(store, chat_key, now=now)
    except Exception:  # noqa: BLE001 - policies never sink a finish
        return {"xp": 1.0, "coins": 1.0, "quest": 1.0,
                "shop_sale": 0.0, "bounty": False, "bounty_bonus": 0}
    return out


# ── async-game command wiring ───────────────────────────────────────────────
# The three games above had no production caller at all — only tests
# constructed them. These helpers are the command path: one active
# game per kind per group, rehydrated from the store on every
# command, saved back after every move, settled into the season
# board when it ends.

#: Terminal phases per async game (a game in one of these is done —
#: a new start opens a fresh one instead of resuming it).
ASYNC_TERMINAL = {"murder_mystery": ("solved",),
                  "scavenger_hunt": ("finished",),
                  "election": ("closed",)}

#: Season points for winning an async group game.
ASYNC_WIN_POINTS = 25
ELECTION_WIN_POINTS = 15

_ASYNC_CLASSES = {"murder_mystery": MurderMysteryGame,
                  "scavenger_hunt": ScavengerHuntGame,
                  "election": ElectionGame}


def async_store(context: Any = None,
                root: Path | str | None = None) -> AsyncGameStore:
    """The async-game store at the community root (same resolution
    as the season store), or an explicit root for tests.
    ``$NM_ASYNC_GAMES_DIR`` wins, then the context's
    ``community_dir``, then the module default."""
    if root is not None:
        return AsyncGameStore(root)
    override = _env_override("NM_ASYNC_GAMES_DIR")
    if override is not None:
        return AsyncGameStore(override)
    settings = getattr(context, "settings", None)
    base = getattr(settings, "community_dir", None)
    if base:
        return AsyncGameStore(Path(base) / "async_games")
    return AsyncGameStore()


def active_async_game(store: AsyncGameStore, group_id: str,
                      game: str) -> AsyncGameState | None:
    """The group's latest non-terminal game of this kind, or None.
    Terminal games stay in the file as history — a new start never
    resumes one."""
    terminal = ASYNC_TERMINAL.get(game, ())
    live = [g for g in store.load_all(group_id)
            if g.game == game and g.phase not in terminal]
    if not live:
        return None
    return max(live, key=lambda g: g.updated_ts)


def latest_async_game(store: AsyncGameStore, group_id: str,
                      game: str) -> AsyncGameState | None:
    """The group's latest game of this kind in ANY phase, terminal
    included — the history the holder verbs (policy / recall / term)
    act on, since the election that seated a holder is closed."""
    games = [g for g in store.load_all(group_id) if g.game == game]
    if not games:
        return None
    return max(games, key=lambda g: g.updated_ts)


def rehydrate_async_game(state: AsyncGameState) -> Any:
    """The game object wrapping a stored state (no re-roll of the
    culprit, no reset of finds or votes)."""
    cls = _ASYNC_CLASSES[state.game]
    return cls.from_state(state)


def save_async_game(store: AsyncGameStore, game: Any) -> None:
    """Persist a game object's state after a move."""
    store.save(game.state)


def async_settle_results(game: Any) -> list[tuple[str, str, int, bool]]:
    """Season-board results for a finished async game — the winner
    only, in ``(name, member_id, points, won)`` shape. An unfinished
    game settles nothing. The member id comes from the game's own
    ``members`` map (whoever joined or acted in the game), so a
    pure async-game winner — no engine-game history at all — still
    settles with a payable identity. A winner the game never saw
    act settles with an empty id: the caller must say so loudly
    (see the command path's settle), never silently record it as
    an unpaid prize."""
    state = game.state
    members = dict(getattr(state, "members", None) or {})
    if state.game == "murder_mystery" and state.phase == "solved":
        solved_by = str(state.state.get("solved_by") or "")
        if solved_by:
            return [(solved_by, members.get(solved_by, ""),
                     ASYNC_WIN_POINTS, True)]
    if state.game == "scavenger_hunt" and state.phase == "finished":
        first = str(state.state.get("first_finish") or "")
        if first:
            return [(first, members.get(first, ""),
                     ASYNC_WIN_POINTS, True)]
    if state.game == "election" and state.phase == "closed":
        winner = str(state.state.get("winner") or "")
        if winner:
            return [(winner, members.get(winner, ""),
                     ELECTION_WIN_POINTS, True)]
    return []


# ───────────────────────── trivia from group material ───────────────────────

@dataclass
class TriviaQuestion:
    kind: str                     # guess_who | wisdom | book
    question: str
    options: list[str]
    answer: str
    source: str = ""              # the original message id / ref, if any

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def check(self, choice: str) -> bool:
        return choice.strip() == self.answer


def build_trivia(messages: list[dict[str, Any]], *, seed: int = 0,
                 max_questions: int = 5) -> list[TriviaQuestion]:
    """Build trivia from injected group messages.

    ``messages`` are dicts with ``author`` / ``text`` and optional
    ``kind`` (``wisdom`` / ``book`` / anything) and ``id``. Deterministic
    given ``(messages, seed)``. Messages with < 3 distinct authors yield
    no guess-who questions (not enough options to be fair).
    """
    rng = random.Random(seed)
    usable = [m for m in messages
              if str(m.get("text", "")).strip() and str(m.get("author", "")).strip()]
    if not usable:
        return []
    questions: list[TriviaQuestion] = []
    authors = sorted({str(m["author"]) for m in usable})
    # Guess-who: quote a message, guess the author.
    if len(authors) >= 3:
        pool = list(usable)
        rng.shuffle(pool)
        for msg in pool:
            if len(questions) >= max_questions:
                break
            others = [a for a in authors if a != msg["author"]]
            rng.shuffle(others)
            options = sorted([msg["author"], *others[:3]])
            questions.append(TriviaQuestion(
                kind="guess_who",
                question=f"Who said this? “{msg['text'][:140]}”",
                options=options, answer=str(msg["author"]),
                source=str(msg.get("id", ""))))
    # Wisdom / book: quote a tagged message, guess its theme.
    tagged = [m for m in usable if str(m.get("kind", "")) in ("wisdom", "book")]
    rng.shuffle(tagged)
    for msg in tagged:
        if len(questions) >= max_questions + 2:
            break
        kind = str(msg["kind"])
        questions.append(TriviaQuestion(
            kind=kind,
            question=(f"From the group's {kind} collection — who shared this? "
                      f"“{msg['text'][:140]}”"),
            options=sorted(authors), answer=str(msg["author"]),
            source=str(msg.get("id", ""))))
    return questions[: max_questions + 2]
