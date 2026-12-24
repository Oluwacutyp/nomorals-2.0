"""Evolution-loop production binding (wave 38).

Wave 37 wired the loop (gate-before-apply, canary, velocity
feeding, weakness proposals) and named the production seams:
*live state mapping + ladder ledger reader + scheduler
registration for the velocity-triggered cycle, journal
persistence across restarts.*  This module is that binding, at
the composition layer (partner runtime) where anticipation,
tech-radar and the capability ladder may all be named:

* **Persistent state.**  The loop's state mapping, journal,
  foresight samples and weaknesses live under
  ``<state_dir>/evolution_loop/`` -- ``state.json`` written
  atomically (tmp + replace, never torn), ``journal.jsonl``
  append-only with fsync.  A restart rebinds the same loop:
  journal seq continues, applied changes stay rollback-able
  by their journalled priors, foresight history survives.
  Corrupt journal lines are counted and named, never silently
  dropped; a corrupt state file refuses by name instead of
  resetting Devon to amnesia.
* **Real velocity.**  ``velocity_reporter`` is bound to
  ``tech_radar.velocity_from_ladder_entries`` and ladder
  entries are read from the real capability-ladder ledger
  (``capability_ladder.load_history``) -- corrupt ledger lines
  surface in the report, absence is an empty history, never
  invented samples.
* **Scheduler registration.**  :meth:`idle_schedule` returns a
  labelled idle spec (learning category, cooperative
  generator) the runtime's idle registry registers beside the
  anticipation/tech-radar jobs; each run executes one full
  cycle (curriculum -> proposal -> gate -> velocity re-feed)
  and persists.  A static/regressing velocity verdict is
  recorded as the reason the next cycle is due -- standing
  still schedules work, it does not decorate a report.

Nothing here sends, spends, or touches a network.  The gate
still decides every self-proposed change; persistence makes
the journal remember across restarts, it does not widen what
may apply.  Live foresight samples from real deployments
remain owed and are named as such.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Optional

from ...anticipation import evolution_loop as _evo
from ...anticipation.evolution_loop import (EvolutionLoop,
                                            JournalEntry,
                                            bind_evolution_loop)
from ...anticipation.idle import IdleScheduleSpec
from ...capability_ladder.evolution import load_history
from ...tech_radar.evolution_velocity import (
    velocity_from_ladder_entries)

__all__ = ["ProductionEvolutionLoop", "bind_production_evolution",
           "EVOLUTION_IDLE_JOB"]

EVOLUTION_IDLE_JOB = "evolution_loop_cycle"
_STATE_FILE = "state.json"
_JOURNAL_FILE = "journal.jsonl"


def _atomic_write_json(path: Path, payload: Mapping[str, Any]
                       ) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=1, sort_keys=True)
                   + "\n", encoding="utf-8")
    os.replace(tmp, path)          # never a torn state file


class ProductionEvolutionLoop:
    """The wave-37 loop, bound to disk + ledger + scheduler."""

    name = "evolution_loop_production"

    def __init__(self, state_dir: Path | str, *,
                 nm_home: Optional[Path | str] = None,
                 clock: Callable[[], float] = time.time,
                 ladder_state_dir: Optional[Path | str] = None
                 ) -> None:
        self.dir = Path(state_dir).expanduser() / "evolution_loop"
        self.nm_home = nm_home
        self.ladder_state_dir = ladder_state_dir
        self.clock = clock
        self.corrupt_journal_lines: list[int] = []
        state, journal, samples, weaknesses, applied = \
            self._load()
        self.loop: EvolutionLoop = bind_evolution_loop(
            state, velocity_reporter=velocity_from_ladder_entries,
            clock=clock)
        self.loop.journal = journal
        self.loop._seq = max((e.seq for e in journal), default=0)
        self.loop.foresight_samples = samples
        self.loop.weaknesses = weaknesses
        # Rollback priors survive restart: applied changes stay
        # undoable by exact restoration, not reconstruction.
        self.loop._applied = applied
        self._journal_written = len(journal)
        self.last_velocity: Optional[dict[str, Any]] = None

    # -- persistence ---------------------------------------------------
    def _load(self):
        state_path = self.dir / _STATE_FILE
        state: dict[str, Any] = {}
        samples: list[dict[str, Any]] = []
        weaknesses: dict[str, float] = {}
        applied: dict[str, dict[str, Any]] = {}
        if state_path.exists():
            try:
                payload = json.loads(
                    state_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise RuntimeError(
                    f"evolution state {state_path} is corrupt "
                    f"({exc}); refusing to reset to amnesia -- "
                    "repair or move the file, by name") from exc
            if not isinstance(payload, dict):
                raise RuntimeError(
                    f"evolution state {state_path} is not an "
                    "object; refusing to reset to amnesia")
            state = dict(payload.get("state") or {})
            samples = list(payload.get("foresight_samples") or [])
            weaknesses = {str(k): float(v) for k, v in
                          (payload.get("weaknesses")
                           or {}).items()}
            applied = {
                str(k): {key: (_evo._ABSENT
                                if value == {"__absent__": True}
                                else value)
                          for key, value in dict(v).items()}
                for k, v in (payload.get("applied")
                             or {}).items()}
        journal: list[JournalEntry] = []
        journal_path = self.dir / _JOURNAL_FILE
        if journal_path.exists():
            for lineno, line in enumerate(
                    journal_path.read_text(
                        encoding="utf-8").splitlines(), start=1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                    journal.append(JournalEntry(
                        seq=int(row["seq"]),
                        at=float(row["at"]),
                        kind=str(row["kind"]),
                        change_id=str(row.get("change_id") or ""),
                        detail=dict(row.get("detail") or {})))
                except (ValueError, KeyError, TypeError):
                    self.corrupt_journal_lines.append(lineno)
        return state, journal, samples, weaknesses, applied

    def persist(self) -> dict[str, Any]:
        """Journal append (fsync) + atomic state snapshot.

        Only journal entries not yet written are appended, so
        persist is idempotent and a crash loses at most the
        in-flight entry -- which the corrupt-line counter then
        names on next bind.
        """
        self.dir.mkdir(parents=True, exist_ok=True)
        new_entries = self.loop.journal[self._journal_written:]
        if new_entries:
            with open(self.dir / _JOURNAL_FILE, "a",
                      encoding="utf-8") as fh:
                for entry in new_entries:
                    fh.write(json.dumps(entry.to_dict(),
                                        sort_keys=True) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            self._journal_written = len(self.loop.journal)
        _atomic_write_json(self.dir / _STATE_FILE, {
            "state": self.loop.state,
            "foresight_samples": self.loop.foresight_samples,
            "weaknesses": self.loop.weaknesses,
            "applied": {
                change_id: {
                    key: ({"__absent__": True}
                          if value is _evo._ABSENT else value)
                    for key, value in prior.items()}
                for change_id, prior
                in self.loop._applied.items()},
            "journal_seq": self.loop._seq,
            "persisted_at": float(self.clock()),
        })
        return {"ok": True, "journal_entries": len(self.loop.journal),
                "appended": len(new_entries),
                "state_keys": sorted(self.loop.state)}

    # -- ladder + velocity ---------------------------------------------
    def ladder_entries(self) -> dict[str, Any]:
        """Real ledger entries; corrupt lines named, absence
        is an empty history (never invented samples)."""
        history = load_history(self.ladder_state_dir,
                               nm_home=self.nm_home)
        return {"entries": history["entries"],
                "corrupt": history["corrupt"],
                "ledger_path": history["path"],
                "ledger_exists": history["exists"]}

    def feed_velocity(self) -> dict[str, Any]:
        ledger = self.ladder_entries()
        out = self.loop.feed_velocity(ledger["entries"])
        out["ledger"] = {k: ledger[k] for k in
                         ("corrupt", "ledger_path",
                          "ledger_exists")}
        out["ladder_entries"] = len(ledger["entries"])
        self.last_velocity = out
        self.persist()
        return out

    # -- cycle -----------------------------------------------------------
    def run_cycle(self, *, seed: int = 38, count: int = 108,
                  apply_teaching: bool = True) -> dict[str, Any]:
        """One full production turn, persisted.

        Curriculum -> weakness proposal -> gate (the only door)
        -> velocity re-fed from the real ledger.  The verdict's
        scheduling action, when present, is returned by name so
        the scheduler knows why the next cycle is due.
        """
        ledger = self.ladder_entries()
        out = self.loop.run_cycle(
            seed=seed, count=count,
            ladder_entries=ledger["entries"],
            apply_teaching=apply_teaching)
        out["ledger_corrupt"] = ledger["corrupt"]
        out["ladder_entries"] = len(ledger["entries"])
        velocity = out.get("velocity") or {}
        out["next_cycle_reason"] = velocity.get("action")
        out["persisted"] = self.persist()
        return out

    def apply_change(self, change: Any, **kw: Any
                     ) -> dict[str, Any]:
        out = self.loop.apply_change(change, **kw)
        out["persisted"] = self.persist()
        return out

    def rollback_change(self, change_id: str) -> dict[str, Any]:
        out = self.loop.rollback_change(change_id)
        out["persisted"] = self.persist()
        return out

    # -- scheduler -------------------------------------------------------
    def _cycle_work(self) -> Iterator[dict[str, Any]]:
        yield {"label": "idle:learning:evolution_loop",
               "category": "learning", "stage": "job_start",
               "job": EVOLUTION_IDLE_JOB}
        out = self.run_cycle()
        yield {"label": "idle:learning:evolution_loop",
               "category": "learning", "stage": "cycle_done",
               "job": EVOLUTION_IDLE_JOB,
               "weak_mechanisms": sorted(
                   m for m, w in out["weaknesses"].items() if w > 0),
               "next_cycle_reason": out["next_cycle_reason"],
               "ladder_entries": out["ladder_entries"]}

    def idle_schedule(self, *, interval_s: float = 86400.0
                      ) -> list[IdleScheduleSpec]:
        """Labelled idle spec for the runtime registry: one
        evolution cycle per interval on idle slices only,
        preemptible, yields to owner work like every idle job."""
        return [IdleScheduleSpec(
            EVOLUTION_IDLE_JOB, "learning",
            "idle:learning:evolution_loop", float(interval_s),
            "self-evolution cycle: curriculum, gate, velocity",
            self._cycle_work)]

    def health(self) -> dict[str, Any]:
        base = self.loop.health()
        base.update({
            "department": self.name,
            "state_dir": str(self.dir),
            "corrupt_journal_lines":
                list(self.corrupt_journal_lines),
            "velocity_bound": True,
            "binding_fingerprint": getattr(
                self.loop, "binding_fingerprint", ""),
            "live_foresight_owed": True,
        })
        return base

    def status(self) -> dict[str, Any]:
        return self.health()


def bind_production_evolution(
        state_dir: Path | str, **kw: Any
        ) -> ProductionEvolutionLoop:
    """Composition-layer binding point the runtime calls at
    boot (idle ticker registration) and tests call on tmp dirs."""
    return ProductionEvolutionLoop(state_dir, **kw)
