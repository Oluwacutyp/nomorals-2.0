"""Seasonal leagues: math league + film league.

Slice 40 fills the two league gaps the census left open:

* **Math league** — Math Class already generates endless problems by
  tier and topic (``math_class``), runs duels and a leaderboard, but
  had no league: no fixtures, no standings table, no season. A math
  league is a quarterly season (the same quarter cadence as the group
  seasons in ``tournaments_seasons``) of round-robin fixtures. Each
  fixture is a head-to-head set drawn from a **per-topic question
  bank** — a deterministic stream of generated problems for one
  ``(tier, topic)`` pair, never repeated inside the bank — and both
  players answer the *same* problems, so a fixture is fair. Wins pay
  3 / draws 1 on a ``SeasonLeaderboard``; the season closes through
  ``SeasonPrize`` with an injected ledger, exactly like the group
  seasons.

* **Film league** — the film coach (``film.py``) was solo: upload a
  VOD, get mistakes + highlights. A film league makes it social:
  weekly rounds inside a quarterly season, members submit clips,
  the group votes, and the week's winner is the most-voted clip,
  tie-broken by *improvement* (fewer mistakes / more highlights
  than the player's previous submitted breakdown — a first week is a
  baseline, never an improvement). Weekly winners take 3 points on
  the same ``SeasonLeaderboard`` shape; prizes pay through the same
  ``SeasonPrize`` ledger.

Both leagues persist to JSON per group (``LeagueStore``, modelled on
``SeasonStore``) and roll over lazily when the quarter changes: the
old season is archived with its board, a fresh one opens. No hard
caps: bank size, rounds, weeks and prize tables are all configurable
with unlimited / open-ended defaults where a cap would bite.
"""

from __future__ import annotations

import json
import random
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..core.limits import register_cap
from ..core.logging_setup import get_logger
from .math_class import (
    _GENERATORS,
    TIER_TOPICS,
    TIERS,
    Problem,
    check_answer,
)
from .store_home import (
    env_override as _env_override,
)
from .store_home import (
    legacy_store_dir as _legacy_store_dir,
)
from .store_home import (
    resolve_store_dir as _resolve_store_dir,
)
from .tournaments import round_robin_schedule
from .tournaments_seasons import (
    SeasonLeaderboard,
    SeasonPrize,
    season_id_for,
)

_log = get_logger(__name__)

__all__ = [
    "QuestionBank", "LeagueStore", "league_store", "leagues_root",
    "MathLeague", "FilmLeague",
    "load_math_league", "save_math_league",
    "load_film_league", "save_film_league",
    "MATH_LEAGUE_POINTS", "FILM_LEAGUE_POINTS",
    "MATH_PRIZE_TABLE", "FILM_PRIZE_TABLE",
]

#: Fixture points: win / draw (a loss is 0) — the tournament's
#: own WIN_PTS/DRAW_PTS, reused so a league table reads like a
#: tournament table.
MATH_LEAGUE_POINTS = (3, 1)
FILM_LEAGUE_POINTS = (3, 1)

#: Default season prize tables (coins) — configurable per league;
#: the SeasonPrize default ({1: 500, 2: 250, 3: 100}) is the
#: fallback when a league carries no table of its own.
MATH_PRIZE_TABLE = {1: 500, 2: 250, 3: 100}
FILM_PRIZE_TABLE = {1: 500, 2: 250, 3: 100}

#: ``NM_MATH_LEAGUE_BANK_SIZE``; 0 = unlimited (the bank draws on
#: demand forever — a bank that runs dry mid-season would strand a
#: fixture). A positive value pre-generates that many problems per
#: topic when a league opens; draws past it keep generating.
_BANK_SIZE = register_cap(
    "NM_MATH_LEAGUE_BANK_SIZE", 0, area="games",
    what="problems pre-generated per math-league topic bank (0 = unlimited)")

#: ``NM_MATH_LEAGUE_SET_SIZE``; problems per fixture.
_SET_SIZE = register_cap(
    "NM_MATH_LEAGUE_SET_SIZE", 5, area="games",
    what="problems per math-league fixture")

#: ``NM_FILM_LEAGUE_WEEKS``; weekly rounds per film season, 0 = the
#: season never auto-closes (the group closes it by hand).
_FILM_WEEKS = register_cap(
    "NM_FILM_LEAGUE_WEEKS", 4, area="games",
    what="weekly rounds per film-league season (0 = never auto-closes)")


# ── per-topic question bank ─────────────────────────────────────────────────

class QuestionBank:
    """A deterministic bank of generated problems for one (tier, topic).

    Problems come from the same generators Math Class uses
    (``math_class._GENERATORS``), so a bank problem is a real class
    problem with a verified answer and a worked solution — never a
    hand-written list that runs dry. The stream is seeded, so the
    same bank draws the same problems in the same order; a question
    is never served twice from one bank (dedupe by question hash,
    the seed advances on collision). ``draw`` generates on demand,
    so the bank is effectively endless — ``build`` pre-generates
    ``n`` for a league that wants its sets fixed up front.
    """

    def __init__(self, tier: str, topic: str, seed: int = 0) -> None:
        tier = tier.strip().lower()
        if tier not in TIERS:
            tier = "medium"
        if topic not in TIER_TOPICS[tier]:
            topic = TIER_TOPICS[tier][0]
        self.tier = tier
        self.topic = topic
        self.seed = int(seed)
        self._next = 0
        self._seen: set[str] = set()
        self.problems: list[Problem] = []

    def _generate_one(self) -> Problem:
        gen = _GENERATORS[(self.tier, self.topic)]
        for _ in range(200):
            rng = random.Random(self.seed + self._next)
            self._next += 1
            question, ans, ans_text, sol, steps, tol = gen(rng)
            h = question.strip().lower()
            if h in self._seen:
                continue
            self._seen.add(h)
            return Problem(
                problem_id=f"bank_{self.tier}_{self.topic}_{self._next}",
                seed=self.seed + self._next, tier=self.tier,
                topic=self.topic, format="league", question=question,
                answer_value=ans, answer_text=ans_text, solution=sol,
                solution_steps=steps, tolerance=tol,
                time_limit_s=60, created_at=time.time())
        # The space is exhausted (a tiny topic): serve the last draw
        # rather than looping forever.
        rng = random.Random(self.seed + self._next)
        question, ans, ans_text, sol, steps, tol = gen(rng)
        return Problem(
            problem_id=f"bank_{self.tier}_{self.topic}_{self._next}",
            seed=self.seed + self._next, tier=self.tier,
            topic=self.topic, format="league", question=question,
            answer_value=ans, answer_text=ans_text, solution=sol,
            solution_steps=steps, tolerance=tol,
            time_limit_s=60, created_at=time.time())

    def draw(self, n: int) -> list[Problem]:
        """``n`` fresh problems, never repeating one already drawn."""
        out: list[Problem] = []
        while len(out) < max(0, int(n)):
            p = self._generate_one()
            self.problems.append(p)
            out.append(p)
        return out

    def build(self, n: int) -> list[Problem]:
        """Pre-generate ``n`` problems (``n <= 0`` draws nothing —
        the bank stays lazy and unlimited)."""
        if n <= 0:
            return []
        return self.draw(n)


# ── persistence ─────────────────────────────────────────────────────────────

def _leagues_default_root() -> Path:
    """The module default: ``$NM_LEAGUES_DIR``, else a per-process
    temp dir under pytest, else ``$NM_HOME/games/leagues`` — see
    ``nomorals/games/store_home.py``. Never the repo tree
    (slice 56)."""
    return _resolve_store_dir("NM_LEAGUES_DIR", "leagues")


def _legacy_leagues_root() -> Path:
    """The pre-slice-56 location under the repo tree. Read-only
    legacy — loads still read it, nothing is ever written there."""
    return _legacy_store_dir("leagues")


def leagues_root(context: Any = None) -> Path:
    """The league store root: ``$NM_LEAGUES_DIR`` first, then the
    community dir's ``leagues`` folder when the runtime context
    carries one, else the module default — the same resolution
    the season store uses."""
    override = _env_override("NM_LEAGUES_DIR")
    if override is not None:
        return override
    settings = getattr(context, "settings", None)
    root = getattr(settings, "community_dir", None)
    if root:
        return Path(root) / "leagues"
    return _leagues_default_root()


class LeagueStore:
    """JSON persistence for group leagues, one file per group.

    The file holds the active ``math`` and ``film`` leagues plus an
    ``archive`` of closed seasons (each with its board), so a season
    that rolled over is still inspectable.
    """

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root is not None else _leagues_default_root()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, group_id: str) -> Path:
        safe = group_id.replace("/", "_").replace("\\", "_").strip() or "group"
        return self.root / f"{safe}.json"

    def _legacy_path(self, group_id: str) -> Path:
        safe = group_id.replace("/", "_").replace("\\", "_").strip() or "group"
        return _legacy_leagues_root() / f"{safe}.json"

    def load(self, group_id: str) -> dict[str, Any]:
        """Load a group's leagues: the live store first, the legacy
        repo-tree file when the live store has no file for it yet."""
        path = self._path(group_id)
        if not path.exists():
            legacy = self._legacy_path(group_id)
            if legacy.exists():
                path = legacy
        if not path.exists():
            return {"group_id": group_id, "math": None, "film": None,
                    "archive": []}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            _log.warning("leagues: bad file %s: %s", path.name, exc)
            return {"group_id": group_id, "math": None, "film": None,
                    "archive": []}
        data.setdefault("group_id", group_id)
        data.setdefault("math", None)
        data.setdefault("film", None)
        data.setdefault("archive", [])
        return data

    def save(self, group_id: str, data: dict[str, Any]) -> None:
        path = self._path(group_id)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        tmp.replace(path)
        # First save of a legacy league migrates it: the live file
        # now holds the whole record, so the repo-tree copy can go.
        legacy = self._legacy_path(group_id)
        if legacy != path:
            legacy.unlink(missing_ok=True)


def league_store(context: Any = None,
                 root: Path | str | None = None) -> LeagueStore:
    if root is not None:
        return LeagueStore(root)
    return LeagueStore(leagues_root(context))


def _rollover_league(data: dict[str, Any], kind: str, group_id: str,
                     now: float) -> bool:
    """Archive a stale league of ``kind`` and open the current
    quarter's. Returns True when a league with results was closed.

    Only the quarter boundary rolls a league over: a *finished*
    league in the current quarter stays loadable (standings and
    ``close`` still need it) until the quarter actually changes.
    """
    cur_id = season_id_for(now)
    league = data.get(kind)
    if not league:
        return False
    if league.get("season_id") == cur_id:
        return False
    closed = False
    board = (league.get("board") or {}).get("points")
    if board:
        archived = dict(league)
        archived["status"] = "closed"
        data.setdefault("archive", []).append(
            {"kind": kind, "league": archived})
        closed = True
    data[kind] = None
    return closed


def load_math_league(store: LeagueStore, group_id: str, *,
                     now: float | None = None) -> "MathLeague | None":
    now = now if now is not None else time.time()
    data = store.load(group_id)
    if _rollover_league(data, "math", group_id, now):
        store.save(group_id, data)
    raw = data.get("math")
    if not raw:
        return None
    return MathLeague.from_dict(raw)


def save_math_league(store: LeagueStore, league: "MathLeague") -> None:
    data = store.load(league.group_id)
    data["math"] = league.to_dict()
    store.save(league.group_id, data)


def load_film_league(store: LeagueStore, group_id: str, *,
                     now: float | None = None) -> "FilmLeague | None":
    now = now if now is not None else time.time()
    data = store.load(group_id)
    if _rollover_league(data, "film", group_id, now):
        store.save(group_id, data)
    raw = data.get("film")
    if not raw:
        return None
    return FilmLeague.from_dict(raw)


def save_film_league(store: LeagueStore, league: "FilmLeague") -> None:
    data = store.load(league.group_id)
    data["film"] = league.to_dict()
    store.save(league.group_id, data)


# ── math league ─────────────────────────────────────────────────────────────

def _new_league_id(kind: str) -> str:
    return f"{kind}-{int(time.time())}-{random.randint(100, 999)}"


@dataclass
class MathLeague:
    """A quarterly math league for one group.

    Players sign up, fixtures are a round-robin schedule (the
    tournament's own ``round_robin_schedule``), and each round plays
    one topic: the round's topic rotates through the tier's syllabus.
    Both players in a fixture answer the *same* bank-drawn problems;
    the fixture settles when both have submitted (or by forfeit when
    the caller forces it with only one side in). Points and prizes
    ride the season machinery — ``SeasonLeaderboard`` for the table,
    ``SeasonPrize`` for the close.
    """

    id: str
    group_id: str
    tier: str = "medium"
    season_id: str = ""
    status: str = "signup"              # signup | playing | finished
    players: list[str] = field(default_factory=list)
    members: dict[str, str] = field(default_factory=dict)
    current_round: int = 0
    fixtures: list[dict[str, Any]] = field(default_factory=list)
    board: dict[str, Any] = field(default_factory=dict)
    topic_stats: dict[str, dict[str, dict[str, int]]] = field(default_factory=dict)
    prize_table: dict[int, int] = field(default_factory=lambda: dict(MATH_PRIZE_TABLE))
    set_size: int = 0                   # 0 = the _SET_SIZE cap knob
    created_at: float = 0.0

    def __post_init__(self) -> None:
        if not self.season_id:
            self.season_id = season_id_for(self.created_at or time.time())
        if not self.board:
            self.board = SeasonLeaderboard(
                season_id=self.season_id,
                group_id=self.group_id).to_dict()

    # -- serialisation ---------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "MathLeague":
        board = d.get("board") or {}
        return cls(
            id=str(d.get("id", "")),
            group_id=str(d.get("group_id", "")),
            tier=str(d.get("tier", "medium")),
            season_id=str(d.get("season_id", "")),
            status=str(d.get("status", "signup")),
            players=list(d.get("players", [])),
            members={str(k): str(v) for k, v in (d.get("members") or {}).items()},
            current_round=int(d.get("current_round", 0)),
            fixtures=list(d.get("fixtures", [])),
            board=board,
            topic_stats={str(k): {str(t): dict(v)
                                  for t, v in (val or {}).items()}
                         for k, val in (d.get("topic_stats") or {}).items()},
            prize_table={int(k): int(v)
                         for k, v in (d.get("prize_table") or MATH_PRIZE_TABLE).items()},
            set_size=int(d.get("set_size", 0)),
            created_at=float(d.get("created_at", 0)))

    # -- helpers ---------------------------------------------------------
    def _board_obj(self) -> SeasonLeaderboard:
        return SeasonLeaderboard.from_dict(self.board)

    def _save_board(self, board: SeasonLeaderboard) -> None:
        self.board = board.to_dict()

    def _topics(self) -> tuple[str, ...]:
        return TIER_TOPICS.get(self.tier, TIER_TOPICS["medium"])

    def _topic_for_round(self, rnd: int) -> str:
        topics = self._topics()
        return topics[(rnd - 1) % len(topics)]

    def _set_size(self) -> int:
        return self.set_size if self.set_size > 0 else _SET_SIZE

    def _bank(self, topic: str, seed: int) -> QuestionBank:
        return QuestionBank(self.tier, topic, seed=seed)

    # -- signup / begin --------------------------------------------------
    def join(self, name: str, member_id: str = "") -> tuple[bool, str]:
        if self.status != "signup":
            return False, f"signups are closed — this league is {self.status}"
        if name in self.players:
            return False, f"{name} is already in"
        self.players.append(name)
        if member_id:
            self.members[name] = member_id
        return True, (f"➕ {name} joined the {self.tier} math league "
                      f"({len(self.players)} in)")

    def begin(self) -> tuple[bool, str]:
        if self.status != "signup":
            return False, f"already {self.status}"
        if len(self.players) < 2:
            return False, "need at least 2 players — more to join first"
        schedule = round_robin_schedule(self.players)
        self.status = "playing"
        self.current_round = 1
        self._draw_round(1, schedule)
        return True, self.fixtures_text()

    def _draw_round(self, rnd: int, schedule: list | None = None) -> None:
        """Draw the shared problem sets for one round's fixtures."""
        if schedule is None:
            schedule = round_robin_schedule(self.players)
        if rnd < 1 or rnd > len(schedule):
            return
        topic = self._topic_for_round(rnd)
        # Stable seed: the builtin hash() is salted per process, so a
        # fixture's problems would differ on every boot. SHA keeps
        # the bank stream reproducible for one league + round.
        import hashlib
        seed = int(hashlib.sha256(
            f"{self.id}:{rnd}".encode()).hexdigest()[:12], 16)
        bank = self._bank(topic, seed=seed)
        if _BANK_SIZE > 0:
            bank.build(_BANK_SIZE)
        for a, b in schedule[rnd - 1]:
            if b is None:
                continue  # bye — no fixture, no problems
            # Server-side record: asdict (all fields, answers
            # included) — never rendered to players; fixtures_text
            # shows questions only. to_dict() is the public view
            # and drops the answers, which would ungradeable.
            problems = [asdict(p) for p in bank.draw(self._set_size())]
            self.fixtures.append({
                "id": f"{self.id}-r{rnd}-{a}-vs-{b}",
                "round": rnd, "a": a, "b": b, "topic": topic,
                "problems": problems, "answers": {},
                "scores": {}, "winner": None, "settled": False,
            })

    # -- play ------------------------------------------------------------
    def round_fixtures(self, rnd: int | None = None) -> list[dict[str, Any]]:
        rnd = rnd if rnd is not None else self.current_round
        return [f for f in self.fixtures if f.get("round") == rnd]

    def fixture(self, fixture_id: str) -> dict[str, Any] | None:
        for f in self.fixtures:
            if f.get("id") == fixture_id:
                return f
        return None

    def fixtures_text(self, rnd: int | None = None) -> str:
        rnd = rnd if rnd is not None else self.current_round
        lines = [f"🧮 **math league** — {self.tier} · season {self.season_id} "
                 f"· round {rnd}"]
        if self.status == "signup":
            lines.append(f"signups open ({len(self.players)} in)")
            return "\n".join(lines)
        for f in self.round_fixtures(rnd):
            topic = f.get("topic", "")
            state = "✅ settled" if f.get("settled") else "⏳ open"
            lines.append(f"  • {f['a']} vs {f['b']} — {topic} "
                         f"({len(f.get('problems') or [])} problems) {state}")
            if not f.get("settled"):
                for i, p in enumerate(f.get("problems") or [], 1):
                    lines.append(f"      {i}. {p.get('question', '')}")
        return "\n".join(lines)

    def submit(self, fixture_id: str, player: str,
               answers: list[Any]) -> tuple[bool, str]:
        """Grade one player's answers for a fixture.

        ``answers`` are in problem order (the order
        :meth:`fixtures_text` shows them). One submission per player
        per fixture — a second one is refused, never silently
        overwritten.
        """
        if self.status != "playing":
            return False, f"this league is {self.status}"
        f = self.fixture(fixture_id)
        if f is None:
            return False, f"no fixture {fixture_id!r}"
        if f.get("settled"):
            return False, "that fixture is already settled"
        if player not in (f.get("a"), f.get("b")):
            return False, f"{player} isn't playing this fixture"
        if player in (f.get("answers") or {}):
            return False, f"{player} already submitted for this fixture"
        problems = f.get("problems") or []
        if len(answers) != len(problems):
            return False, (f"need {len(problems)} answers "
                           f"(one per problem), got {len(answers)}")
        correct = 0
        for raw, pdata in zip(answers, problems):
            prob = Problem(**{k: v for k, v in pdata.items()
                              if k in Problem.__dataclass_fields__})
            if check_answer(prob, raw):
                correct += 1
        f.setdefault("answers", {})[player] = [str(a) for a in answers]
        f.setdefault("scores", {})[player] = correct
        return True, (f"✅ {player}: {correct}/{len(problems)} correct "
                      f"in {f['a']} vs {f['b']} ({f.get('topic')})")

    def settle_fixture(self, fixture_id: str, *,
                       force: bool = False) -> tuple[bool, list[str]]:
        """Settle a fixture: both sides in, or ``force`` with one
        side in (the absent side forfeits). Updates the board and
        the per-topic stats; advances the round when every fixture
        in it is settled, and finishes the season after the last
        round."""
        f = self.fixture(fixture_id)
        if f is None:
            return False, [f"no fixture {fixture_id!r}"]
        if f.get("settled"):
            return False, ["that fixture is already settled"]
        scores = f.get("scores") or {}
        a, b = f.get("a"), f.get("b")
        if len(scores) < 2 and not force:
            missing = [p for p in (a, b) if p not in scores]
            return False, [f"waiting on {', '.join(missing)} — "
                           f"settle with force to forfeit them"]
        win_pts, draw_pts = MATH_LEAGUE_POINTS
        board = self._board_obj()
        sa, sb = scores.get(a, 0), scores.get(b, 0)
        if sa > sb:
            winner, loser = a, b
            board.add_result(a, win_pts, game="math_league", won=True)
            board.add_result(b, 0, game="math_league", won=False)
            outcome = f"🏅 {a} beats {b} {sa}–{sb}"
        elif sb > sa:
            winner, loser = b, a
            board.add_result(b, win_pts, game="math_league", won=True)
            board.add_result(a, 0, game="math_league", won=False)
            outcome = f"🏅 {b} beats {a} {sb}–{sa}"
        else:
            winner, loser = None, None
            board.add_result(a, draw_pts, game="math_league", won=False)
            board.add_result(b, draw_pts, game="math_league", won=False)
            outcome = f"🤝 {a} draws {b} {sa}–{sb}"
        f["winner"] = winner
        f["settled"] = True
        self._save_board(board)
        topic = f.get("topic", "")
        for p, won in ((a, winner == a), (b, winner == b)):
            stats = self.topic_stats.setdefault(p, {}).setdefault(
                topic, {"played": 0, "won": 0})
            stats["played"] += 1
            if won:
                stats["won"] += 1
        msgs = [outcome + f" ({topic})"]
        rnd = int(f.get("round") or self.current_round)
        if all(g.get("settled") for g in self.round_fixtures(rnd)):
            schedule = round_robin_schedule(self.players)
            if rnd >= len(schedule):
                self.status = "finished"
                msgs.append(f"🏁 season {self.season_id} complete — "
                            f"see /math league standings for the table")
            else:
                self.current_round = rnd + 1
                self._draw_round(self.current_round, schedule)
                msgs.append(f"📯 round {self.current_round} — "
                            f"topic: {self._topic_for_round(self.current_round)}")
        return True, msgs

    # -- standings / close ----------------------------------------------
    def standings_text(self) -> str:
        board = self._board_obj()
        lines = [f"🧮 **math league** — {self.tier} · season "
                 f"{self.season_id} · {self.status}"]
        lines.append(board.render())
        if self.topic_stats:
            lines.append("per-topic wins:")
            for p in sorted(self.topic_stats):
                bits = ", ".join(
                    f"{t} {s['won']}/{s['played']}"
                    for t, s in sorted(self.topic_stats[p].items()))
                lines.append(f"  • {p}: {bits}")
        return "\n".join(lines)

    def season_results(self) -> list[tuple[str, str, int, bool]]:
        """Season-board rows for the group season: the league
        champion (and runner-up) fold into the group's season
        board, so a league win counts beyond the league."""
        board = self._board_obj()
        rows = board.standings()
        if not rows:
            return []
        out = []
        for i, row in enumerate(rows[:2]):
            out.append((row["player"],
                        self.members.get(row["player"], ""),
                        row["points"], i == 0))
        return out

    def close(self, ledger: Callable[[str, int, str], bool] | None = None
              ) -> list[dict[str, Any]]:
        """Pay the season prizes through the injected ledger and
        mark the league finished. No ledger → dry run (reports
        what would be paid, pays nothing)."""
        board = self._board_obj()
        prize = SeasonPrize(season_id=self.season_id,
                            prize_table=dict(self.prize_table))
        payouts = prize.distribute(board, ledger)
        self.status = "finished"
        return payouts


def new_math_league(group_id: str, tier: str = "medium", *,
                    prize_table: dict[int, int] | None = None,
                    set_size: int = 0) -> MathLeague:
    tier = tier.strip().lower()
    if tier not in TIERS:
        tier = "medium"
    return MathLeague(
        id=_new_league_id("math"), group_id=group_id, tier=tier,
        season_id=season_id_for(), status="signup",
        prize_table=dict(prize_table) if prize_table else dict(MATH_PRIZE_TABLE),
        set_size=set_size, created_at=time.time())


# ── film league ─────────────────────────────────────────────────────────────

@dataclass
class FilmLeague:
    """A weekly film league for one group.

    Each week members submit one clip (a video reference + the game
    it is from, plus an optional ``analyze_vod`` breakdown: mistake
    and highlight counts). The group votes — one vote per member per
    week, never for your own clip. The week's winner is the
    most-voted clip, tie-broken by improvement over the player's
    previous breakdown, then by name. Weekly winners take 3 points
    on a ``SeasonLeaderboard``; the season closes after
    ``weeks`` rounds (0 = never auto-closes) through ``SeasonPrize``.
    """

    id: str
    group_id: str
    season_id: str = ""
    status: str = "open"                # open | finished
    week: int = 1
    weeks: int = 0                      # 0 = never auto-closes
    players: list[str] = field(default_factory=list)
    members: dict[str, str] = field(default_factory=dict)
    entries: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    weekly_winners: dict[str, str] = field(default_factory=dict)
    last_breakdown: dict[str, dict[str, int]] = field(default_factory=dict)
    board: dict[str, Any] = field(default_factory=dict)
    prize_table: dict[int, int] = field(default_factory=lambda: dict(FILM_PRIZE_TABLE))
    created_at: float = 0.0

    def __post_init__(self) -> None:
        if not self.season_id:
            self.season_id = season_id_for(self.created_at or time.time())
        if not self.weeks:
            self.weeks = _FILM_WEEKS
        if not self.board:
            self.board = SeasonLeaderboard(
                season_id=self.season_id,
                group_id=self.group_id).to_dict()

    # -- serialisation ---------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "FilmLeague":
        return cls(
            id=str(d.get("id", "")),
            group_id=str(d.get("group_id", "")),
            season_id=str(d.get("season_id", "")),
            status=str(d.get("status", "open")),
            week=int(d.get("week", 1)),
            weeks=int(d.get("weeks", 0)),
            players=list(d.get("players", [])),
            members={str(k): str(v) for k, v in (d.get("members") or {}).items()},
            entries={str(w): {str(p): dict(e)
                              for p, e in (ents or {}).items()}
                     for w, ents in (d.get("entries") or {}).items()},
            weekly_winners={str(k): str(v)
                            for k, v in (d.get("weekly_winners") or {}).items()},
            last_breakdown={str(k): dict(v)
                            for k, v in (d.get("last_breakdown") or {}).items()},
            board=d.get("board") or {},
            prize_table={int(k): int(v)
                         for k, v in (d.get("prize_table") or FILM_PRIZE_TABLE).items()},
            created_at=float(d.get("created_at", 0)))

    # -- helpers ---------------------------------------------------------
    def _board_obj(self) -> SeasonLeaderboard:
        return SeasonLeaderboard.from_dict(self.board)

    def _save_board(self, board: SeasonLeaderboard) -> None:
        self.board = board.to_dict()

    def _week_entries(self, week: int | None = None) -> dict[str, dict[str, Any]]:
        return self.entries.setdefault(str(week if week is not None else self.week), {})

    def improvement(self, player: str, mistakes: int | None,
                    highlights: int | None) -> int:
        """Improvement over the player's previous breakdown:
        fewer mistakes + more highlights. No previous breakdown
        (first week) is a baseline: 0, never a free boost. No
        breakdown on this entry: 0 as well — votes decide alone."""
        prev = self.last_breakdown.get(player)
        if prev is None or mistakes is None or highlights is None:
            return 0
        return ((prev.get("mistakes", 0) - int(mistakes))
                + (int(highlights) - prev.get("highlights", 0)))

    # -- play ------------------------------------------------------------
    def submit_clip(self, player: str, clip_ref: str, game: str, *,
                    mistakes: int | None = None,
                    highlights: int | None = None,
                    member_id: str = "") -> tuple[bool, str]:
        if self.status != "open":
            return False, f"this film league is {self.status}"
        clip_ref = (clip_ref or "").strip()
        if not clip_ref:
            return False, "a clip needs a reference — a video id, link or file name"
        week = self._week_entries()
        if player in week:
            return False, f"{player} already submitted a clip this week"
        if player not in self.players:
            self.players.append(player)
        if member_id:
            self.members[player] = member_id
        week[player] = {
            "clip_ref": clip_ref, "game": (game or "sport").strip().lower(),
            "mistakes": mistakes, "highlights": highlights,
            "improvement": self.improvement(player, mistakes, highlights),
            "votes": [], "at": time.time(),
        }
        return True, (f"🎬 {player} submitted a {game} clip for week "
                      f"{self.week} ({len(week)} in)")

    def vote(self, voter: str, candidate: str) -> tuple[bool, str]:
        if self.status != "open":
            return False, f"this film league is {self.status}"
        week = self._week_entries()
        if candidate not in week:
            return False, f"{candidate} has no clip in this week"
        if voter == candidate:
            return False, "you can't vote for your own clip"
        for entry in week.values():
            if voter in (entry.get("votes") or []):
                return False, f"{voter} already voted this week"
        week[candidate].setdefault("votes", []).append(voter)
        return True, (f"🗳️ {voter} voted for {candidate}'s clip "
                      f"({len(week[candidate]['votes'])} votes)")

    def settle_week(self) -> tuple[bool, list[str]]:
        """Crown this week's winner and open the next week. A week
        with no entries settles as a skipped week; a week with
        entries but no votes is decided by improvement alone."""
        if self.status != "open":
            return False, [f"this film league is {self.status}"]
        week = self._week_entries()
        msgs: list[str] = []
        if not week:
            msgs.append(f"week {self.week}: no clips — skipped")
        else:
            ranked = sorted(
                week.items(),
                key=lambda kv: (-len(kv[1].get("votes") or []),
                                -int(kv[1].get("improvement") or 0),
                                kv[0]))
            winner = ranked[0][0]
            entry = ranked[0][1]
            self.weekly_winners[str(self.week)] = winner
            board = self._board_obj()
            win_pts, _draw_pts = FILM_LEAGUE_POINTS
            board.add_result(winner, win_pts, game="film_league", won=True)
            for p in week:
                if p != winner:
                    board.add_result(p, 0, game="film_league", won=False)
            self._save_board(board)
            for p, e in week.items():
                if e.get("mistakes") is not None \
                        and e.get("highlights") is not None:
                    self.last_breakdown[p] = {
                        "mistakes": int(e["mistakes"]),
                        "highlights": int(e["highlights"])}
            msgs.append(
                f"🏆 week {self.week} winner: **{winner}** — "
                f"{len(entry.get('votes') or [])} vote(s)"
                + (f", improvement +{entry.get('improvement') or 0}"
                   if (entry.get("improvement") or 0) else "")
                + f" (+{win_pts} pts)")
        self.week += 1
        if self.weeks and self.week > self.weeks:
            self.status = "finished"
            msgs.append(f"🏁 season {self.season_id} complete")
        return True, msgs

    # -- standings / close ----------------------------------------------
    def standings_text(self) -> str:
        board = self._board_obj()
        lines = [f"🎬 **film league** — season {self.season_id} · "
                 f"week {self.week} · {self.status}"]
        lines.append(board.render())
        week = self._week_entries()
        if week:
            lines.append(f"this week's clips ({len(week)}):")
            for p, e in sorted(week.items()):
                lines.append(f"  • {p} — {e.get('game')} · "
                             f"{e.get('clip_ref')} · "
                             f"{len(e.get('votes') or [])} vote(s)")
        if self.weekly_winners:
            lines.append("weekly winners: " + ", ".join(
                f"w{w}: {p}" for w, p in sorted(self.weekly_winners.items())))
        return "\n".join(lines)

    def season_results(self) -> list[tuple[str, str, int, bool]]:
        board = self._board_obj()
        rows = board.standings()
        if not rows:
            return []
        return [(rows[0]["player"],
                 self.members.get(rows[0]["player"], ""),
                 rows[0]["points"], True)]

    def close(self, ledger: Callable[[str, int, str], bool] | None = None
              ) -> list[dict[str, Any]]:
        board = self._board_obj()
        prize = SeasonPrize(season_id=self.season_id,
                            prize_table=dict(self.prize_table))
        payouts = prize.distribute(board, ledger)
        self.status = "finished"
        return payouts


def new_film_league(group_id: str, *,
                    weeks: int = 0,
                    prize_table: dict[int, int] | None = None) -> FilmLeague:
    return FilmLeague(
        id=_new_league_id("film"), group_id=group_id,
        season_id=season_id_for(), status="open", week=1,
        weeks=weeks,
        prize_table=dict(prize_table) if prize_table else dict(FILM_PRIZE_TABLE),
        created_at=time.time())
