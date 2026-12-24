"""Routine learning — habits become suggested routines (Wave 32).

Wave 27 routines were authored; nothing *learned*.  Benchmarks: Alexa
Hunches, Google Home suggested automations, Nest learning, HA
blueprint suggestions.  The failure mode of all of them is suggesting
noise or, worse, silently automating it — so here learning is
suggestion-only, evidence-carrying, and feedback-aware:

* Only *manual* actions are learned from (owner/member).  Automation
  actions are excluded, or the learner would learn its own output and
  amplify it — the classic feedback loop.
* A time pattern needs support on **distinct days** (five lamp toggles
  in one evening is one day, not a habit), split weekday/weekend,
  clustered circularly (23:55 and 00:05 are neighbours), with
  confidence = day-coverage × time-consistency × recency.
* Sequence patterns (``unlock Front Door`` → ``porch light on`` within
  minutes, repeatedly) are mined separately with P(B|A) confidence.
* Every suggestion carries its evidence (days, times, spread) and a
  stable id; rejecting suppresses it until support materially grows,
  accepting installs it into the routine engine — **disabled by
  default** unless the owner enables it.  Devon proposes; the owner
  disposes.  Nothing learned ever pre-authorizes a critical action.
* Drift is reported: if the recent median time has moved >45 min from
  the older median, the suggestion says so instead of averaging two
  different habits into a time that matches neither.
"""

from __future__ import annotations

import hashlib
import json
import math
import statistics
import time
from dataclasses import dataclass, field
from typing import Any

from .scenes import Action, Routine, Trigger

__all__ = ["ObservedAction", "RoutineLearner"]


@dataclass(frozen=True)
class ObservedAction:
    at: float
    target: str
    verb: str
    params: dict[str, Any] = field(default_factory=dict)
    source: str = "owner"  # owner|member|guest|automation|...
    mode: str = ""


def _params_key(params: dict[str, Any]) -> str:
    return json.dumps(params, sort_keys=True, default=str)


def _hhmm(minutes: float) -> str:
    total = int(round(minutes)) % (24 * 60)
    return f"{total // 60:02d}:{total % 60:02d}"


class RoutineLearner:
    def __init__(self, *, clock: Any = None,
                 utc_offset_hours: float = 0.0, min_days: int = 3,
                 cluster_gap_min: float = 45.0,
                 sequence_window_min: float = 10.0,
                 min_confidence: float = 0.4) -> None:
        self._clock = clock or time.time
        self.utc_offset_hours = utc_offset_hours
        self.min_days = min_days
        self.cluster_gap_min = cluster_gap_min
        self.sequence_window_min = sequence_window_min
        self.min_confidence = min_confidence
        self._events: list[ObservedAction] = []
        self._feedback: dict[str, dict[str, Any]] = {}

    # ── ingest ───────────────────────────────────────────────────────
    def observe(self, action: ObservedAction) -> bool:
        """Record one action.  Automation-sourced actions are refused
        (feedback-loop guard) — returns whether it was learned from."""
        if action.source in ("automation", "routine", "hazard",
                             "system"):
            return False
        self._events.append(action)
        self._events.sort(key=lambda e: e.at)
        del self._events[:-5000]
        return True

    def observe_many(self, actions: list[ObservedAction]) -> int:
        return sum(1 for a in actions if self.observe(a))

    # ── local time helpers ───────────────────────────────────────────
    def _local(self, ts: float) -> tuple[int, int, float]:
        """(day_index, weekday Mon=0, minutes_of_day) at the home."""
        shifted = ts + self.utc_offset_hours * 3600.0
        day = int(shifted // 86400)
        weekday = (day + 3) % 7  # 1970-01-01 was Thursday (=3)
        minutes = (shifted % 86400) / 60.0
        return day, weekday, minutes

    # ── time-pattern mining ──────────────────────────────────────────
    def _clusters(self, minutes: list[float]) -> list[list[float]]:
        """Circular clusters: sorted minutes split on gaps, with the
        midnight wrap merged when both ends are close."""
        ordered = sorted(minutes)
        clusters: list[list[float]] = [[ordered[0]]]
        for value in ordered[1:]:
            if value - clusters[-1][-1] <= self.cluster_gap_min:
                clusters[-1].append(value)
            else:
                clusters.append([value])
        if len(clusters) > 1:
            wrap_gap = (ordered[0] + 1440) - ordered[-1]
            if wrap_gap <= self.cluster_gap_min:
                clusters[0] = [m - 1440 for m in clusters[-1]] \
                    + clusters[0]
                clusters.pop()
        return clusters

    def suggestions(self, *, now: float | None = None
                    ) -> list[dict[str, Any]]:
        now = self._clock() if now is None else now
        groups: dict[tuple[str, str, str, str],
                     list[tuple[int, int, float, ObservedAction]]] = {}
        observed_days: dict[str, set[int]] = {"weekday": set(),
                                              "weekend": set()}
        for event in self._events:
            day, weekday, minutes = self._local(event.at)
            day_type = "weekend" if weekday >= 5 else "weekday"
            observed_days[day_type].add(day)
            key = (event.target, event.verb, _params_key(event.params),
                   day_type)
            groups.setdefault(key, []).append(
                (day, weekday, minutes, event))
        out: list[dict[str, Any]] = []
        for (target, verb, params_key, day_type), rows in groups.items():
            # One vote per day per cluster: keep each day's minutes.
            by_day: dict[int, list[float]] = {}
            for day, _wd, minutes, _ev in rows:
                by_day.setdefault(day, []).append(minutes)
            if len(by_day) < self.min_days:
                continue
            all_minutes = [m for mins in by_day.values() for m in mins]
            infos: list[tuple[list[float], set[int]]] = []
            for cluster in self._clusters(all_minutes):
                cluster_days = {day for day, mins in by_day.items()
                                if any(abs(((m - c + 720) % 1440) - 720)
                                       <= self.cluster_gap_min
                                       for m in mins for c in cluster)}
                infos.append((cluster, cluster_days))
            # Drift: two clusters whose supporting days are
            # chronologically separated are one habit that *moved*,
            # not two habits — merge, suggest the recent time, and
            # report the shift.  Overlapping days (morning + evening
            # lamp) stay separate suggestions.
            if len(infos) == 2:
                (c1, d1), (c2, d2) = sorted(
                    infos, key=lambda info: max(info[1]))
                if d1 and d2 and max(d1) < min(d2) \
                        and len(d1 | d2) >= self.min_days \
                        and len(d2) >= 2:
                    infos = [(c2, d1 | d2)]
            for cluster, cluster_days in infos:
                if len(cluster_days) < self.min_days:
                    continue
                median = statistics.median(cluster)
                spread = statistics.pstdev(cluster) \
                    if len(cluster) > 1 else 0.0
                coverage = len(cluster_days) / max(
                    1, len(observed_days[day_type]))
                consistency = max(0.0, 1.0 - spread / 90.0)
                last_day = max(cluster_days)
                age_days = max(0, self._local(now)[0] - last_day)
                recency = math.exp(-age_days / 30.0)
                confidence = round(
                    min(1.0, coverage * 0.6 + consistency * 0.3
                        + recency * 0.1), 3)
                if confidence < self.min_confidence:
                    continue
                suggestion = self._time_suggestion(
                    target, verb, json.loads(params_key), day_type,
                    median, cluster_days, rows, spread, confidence, now)
                if self._suppressed(suggestion):
                    continue
                out.append(suggestion)
        out.extend(self._sequence_suggestions(now))
        return sorted(out, key=lambda s: -s["confidence"])

    def _time_suggestion(self, target: str, verb: str,
                         params: dict[str, Any], day_type: str,
                         median_min: float, cluster_days: set[int],
                         rows: list, spread: float, confidence: float,
                         now: float) -> dict[str, Any]:
        at = _hhmm(median_min)
        days = sorted({wd for day, wd, _m, _e in rows
                       if day in cluster_days})
        sid = hashlib.sha256(
            f"time|{target}|{verb}|{_params_key(params)}|{day_type}|{at}"
            .encode()).hexdigest()[:12]
        # Drift: recent half vs older half of the supporting days.
        ordered = sorted(
            (day, minutes) for day, _wd, minutes, _e in rows
            if day in cluster_days)
        drift = None
        if len(ordered) >= 4:
            half = len(ordered) // 2
            old = statistics.median(m for _d, m in ordered[:half])
            recent = statistics.median(m for _d, m in ordered[half:])
            delta = ((recent - old + 720) % 1440) - 720
            if abs(delta) > 45:
                drift = {"shift_min": round(delta),
                         "recent_at": _hhmm(recent),
                         "older_at": _hhmm(old)}
        return {
            "id": sid, "kind": "time", "target": target, "verb": verb,
            "params": params, "at": at, "day_type": day_type,
            "days": days, "support_days": len(cluster_days),
            "spread_min": round(spread, 1), "confidence": confidence,
            "drift": drift,
            "evidence": f"{verb} {target} around {at} on "
                        f"{len(cluster_days)} {day_type}s "
                        f"(±{round(spread)} min)",
            "name": f"learned: {verb} {target} {at} {day_type}",
        }

    # ── sequence mining ──────────────────────────────────────────────
    def _sequence_suggestions(self, now: float) -> list[dict[str, Any]]:
        window = self.sequence_window_min * 60.0
        pairs: dict[tuple[str, str, str, str], dict[str, Any]] = {}
        first_counts: dict[tuple[str, str], set[int]] = {}
        events = self._events
        for i, first in enumerate(events):
            day = self._local(first.at)[0]
            first_counts.setdefault((first.target, first.verb),
                                    set()).add(day)
            for second in events[i + 1:]:
                if second.at - first.at > window:
                    break
                if (second.target, second.verb) == (first.target,
                                                    first.verb):
                    continue
                key = (first.target, first.verb, second.target,
                       second.verb)
                entry = pairs.setdefault(key, {"days": set(),
                                               "params": second.params,
                                               "gaps": []})
                entry["days"].add(day)
                entry["gaps"].append((second.at - first.at) / 60.0)
                break  # only the immediate follower counts
        out = []
        for (t1, v1, t2, v2), entry in pairs.items():
            support = len(entry["days"])
            if support < self.min_days:
                continue
            base_days = len(first_counts.get((t1, v1), set()))
            confidence = round(support / max(1, base_days), 3)
            if confidence < self.min_confidence:
                continue
            sid = hashlib.sha256(
                f"seq|{t1}|{v1}|{t2}|{v2}".encode()).hexdigest()[:12]
            suggestion = {
                "id": sid, "kind": "sequence",
                "after": {"target": t1, "verb": v1},
                "target": t2, "verb": v2, "params": entry["params"],
                "support_days": support, "confidence": confidence,
                "median_gap_min": round(
                    statistics.median(entry["gaps"]), 1),
                "evidence": f"{v2} {t2} follows {v1} {t1} within "
                            f"{self.sequence_window_min:g} min on "
                            f"{support} days",
                "name": f"learned: {v2} {t2} after {v1} {t1}",
            }
            if not self._suppressed(suggestion):
                out.append(suggestion)
        return out

    # ── feedback / install ───────────────────────────────────────────
    def _suppressed(self, suggestion: dict[str, Any]) -> bool:
        feedback = self._feedback.get(suggestion["id"])
        if not feedback or feedback["verdict"] != "rejected":
            return False
        # Rejection holds until support materially grows (+3 days).
        return suggestion["support_days"] < feedback["support_days"] + 3

    def feedback(self, suggestion_id: str, verdict: str, *,
                 now: float | None = None) -> dict[str, Any]:
        if verdict not in ("accepted", "rejected"):
            raise ValueError(f"unknown verdict {verdict!r}")
        current = {s["id"]: s for s in self.suggestions(now=now)}
        suggestion = current.get(suggestion_id)
        if suggestion is None:
            raise KeyError(f"no current suggestion {suggestion_id!r}")
        self._feedback[suggestion_id] = {
            "verdict": verdict,
            "support_days": suggestion["support_days"],
            "at": self._clock() if now is None else now}
        return {"id": suggestion_id, "verdict": verdict,
                "suggestion": suggestion}

    def to_routine(self, suggestion: dict[str, Any], *,
                   enabled: bool = False) -> Routine:
        """Suggestion → routine.  Disabled unless the owner enables;
        never pre-authorized (a learned habit is not owner consent
        for critical actions)."""
        if suggestion["kind"] == "time":
            trigger = Trigger(kind="time", at=suggestion["at"],
                              days=frozenset(suggestion["days"]))
        else:
            trigger = Trigger(kind="state",
                              target=suggestion["after"]["target"],
                              key="last_action",
                              equals=suggestion["after"]["verb"])
        return Routine(
            name=suggestion["name"], triggers=[trigger],
            actions=[Action(suggestion["target"], suggestion["verb"],
                            dict(suggestion.get("params", {})))],
            enabled=enabled, preauthorized=False)

    def install(self, engine: Any, suggestion_id: str, *,
                enabled: bool = False,
                now: float | None = None) -> dict[str, Any]:
        current = {s["id"]: s for s in self.suggestions(now=now)}
        suggestion = current.get(suggestion_id)
        if suggestion is None:
            raise KeyError(f"no current suggestion {suggestion_id!r}")
        routine = engine.add_routine(
            self.to_routine(suggestion, enabled=enabled))
        self._feedback[suggestion_id] = {
            "verdict": "accepted",
            "support_days": suggestion["support_days"],
            "at": self._clock() if now is None else now}
        return {"routine": routine.name, "enabled": routine.enabled,
                "preauthorized": routine.preauthorized,
                "suggestion": suggestion}

    def status(self, *, now: float | None = None) -> dict[str, Any]:
        return {"observed_actions": len(self._events),
                "suggestions": self.suggestions(now=now),
                "feedback": {k: v["verdict"]
                             for k, v in self._feedback.items()}}
