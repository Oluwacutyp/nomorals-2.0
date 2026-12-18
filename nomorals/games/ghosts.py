"""Async ghosts + brackets vs recorded runs — NOT fake Elo.

The old temptation was a fake Elo: invent a rating, match players
against it, pretend the population exists. There is no population —
so there is no Elo. What exists is **recorded runs**: real past
attempts (score, duration, build, moves). Ghosts are replays of those
runs; brackets are groups of those runs.

* :class:`GhostRun` — one recorded run. Immutable, factual.
* :func:`rank_vs_ghosts` — the player's percentile *among recorded
  runs*. Empty history → None (never an invented rating).
* :class:`GhostBracket` — a bracket seeded from recorded runs
  (``seed`` groups runs into terciles by score). A player competes
  against the bracket their score lands in — real opponents' real
  runs, asynchronously, with no live opponent needed.
* :func:`best_ghost` — the run to beat.

Async means: the player races a ghost's recorded splits at their own
time; the ghost never adapts, never rubber-bands, never pretends to
be a live person.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

__all__ = ["GhostRun", "GhostBracket", "rank_vs_ghosts", "best_ghost", "seed_brackets",
           "ghost_dir", "load_ghost_runs", "record_ghost_run",
           "best_ghost_for", "set_ghost_max_runs", "GHOST_MAX_RUNS"]


@dataclass(frozen=True)
class GhostRun:
    """One recorded run — factual, never synthesized."""
    player: str
    build: str
    score: int
    duration_s: float
    moves: tuple[str, ...] = ()
    recorded_at: float = field(default_factory=time.time)


def rank_vs_ghosts(score: int, runs: list[GhostRun]) -> float | None:
    """Percentile of ``score`` among recorded runs (0–100).

    None when there are no recorded runs — the system refuses to
    invent a rating out of an empty population.
    """
    if not runs:
        return None
    below = sum(1 for r in runs if r.score < score)
    return round(100.0 * below / len(runs), 1)


def best_ghost(runs: list[GhostRun]) -> GhostRun | None:
    """The run to beat: highest score, ties → fastest duration."""
    if not runs:
        return None
    return min(runs, key=lambda r: (-r.score, r.duration_s))


@dataclass
class GhostBracket:
    """A bracket of recorded runs: low/mid/high by score tercile."""
    name: str  # "bronze" | "silver" | "gold"
    runs: list[GhostRun] = field(default_factory=list)

    @property
    def cutoff(self) -> tuple[int, int]:
        """(min_score, max_score) of the runs in this bracket."""
        if not self.runs:
            return (0, 0)
        scores = [r.score for r in self.runs]
        return (min(scores), max(scores))

    def rank_in_bracket(self, score: int) -> float | None:
        return rank_vs_ghosts(score, self.runs)


def seed_brackets(runs: list[GhostRun]) -> list[GhostBracket]:
    """Group recorded runs into bronze/silver/gold brackets by score.

    Terciles of the *recorded* population — no thresholds invented
    from nothing. Fewer than 3 runs → one bronze bracket with all of
    them (a bracket of one is still real runs, not a fake ladder).
    """
    if not runs:
        return []
    ordered = sorted(runs, key=lambda r: r.score)
    if len(ordered) < 3:
        return [GhostBracket(name="bronze", runs=list(ordered))]
    n = len(ordered)
    thirds = [ordered[: n // 3], ordered[n // 3: 2 * n // 3], ordered[2 * n // 3:]]
    names = ("bronze", "silver", "gold")
    return [GhostBracket(name=name, runs=group)
            for name, group in zip(names, thirds) if group]


# ── persistence: the recorded-run store ──────────────────────────────
#
# Ghosts were pure data with nowhere to live: nothing ever recorded
# a run, so rank_vs_ghosts / best_ghost / seed_brackets had no
# population to rank against. The engine records every finished
# human score here (see GameEngine._finish_inner) and reads the
# population back for the ghost line on the game-over card — the
# profile/board consumer. One JSON file per game; a run is a fact,
# never synthesized.
#
# Where the store lives (slice 55 — the old default was
# ``games/data/ghosts/`` under the repo tree, so every games test
# run left ghost-run JSON in ``git status``):
#
# 1. ``$NM_GHOSTS_DIR`` when set — the explicit override, same shape
#    as ``NM_NARRATION_LEARN_DIR`` / ``NM_NPC_LEARN_DIR``.
# 2. A per-process temp dir while running under pytest, so a test
#    run never writes into the repo tree (or anywhere durable).
# 3. ``$NM_HOME/games/ghosts`` in production — the data-home
#    convention (``nomorals.core.paths.nm_path``) the rest of the
#    runtime uses; never the repo tree.
#
# The old repo-tree location is read-only legacy: loads still read
# it when the live store has no file for a game, so recorded runs
# from before the move keep ranking, and the first new record for
# a game migrates them into the live store. Nothing is ever written
# there again.

import json as _json
import os as _os
import sys as _sys
import tempfile as _tempfile
from pathlib import Path as _Path

#: Cap on stored runs per game. None = unlimited (the default —
#: no hard cap; a limit here must be user-configured, so use
#: :func:`set_ghost_max_runs` to set one deliberately).
GHOST_MAX_RUNS: int | None = None


def set_ghost_max_runs(n: int | None) -> None:
    """User-configurable cap on stored runs per game (None = unlimited)."""
    global GHOST_MAX_RUNS
    GHOST_MAX_RUNS = None if n is None else max(0, int(n))


def _under_pytest() -> bool:
    """True inside a pytest process (per-test env var, or pytest
    imported at all — the store must not guess wrong either way)."""
    return bool(_os.environ.get("PYTEST_CURRENT_TEST")) or "pytest" in _sys.modules


#: Per-process temp store while running under pytest, created once
#: so a record and a later load in the same run see the same dir.
_PYTEST_GHOST_DIR: _Path | None = None


def _legacy_ghost_dir() -> _Path:
    """The pre-slice-55 location under the repo tree. Read-only
    legacy — see the persistence note above."""
    return _Path(__file__).resolve().parent / "data" / "ghosts"


def ghost_dir() -> _Path:
    """Where recorded ghost runs live.

    ``$NM_GHOSTS_DIR`` wins, then a per-process temp dir under
    pytest, then ``$NM_HOME/games/ghosts`` in production. Never
    the repo tree.
    """
    override = (_os.environ.get("NM_GHOSTS_DIR") or "").strip()
    if override:
        p = _Path(_os.path.expanduser(override))
    elif _under_pytest():
        global _PYTEST_GHOST_DIR
        if _PYTEST_GHOST_DIR is None:
            _PYTEST_GHOST_DIR = _Path(
                _tempfile.mkdtemp(prefix="nm-ghosts-test-"))
        p = _PYTEST_GHOST_DIR
    else:
        from ..core.paths import nm_path
        p = nm_path("games", "ghosts")
    p.mkdir(parents=True, exist_ok=True)
    return p


def _ghost_path(game: str) -> _Path:
    from ..core.text import safe_filename
    return ghost_dir() / f"{safe_filename(game, fallback='game')}.json"


def _legacy_ghost_path(game: str) -> _Path:
    from ..core.text import safe_filename
    return _legacy_ghost_dir() / f"{safe_filename(game, fallback='game')}.json"


def _load_from(path: _Path, game: str) -> list[GhostRun] | None:
    """Parsed runs from ``path``; None when the file does not exist,
    [] when it exists but is unreadable (the old never-raise
    behaviour — a corrupt live file still wins over the legacy)."""
    try:
        if not path.exists():
            return None
        rows = _json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []
    out = []
    for row in (rows or []):
        try:
            out.append(GhostRun(
                player=str(row.get("player", "?")),
                build=str(row.get("build", game)),
                score=int(row.get("score", 0)),
                duration_s=float(row.get("duration_s", 0)),
                moves=tuple(row.get("moves") or ()),
                recorded_at=float(row.get("recorded_at", 0))))
        except Exception:  # noqa: BLE001 - one bad row can't kill
            continue        # the board
    return out


def load_ghost_runs(game: str) -> list[GhostRun]:
    """Every recorded run for ``game`` (oldest first). Never raises.

    Live store first; the legacy repo-tree file only when the live
    store has no file for this game yet.
    """
    runs = _load_from(_ghost_path(game), game)
    if runs is not None:
        return runs
    return _load_from(_legacy_ghost_path(game), game) or []


def record_ghost_run(game: str, run: GhostRun) -> bool:
    """Append one real run to the store. Returns False when the
    write failed (the game already finished — a ghost write never
    sinks a settle). Prunes to :data:`GHOST_MAX_RUNS` only when a
    cap was explicitly configured."""
    try:
        runs = load_ghost_runs(game)
        runs.append(run)
        if GHOST_MAX_RUNS is not None:
            runs = runs[-GHOST_MAX_RUNS:]
        rows = [{
            "player": r.player, "build": r.build, "score": r.score,
            "duration_s": r.duration_s, "moves": list(r.moves),
            "recorded_at": r.recorded_at,
        } for r in runs]
        _ghost_path(game).write_text(
            _json.dumps(rows, indent=1), encoding="utf-8")
        return True
    except Exception:  # noqa: BLE001
        return False


def best_ghost_for(game: str) -> GhostRun | None:
    """The run to beat in ``game``, or None when nobody has played."""
    return best_ghost(load_ghost_runs(game))
