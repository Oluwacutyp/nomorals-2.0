"""Evolution velocity: a static system is a named regression.

Stephanie's autonomy criterion: a system that stays where it was
built does not deserve to be called autonomous.  The ladder therefore
keeps a durable, append-only run-history ledger and measures whether
capability is actually moving:

* capability delta per elapsed day, computed on the missions common
  to the compared runs (adding harder missions must not fake a drop,
  and dropping missions must not fake a rise);
* missions added (the instrument getting harder, with the new
  missions passed, is evolution even at a flat mean);
* stale-assumption count and tech-adoption lag as first-class inputs
  (a rising stale count / growing lag is decay, reported by name);
* static detection: no improvement inside the window is
  ``static_regression`` -- named, with the date it trips projected
  in advance -- never silent.  A falling common-mission score is
  ``regressing``.  Too little history is ``insufficient_history``,
  which is not a pass either.

The ledger is append-only JSONL under ``<NM_HOME>/state/
capability_ladder/`` (or a state dir passed in explicitly).  Entries
are hash-chained (each records the previous entry's SHA-256) so
history cannot be quietly rewritten to manufacture velocity; corrupt
lines are counted and named, never silently dropped, and recording
onto a corrupt tail is refused until the root cause is fixed.

Velocity is not live proof: it never raises the claim ceiling.
``local_slice_only`` stays until the live-proof gates pass.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Mapping, Sequence

EVOLUTION_SCHEMA = "nomorals.capability_ladder.evolution/v1"
LEDGER_FILENAME = "capability_ladder_history.jsonl"
DEFAULT_WINDOW_DAYS = 14.0
_EPS = 1e-9
_SECONDS_PER_DAY = 86400.0

VERDICTS = ("evolving", "static_regression", "regressing",
            "insufficient_history", "no_improvement_yet")


class EvolutionError(ValueError):
    """History cannot be recorded/read honestly (corrupt tail, bad
    report shape).  Raised, never papered over."""


# ------------------------------------------------------------ locations

def default_state_dir(nm_home: Path | str | None = None,
                      env: Mapping[str, str] | None = None) -> Path:
    """``<NM_HOME>/state/capability_ladder`` (NM_HOME passed in, else
    from env, else ``~/.nomorals`` -- the repo-wide convention)."""
    if nm_home is not None and not isinstance(
            nm_home, (str, os.PathLike)):
        raise TypeError("nm_home must be a path string")
    if nm_home and str(nm_home).strip():
        home = Path(str(nm_home).strip()).expanduser()
    else:
        env = os.environ if env is None else env
        raw = (env.get("NM_HOME") or "").strip()
        home = Path(raw).expanduser() if raw else Path.home() / ".nomorals"
    return home / "state" / "capability_ladder"


def ledger_path(state_dir: Path | str | None = None,
                nm_home: Path | str | None = None) -> Path:
    """Resolve the ledger file: an explicit ``.jsonl`` path is used
    as-is, an explicit dir gets the canonical filename inside it,
    otherwise the NM_HOME state dir."""
    if state_dir is not None and not isinstance(
            state_dir, (str, os.PathLike)):
        raise TypeError("state_dir must be a path string")
    if state_dir and str(state_dir).strip():
        path = Path(str(state_dir).strip()).expanduser()
        return path if path.suffix == ".jsonl" else path / LEDGER_FILENAME
    return default_state_dir(nm_home) / LEDGER_FILENAME


# ------------------------------------------------------------ recording

def _canonical(entry: Mapping[str, Any]) -> str:
    return json.dumps(entry, sort_keys=True, separators=(",", ":"))


def _entry_hash(entry: Mapping[str, Any]) -> str:
    body = {k: v for k, v in entry.items() if k != "entry_sha256"}
    return hashlib.sha256(_canonical(body).encode("utf-8")).hexdigest()


def _score(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise EvolutionError(f"report field {field} is not numeric: "
                             f"{value!r}")
    try:
        score = float(value)
    except (TypeError, ValueError):
        raise EvolutionError(f"report field {field} is not numeric: "
                             f"{value!r}") from None
    if not 0.0 <= score <= 1.0:
        raise EvolutionError(f"report field {field}={score} outside "
                             "0..1; refusing to record a fake score")
    return round(score, 4)


def entry_from_report(report: Mapping[str, Any], *,
                      recorded_at: float | None = None,
                      stale_assumptions: int | None = None,
                      adoption_lags_days: Sequence[float] | None = None,
                      source: str = "ladder_run") -> dict[str, Any]:
    """Distil one ladder report into a history entry (no hash yet).

    Per-mission held-out scores are kept so velocity can compare
    like-for-like when the mission set grows.  Stale-assumption count
    and adoption lags are inputs from the tech-radar side; ``None``
    means "not supplied this run", recorded as such -- never invented.
    """
    baseline = report.get("baseline") or {}
    missions = report.get("missions") or []
    if not missions:
        raise EvolutionError("report has no missions; nothing to record")
    mission_scores: dict[str, float] = {}
    mission_passed: dict[str, bool] = {}
    for mission in missions:
        name = mission.get("mission")
        held = mission.get("after_heldout_variant") or {}
        if not name or "score" not in held:
            raise EvolutionError(
                f"mission entry missing name/held-out score: {name!r}")
        mission_scores[str(name)] = _score(held["score"], f"{name}.score")
        mission_passed[str(name)] = bool(mission.get("passed_heldout"))
    if adoption_lags_days is not None and (
            isinstance(adoption_lags_days, (str, bytes))
            or not isinstance(adoption_lags_days, Sequence)
            or any(isinstance(x, bool)
                   or not isinstance(x, (int, float))
                   for x in adoption_lags_days)):
        raise EvolutionError("adoption_lags_days must be a sequence "
                             "of numbers (a bare string is never "
                             "char-split)")
    if stale_assumptions is not None and (
            isinstance(stale_assumptions, bool)
            or not isinstance(stale_assumptions, int)):
        raise EvolutionError("stale_assumptions must be an integer")
    if recorded_at is not None and (
            isinstance(recorded_at, bool)
            or not isinstance(recorded_at, (int, float))):
        raise EvolutionError("recorded_at must be epoch seconds")
    lags = ([round(float(x), 4) for x in adoption_lags_days]
            if adoption_lags_days is not None else None)
    if lags is not None and any(x < 0 for x in lags):
        raise EvolutionError("adoption lag cannot be negative")
    if stale_assumptions is not None and int(stale_assumptions) < 0:
        raise EvolutionError("stale_assumptions cannot be negative")
    now = time.time() if recorded_at is None else float(recorded_at)
    return {
        "schema": EVOLUTION_SCHEMA,
        "recorded_at": now,
        "run_generated_at": report.get("generated_at"),
        "seed": report.get("seed"),
        "source": source,
        "claim_level": baseline.get("claim_level", "local_slice_only"),
        "capability_score": _score(
            baseline.get("after_heldout_mean_score"), "after_heldout_mean"),
        "before_mean_score": _score(
            baseline.get("before_mean_score"), "before_mean"),
        "learning_delta_mean": baseline.get("learning_delta_mean"),
        "missions_total": len(mission_scores),
        "missions_passed_heldout": sum(mission_passed.values()),
        "mission_scores": mission_scores,
        "mission_passed": mission_passed,
        "stale_assumptions": (None if stale_assumptions is None
                              else int(stale_assumptions)),
        "adoption_lags_days": lags,
        "adoption_lag_days_mean": (round(sum(lags) / len(lags), 4)
                                   if lags else None),
        "human_interventions": (report.get("totals") or {}).get(
            "human_interventions"),
    }


def load_history(state_dir: Path | str | None = None,
                 nm_home: Path | str | None = None) -> dict[str, Any]:
    """Read the ledger.  Corrupt lines are returned by line number,
    never silently dropped; a missing ledger is an empty history."""
    path = ledger_path(state_dir, nm_home)
    entries: list[dict[str, Any]] = []
    corrupt: list[dict[str, Any]] = []
    if path.exists():
        for lineno, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
                if not isinstance(entry, dict) or \
                        isinstance(entry.get("recorded_at"), bool) or \
                        not isinstance(entry.get("recorded_at"),
                                       (int, float)) or \
                        not isinstance(entry.get("mission_scores"),
                                       dict):
                    raise ValueError("not a history entry")
            except (ValueError, TypeError) as exc:
                corrupt.append({"line": lineno, "error": str(exc)[:200]})
                continue
            entry["_line"] = lineno
            entries.append(entry)
    entries.sort(key=lambda e: float(e["recorded_at"]))
    return {"path": str(path), "exists": path.exists(),
            "entries": entries, "corrupt": corrupt}


def record_run(report: Mapping[str, Any], *,
               state_dir: Path | str | None = None,
               nm_home: Path | str | None = None,
               recorded_at: float | None = None,
               stale_assumptions: int | None = None,
               adoption_lags_days: Sequence[float] | None = None,
               source: str = "ladder_run") -> dict[str, Any]:
    """Append one run to the durable ledger (append-only, fsynced,
    hash-chained to the previous entry).  Refuses to append onto a
    corrupt tail: fix the root cause, do not bury it."""
    path = ledger_path(state_dir, nm_home)
    history = load_history(path)
    if history["corrupt"]:
        raise EvolutionError(
            f"ledger {path} has corrupt line(s) "
            f"{[c['line'] for c in history['corrupt']]}; refusing to "
            "append over corruption -- repair the ledger first")
    entry = entry_from_report(
        report, recorded_at=recorded_at,
        stale_assumptions=stale_assumptions,
        adoption_lags_days=adoption_lags_days, source=source)
    previous = history["entries"][-1] if history["entries"] else None
    entry["prev_sha256"] = (previous.get("entry_sha256")
                            if previous else None)
    entry["entry_sha256"] = _entry_hash(entry)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(_canonical(entry) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    return {**entry, "ledger_path": str(path)}


# ------------------------------------------------------------ velocity

def _common_capability(entry: Mapping[str, Any],
                       common: Sequence[str]) -> float:
    scores = entry.get("mission_scores") or {}
    if common and all(name in scores for name in common):
        return sum(float(scores[name]) for name in common) / len(common)
    return float(entry.get("capability_score", 0.0))


def _is_improvement(prev: Mapping[str, Any], cur: Mapping[str, Any]) -> bool:
    """Capability moved: common-mission score up, or harder missions
    added *and passed* (flat mean on a harder instrument is growth;
    added-and-failing is not)."""
    prev_names = set(prev.get("mission_scores") or {})
    cur_names = set(cur.get("mission_scores") or {})
    common = sorted(prev_names & cur_names)
    if common and _common_capability(cur, common) > \
            _common_capability(prev, common) + _EPS:
        return True
    added = cur_names - prev_names
    passed = cur.get("mission_passed") or {}
    return bool(added) and all(passed.get(name) for name in added)


def _chain_status(entries: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    broken: list[int] = []
    prev_hash: str | None = None
    for idx, entry in enumerate(entries):
        recorded_prev = entry.get("prev_sha256")
        if idx == 0:
            if recorded_prev is not None:
                broken.append(idx)
        elif recorded_prev != prev_hash:
            broken.append(idx)
        if entry.get("entry_sha256") != _entry_hash(
                {k: v for k, v in entry.items() if k != "_line"}):
            broken.append(idx)
        prev_hash = entry.get("entry_sha256")
    return {"chain_ok": not broken, "broken_entry_indexes": sorted(set(broken))}


def velocity_report(state_dir: Path | str | None = None, *,
                    nm_home: Path | str | None = None,
                    entries: Sequence[Mapping[str, Any]] | None = None,
                    now: float | None = None,
                    window_days: float = DEFAULT_WINDOW_DAYS,
                    stale_assumptions: int | None = None,
                    adoption_lags_days: Sequence[float] | None = None,
                    ) -> dict[str, Any]:
    """Evolution-velocity verdict over the recorded history.

    ``stale_assumptions`` / ``adoption_lags_days`` override the latest
    recorded inputs when the caller (tech radar) has fresher ones.
    """
    if isinstance(window_days, bool) or not isinstance(
            window_days, (int, float)):
        raise EvolutionError("window_days must be a number")
    if window_days <= 0:
        raise EvolutionError("window_days must be positive")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))):
        raise EvolutionError("now must be epoch seconds")
    if stale_assumptions is not None and (
            isinstance(stale_assumptions, bool)
            or not isinstance(stale_assumptions, int)
            or stale_assumptions < 0):
        raise EvolutionError("stale_assumptions must be an "
                             "integer >= 0")
    if adoption_lags_days is not None and (
            isinstance(adoption_lags_days, (str, bytes))
            or not isinstance(adoption_lags_days, Sequence)
            or any(isinstance(x, bool)
                   or not isinstance(x, (int, float)) or x < 0
                   for x in adoption_lags_days)):
        raise EvolutionError("adoption_lags_days must be a "
                             "sequence of numbers >= 0")
    corrupt: list[dict[str, Any]] = []
    path: str | None = None
    if entries is None:
        history = load_history(state_dir, nm_home)
        entries, corrupt, path = (history["entries"], history["corrupt"],
                                  history["path"])
    ordered = sorted((dict(e) for e in entries),
                     key=lambda e: float(e["recorded_at"]))
    now = time.time() if now is None else float(now)
    chain = _chain_status(ordered)
    trustworthy = chain["chain_ok"] and not corrupt

    latest_stale = stale_assumptions
    if latest_stale is None:
        for entry in reversed(ordered):
            if entry.get("stale_assumptions") is not None:
                latest_stale = int(entry["stale_assumptions"])
                break
    latest_lag = (round(sum(adoption_lags_days) / len(adoption_lags_days), 4)
                  if adoption_lags_days else None)
    if latest_lag is None:
        for entry in reversed(ordered):
            if entry.get("adoption_lag_days_mean") is not None:
                latest_lag = float(entry["adoption_lag_days_mean"])
                break

    report: dict[str, Any] = {
        "schema": EVOLUTION_SCHEMA,
        "ledger_path": path,
        "entries": len(ordered),
        "corrupt_lines": corrupt,
        "integrity": {**chain, "trustworthy": trustworthy},
        "window_days": window_days,
        "now": now,
        "stale_assumptions": latest_stale,
        "adoption_lag_days_mean": latest_lag,
        "claim_level": (ordered[-1].get("claim_level", "local_slice_only")
                        if ordered else "local_slice_only"),
        "claim_note": "velocity measures movement of verified local "
                      "slices; it never raises the claim ceiling -- "
                      "local_slice_only until live proof passes",
        "reasons": [],
        "next_actions": [],
    }
    if len(ordered) < 2:
        report.update(
            verdict="insufficient_history",
            capability_delta=None, capability_delta_per_day=None,
            elapsed_days=0.0, missions_added_total=0, new_missions=[],
            static_days=(round((now - float(ordered[0]["recorded_at"]))
                               / _SECONDS_PER_DAY, 4) if ordered else None),
            last_improvement_at=None, static_regression_at=None)
        report["reasons"].append(
            "fewer than two recorded runs; evolution is unproven, "
            "not assumed -- a single snapshot cannot be called "
            "autonomous evolution")
        report["next_actions"].append(
            "run the ladder on a schedule with --record-history so "
            "velocity has a history to measure")
        return report

    first, last = ordered[0], ordered[-1]
    first_at, last_at = float(first["recorded_at"]), float(last["recorded_at"])
    elapsed_days = (last_at - first_at) / _SECONDS_PER_DAY
    common = sorted(set(first.get("mission_scores") or {})
                    & set(last.get("mission_scores") or {}))
    if common:
        delta = (_common_capability(last, common)
                 - _common_capability(first, common))
    else:
        delta = None
        report["reasons"].append(
            "first and latest runs share no missions; capability "
            "delta is not comparable and is reported as null, "
            "not invented")
    new_missions = sorted(set(last.get("mission_scores") or {})
                          - set(first.get("mission_scores") or {}))
    dropped_missions = sorted(set(first.get("mission_scores") or {})
                              - set(last.get("mission_scores") or {}))

    last_improvement_at: float | None = None
    improvements = 0
    for prev, cur in zip(ordered, ordered[1:]):
        if _is_improvement(prev, cur):
            improvements += 1
            last_improvement_at = float(cur["recorded_at"])
    static_since = last_improvement_at if last_improvement_at is not None \
        else first_at
    static_days = max(0.0, (now - static_since) / _SECONDS_PER_DAY)
    history_span_days = max(0.0, (now - first_at) / _SECONDS_PER_DAY)

    # Window comparison: latest vs the newest entry at/before the
    # window opening (or the first entry if history is shorter).
    window_start = now - window_days * _SECONDS_PER_DAY
    baseline_entry = first
    for entry in ordered:
        if float(entry["recorded_at"]) <= window_start:
            baseline_entry = entry
    win_common = sorted(set(baseline_entry.get("mission_scores") or {})
                        & set(last.get("mission_scores") or {}))
    window_delta = (
        _common_capability(last, win_common)
        - _common_capability(baseline_entry, win_common)
        if win_common else None)
    improved_in_window = last_improvement_at is not None and \
        last_improvement_at > window_start

    stale_values = [int(e["stale_assumptions"]) for e in ordered
                    if e.get("stale_assumptions") is not None]
    stale_delta = (stale_values[-1] - stale_values[0]
                   if len(stale_values) >= 2 else None)

    if window_delta is not None and window_delta < -_EPS:
        verdict = "regressing"
        report["reasons"].append(
            f"common-mission capability fell {window_delta:+.4f} "
            f"inside the {window_days:g}-day window")
    elif improved_in_window:
        verdict = "evolving"
        report["reasons"].append(
            "improvement recorded inside the window (score up on "
            "common missions and/or harder missions added and passed)")
    elif history_span_days >= window_days:
        verdict = "static_regression"
        report["reasons"].append(
            f"no improvement for {static_days:.2f} days "
            f"(window {window_days:g} days): a static system is a "
            "regression, named -- not silent")
    else:
        verdict = "no_improvement_yet"
        report["reasons"].append(
            f"no improvement yet, but history spans "
            f"{history_span_days:.2f} of {window_days:g} window days; "
            "static_regression trips at the projected date if "
            "nothing improves")

    if dropped_missions:
        report["reasons"].append(
            f"missions dropped since first run: {dropped_missions} "
            "(delta is computed on common missions so this cannot "
            "fake a rise)")
    if stale_delta is not None and stale_delta > 0:
        report["reasons"].append(
            f"stale-assumption count rose by {stale_delta} "
            f"(now {latest_stale}); assumptions are decaying faster "
            "than they are retired")
        report["next_actions"].append(
            "audit and retire stale assumptions via tech radar")
    elif latest_stale:
        report["next_actions"].append(
            f"{latest_stale} stale assumption(s) still open")
    if latest_lag is not None and latest_lag > window_days:
        report["reasons"].append(
            f"mean tech-adoption lag {latest_lag:g} days exceeds the "
            f"{window_days:g}-day window")
        report["next_actions"].append(
            "adopt or explicitly reject pending tech signals; lag "
            "beyond the window is standing still")
    if verdict in ("static_regression", "regressing"):
        report["next_actions"].append(
            "add harder missions / fix the regression root cause and "
            "record a new run; do not edit history to move the number")
    if not trustworthy:
        report["reasons"].append(
            "ledger integrity failure (corrupt lines or broken hash "
            "chain); velocity numbers are not trustworthy until "
            "repaired")

    report.update(
        verdict=verdict,
        capability_delta=(round(delta, 4) if delta is not None else None),
        capability_delta_per_day=(
            round(delta / elapsed_days, 6)
            if delta is not None and elapsed_days > 0 else None),
        elapsed_days=round(elapsed_days, 4),
        common_missions=common,
        missions_added_total=len(new_missions),
        new_missions=new_missions,
        dropped_missions=dropped_missions,
        missions_total_latest=last.get("missions_total"),
        missions_passed_latest=last.get("missions_passed_heldout"),
        improvement_events=improvements,
        last_improvement_at=last_improvement_at,
        static_days=round(static_days, 4),
        static_regression_at=static_since + window_days * _SECONDS_PER_DAY,
        window_capability_delta=(round(window_delta, 4)
                                 if window_delta is not None else None),
        stale_assumption_delta=stale_delta,
        first_recorded_at=first_at,
        last_recorded_at=last_at,
    )
    return report
