"""Metrics, health, and learning from failures — true labels only.

Every recorded outcome is an observed result with the label the failure
actually carried (``element_not_found``, ``navigation_failed``, …).
Learning adjusts *strategy preference* (which selector leg to try first
for a given site+role) based on observed success/failure counts. Nothing
is scored, decorated, or inferred beyond what was observed.
"""
from __future__ import annotations

import threading
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field


@dataclass
class FleetMetrics:
    _lock: threading.Lock = field(default_factory=threading.Lock)
    jobs_started: int = 0
    jobs_succeeded: int = 0
    jobs_failed: int = 0
    jobs_stopped: int = 0
    steps_executed: int = 0
    recoveries: int = 0
    failures_by_label: Counter = field(default_factory=Counter)
    successes_by_account: Counter = field(default_factory=Counter)
    failures_by_account: Counter = field(default_factory=Counter)
    _durations: list = field(default_factory=list)

    def job_started(self):
        with self._lock:
            self.jobs_started += 1

    def job_finished(self, account_id: str, ok: bool, label: str = "",
                     duration_s: float = 0.0, stopped: bool = False):
        with self._lock:
            self._durations.append(duration_s)
            if stopped:
                self.jobs_stopped += 1
            elif ok:
                self.jobs_succeeded += 1
                self.successes_by_account[account_id] += 1
            else:
                self.jobs_failed += 1
                self.failures_by_account[account_id] += 1
                if label:
                    self.failures_by_label[label] += 1

    def step(self, recovered: bool = False):
        with self._lock:
            self.steps_executed += 1
            if recovered:
                self.recoveries += 1

    def snapshot(self) -> dict:
        with self._lock:
            durations = sorted(self._durations)
            median = durations[len(durations) // 2] if durations else None
            return {
                "jobs_started": self.jobs_started,
                "jobs_succeeded": self.jobs_succeeded,
                "jobs_failed": self.jobs_failed,
                "jobs_stopped": self.jobs_stopped,
                "steps_executed": self.steps_executed,
                "recoveries": self.recoveries,
                "failures_by_label": dict(self.failures_by_label),
                "successes_by_account": dict(self.successes_by_account),
                "failures_by_account": dict(self.failures_by_account),
                "median_job_s": median,
            }


@dataclass
class StrategyLearner:
    """Per (host, role) selector-leg preference from observed outcomes.

    Legs: ``role_name`` (accessibility role + name), ``text`` (visible
    text), ``label`` (form label / placeholder). Default order is
    role_name → label → text; observed failures demote a leg for that
    host+role, observed successes promote it. Pure counts, no invention.
    """

    DEFAULT_ORDER = ("role_name", "label", "text")
    _stats: dict = field(default_factory=lambda: defaultdict(Counter))
    _lock: threading.Lock = field(default_factory=threading.Lock)
    events: list = field(default_factory=list)   # (ts, host, role, leg, ok, label)

    def order(self, host: str, role: str) -> tuple:
        with self._lock:
            stats = self._stats.get((host, role), Counter())

            def score(leg):
                ok = stats.get((leg, True), 0)
                bad = stats.get((leg, False), 0)
                return (bad - ok, self.DEFAULT_ORDER.index(leg))
            return tuple(sorted(self.DEFAULT_ORDER, key=score))

    def observe(self, host: str, role: str, leg: str, ok: bool, label: str = ""):
        with self._lock:
            self._stats[(host, role)][(leg, ok)] += 1
            self.events.append((time.time(), host, role, leg, ok, label))

    def report(self) -> dict:
        with self._lock:
            return {f"{host}|{role}": {f"{leg}:{'ok' if ok else 'fail'}": n
                                       for (leg, ok), n in sorted(stats.items())}
                    for (host, role), stats in sorted(self._stats.items())}
