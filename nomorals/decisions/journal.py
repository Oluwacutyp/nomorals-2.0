"""Decision journal — calibrate the OWNER's life, not system routing.

``nomorals/cognition/calibration.py`` calibrates *models* (per
task/model confidence). This module calibrates the *owner*: the
decisions they actually make — what they chose, what they predicted
would happen, what actually happened — so the owner learns how good
their own judgement is.

Design rules:

* **Honest emptiness.** No resolved decisions → accuracy, mean
  confidence, and Brier are ``None``, and the summary sentence is
  ``None`` — never 0%. 0% would claim "you are always wrong" on zero
  evidence; ``None`` says "no data yet".
* **Predictions are recorded BEFORE outcomes.** ``record()`` takes the
  prediction; ``resolve()`` takes the outcome. A decision resolved
  without a prediction still counts for outcome stats, just not for
  calibration.
* **Outcomes are append-only history.** Resolving twice appends a
  revision to ``history``; the latest revision is the current outcome.
  The journal never silently rewrites what the owner first recorded.
* **Calibration is descriptive, not moral.** The journal reports the
  gap between confidence and accuracy (over/under-confident) and the
  per-confidence-bucket hit rates, so the owner can see *where* their
  judgement is off — e.g. "your 90%-sure calls land 60% of the time".
* **Universal.** Decisions are free text in any language; the journal
  never parses or judges the content, only the numbers the owner
  supplied. Timezones are the caller's (epoch seconds in, epoch out).

Example::

    >>> journal = DecisionJournal()
    >>> d = journal.record(decision="Ship the trading bot",
    ...                    context="Backtests look strong, but live is untested.",
    ...                    options=["Ship now", "Paper-trade a month", "Kill it"],
    ...                    chosen="Paper-trade a month",
    ...                    prediction="Paper trading will reveal one real bug.",
    ...                    confidence=0.7)
    >>> journal.resolve(d.id, outcome="Paper trading found two bugs.",
    ...                 success=True).status
    'resolved'
    >>> journal.calibration_sentence()
    'Your predictions have been 100% accurate across 1 resolved decision (mean confidence 70% — underconfident).'

Only the standard library is imported (see the layering note in
:mod:`nomorals.commitments.ledger`).

Wave 224 root-fixes: a corrupt store is named (``store_corrupt``)
and quarantined by name on the next write, never silently emptied;
garbage/duplicate rows are dropped and counted, never coerced
(a bare-string ``options`` is not char-split, ``"false"`` success
is not truthy, confidence 0 is real); a symlinked store is
refused; saves are atomic and raise, with in-memory rollback, so
a failed write never reports success or leaves partial state.
"""

from __future__ import annotations

import hashlib
import math
import time
from dataclasses import dataclass, field
from typing import Any

from ._store import StoreState, load_store, save_store, store_symlink

__all__ = [
    "Decision",
    "OutcomeRevision",
    "DecisionJournal",
    "CONFIDENCE_BUCKETS",
]


#: Confidence buckets for the calibration table: (label, low, high).
CONFIDENCE_BUCKETS = (
    ("50–60%", 0.50, 0.60),
    ("60–70%", 0.60, 0.70),
    ("70–80%", 0.70, 0.80),
    ("80–90%", 0.80, 0.90),
    ("90–100%", 0.90, 1.01),
)

def _text(value: Any, name: str, *, required: bool = False) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string")
    if required and not value.strip():
        raise ValueError(f"{name} must not be blank")
    return value


def _text_list(value: Any, name: str) -> list[str]:
    """A list/tuple of strings — a bare string is never char-split."""
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        raise ValueError(f"{name} must be a list of strings")
    out = []
    for item in value:
        if not isinstance(item, str):
            raise ValueError(f"{name} must be a list of strings")
        if item.strip():
            out.append(item.strip())
    return out


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(float(value)):
        raise ValueError(f"{name} must be a finite number")
    return float(value)


def _opt_number(value: Any, name: str) -> float | None:
    return None if value is None else _number(value, name)


def _row_text(row: dict, name: str, default: str = "") -> str:
    value = row.get(name, default)
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string")
    return value


@dataclass
class OutcomeRevision:
    """One recorded outcome (append-only — revisions never overwrite)."""

    ts: float
    outcome: str
    success: bool | None  # True / False / None (resolved, no verdict)
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"ts": self.ts, "outcome": self.outcome,
                "success": self.success, "note": self.note}

    @classmethod
    def from_dict(cls, row: dict[str, Any]) -> OutcomeRevision:
        if not isinstance(row, dict):
            raise ValueError("history row must be an object")
        success = row.get("success")
        if success is not None and not isinstance(success, bool):
            # "false"/0/1 in a stored row is garbage, never truthy.
            raise ValueError("success must be a boolean or null")
        return cls(ts=_number(row.get("ts", 0.0), "ts"),
                   outcome=_row_text(row, "outcome"),
                   success=success,
                   note=_row_text(row, "note"))


@dataclass
class Decision:
    """One decision: what was chosen, what was predicted, what happened."""

    id: str
    decision: str
    context: str = ""
    options: list[str] = field(default_factory=list)
    chosen: str = ""
    prediction: str = ""
    predicted_outcome: str = ""
    confidence: float | None = None  # 0..1, None = "no number given"
    stakes: str = ""  # free text: "low" / "high" / "irreversible" …
    tags: list[str] = field(default_factory=list)
    status: str = "open"  # open | resolved
    created_at: float = field(default_factory=time.time)
    resolved_at: float | None = None
    history: list[OutcomeRevision] = field(default_factory=list)

    # ── derived ──────────────────────────────────────────────────
    @property
    def outcome(self) -> str:
        return self.history[-1].outcome if self.history else ""

    @property
    def outcome_success(self) -> bool | None:
        return self.history[-1].success if self.history else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "decision": self.decision,
            "context": self.context, "options": list(self.options),
            "chosen": self.chosen, "prediction": self.prediction,
            "predicted_outcome": self.predicted_outcome,
            "confidence": self.confidence, "stakes": self.stakes,
            "tags": list(self.tags), "status": self.status,
            "created_at": self.created_at, "resolved_at": self.resolved_at,
            "history": [h.to_dict() for h in self.history],
        }

    @classmethod
    def from_dict(cls, row: dict[str, Any]) -> Decision:
        if not isinstance(row, dict):
            raise ValueError("decision row must be an object")
        did = _row_text(row, "id").strip()
        decision = _row_text(row, "decision")
        if not did or not decision.strip():
            raise ValueError("decision row needs id and decision")
        confidence = _opt_number(row.get("confidence"), "confidence")
        if confidence is not None and not 0.0 <= confidence <= 1.0:
            raise ValueError("confidence must be in [0, 1]")
        status = _row_text(row, "status", "open")
        if status not in ("open", "resolved"):
            raise ValueError("status must be open or resolved")
        history_raw = row.get("history") or []
        if isinstance(history_raw, str) \
                or not isinstance(history_raw, list):
            raise ValueError("history must be a list")
        return cls(
            id=did,
            decision=decision,
            context=_row_text(row, "context"),
            options=_text_list(row.get("options"), "options"),
            chosen=_row_text(row, "chosen"),
            prediction=_row_text(row, "prediction"),
            predicted_outcome=_row_text(row, "predicted_outcome"),
            confidence=confidence,
            stakes=_row_text(row, "stakes"),
            tags=_text_list(row.get("tags"), "tags"),
            status=status,
            created_at=_number(row.get("created_at", 0.0),
                               "created_at"),
            resolved_at=_opt_number(row.get("resolved_at"),
                                    "resolved_at"),
            history=[OutcomeRevision.from_dict(h)
                     for h in history_raw],
        )


class DecisionJournal:
    """The owner's decision record + calibration. JSON-backed, optional."""

    def __init__(self, path: str | None = None) -> None:
        if path is not None and (not isinstance(path, str)
                                 or not path.strip()):
            raise ValueError("journal path must be a non-blank string")
        self.path = path.strip() if isinstance(path, str) else None
        self.decisions: dict[str, Decision] = {}
        self._state = StoreState()
        if self.path:
            self._load()

    # ── store state (named, never echoed as a path) ──────────────
    @property
    def store_corrupt(self) -> bool:
        return self._state.corrupt

    @property
    def store_symlink(self) -> bool:
        return store_symlink(self.path) or self._state.symlink

    @property
    def store_exists(self) -> bool:
        return self._state.exists

    @property
    def dropped_rows(self) -> int:
        return self._state.dropped_rows

    @property
    def quarantined_name(self) -> str | None:
        return self._state.quarantined_name

    # ── persistence ──────────────────────────────────────────────
    def _load(self) -> None:
        raw = load_store(self.path, self._state)
        if raw is None:
            return
        rows = raw.get("decisions")
        if rows is None:
            rows = []
        if isinstance(rows, str) or not isinstance(rows, list):
            self._state.corrupt = True
            return
        for row in rows:
            try:
                decision = Decision.from_dict(row)
            except (TypeError, ValueError):
                self._state.dropped_rows += 1
                continue
            if decision.id in self.decisions:
                # Duplicate id: first wins, the rest counted.
                self._state.dropped_rows += 1
                continue
            self.decisions[decision.id] = decision

    def _save(self) -> None:
        """Atomic save; raises (symlink refused, IO named by caller)."""
        save_store(self.path,
                   {"decisions": [d.to_dict()
                                  for d in self.decisions.values()]},
                   self._state)

    def _snapshot(self) -> dict[str, Decision]:
        return {did: Decision.from_dict(d.to_dict())
                for did, d in self.decisions.items()}

    # ── intake ───────────────────────────────────────────────────
    def record(self, *, decision: str, context: str = "",
               options: list[str] | None = None, chosen: str = "",
               prediction: str = "", predicted_outcome: str = "",
               confidence: float | None = None, stakes: str = "",
               tags: list[str] | None = None,
               ts: float | None = None) -> Decision:
        """Record a decision WITH its prediction, before the outcome.

        ``confidence`` must be in [0, 1] when given (0 is real,
        never dropped; ``"false"``/True/NaN refuse). The id is
        deterministic on (decision, timestamp) so re-recording the
        same decision at the same time does not duplicate it.
        Validation runs before the store is touched; a failed save
        rolls the in-memory journal back and raises.
        """
        decision = _text(decision, "decision", required=True).strip()
        context = _text(context, "context")
        chosen = _text(chosen, "chosen")
        prediction = _text(prediction, "prediction")
        predicted_outcome = _text(predicted_outcome,
                                  "predicted_outcome")
        stakes = _text(stakes, "stakes")
        clean_options = _text_list(options, "options")
        clean_tags = _text_list(tags, "tags")
        if confidence is not None:
            confidence = _number(confidence, "confidence")
            if not 0.0 <= confidence <= 1.0:
                raise ValueError("confidence must be in [0, 1]")
        now = _number(ts, "ts") if ts is not None else time.time()
        digest_src = f"{decision}|{chosen}|{now}"
        did = "dc-" + hashlib.sha1(
            digest_src.encode("utf-8")).hexdigest()[:12]
        if did in self.decisions:
            return self.decisions[did]
        entry = Decision(
            id=did, decision=decision, context=context,
            options=clean_options, chosen=chosen,
            prediction=prediction,
            predicted_outcome=predicted_outcome,
            confidence=confidence, stakes=stakes,
            tags=clean_tags, created_at=now)
        snapshot = self._snapshot()
        self.decisions[did] = entry
        try:
            self._save()
        except BaseException:
            self.decisions = snapshot
            raise
        return entry

    def resolve(self, decision_id: str, *, outcome: str,
                success: bool | None = None, note: str = "",
                ts: float | None = None) -> Decision:
        """Record what actually happened. Appends a revision; never
        rewrites the previously recorded outcome. ``success`` is a
        real boolean or None — ``"false"``/0/1 refuse."""
        if not isinstance(decision_id, str) or not decision_id.strip():
            raise ValueError("decision_id must be a non-blank string")
        outcome = _text(outcome, "outcome")
        note = _text(note, "note")
        if success is not None and not isinstance(success, bool):
            raise ValueError("success must be a boolean or null")
        now = _number(ts, "ts") if ts is not None else time.time()
        entry = self.decisions.get(decision_id.strip())
        if entry is None:
            raise KeyError("unknown decision")
        snapshot = self._snapshot()
        entry.history.append(OutcomeRevision(
            ts=now, outcome=outcome, success=success, note=note))
        entry.status = "resolved"
        entry.resolved_at = now
        try:
            self._save()
        except BaseException:
            self.decisions = snapshot
            raise
        return self.decisions[entry.id]

    def get(self, decision_id: str) -> Decision | None:
        return self.decisions.get(decision_id)

    def open_decisions(self, tag: str | None = None) -> list[Decision]:
        if tag is not None and not isinstance(tag, str):
            raise ValueError("tag must be a string")
        rows = [d for d in self.decisions.values() if d.status == "open"]
        if tag is not None:
            rows = [d for d in rows if tag in d.tags]
        return sorted(rows, key=lambda d: d.created_at)

    def resolved(self, since: float | None = None,
                 until: float | None = None) -> list[Decision]:
        since = _opt_number(since, "since")
        until = _opt_number(until, "until")
        rows = [d for d in self.decisions.values()
                if d.status == "resolved"]
        if since is not None:
            rows = [d for d in rows if (d.resolved_at or 0.0) >= since]
        if until is not None:
            rows = [d for d in rows if (d.resolved_at or 0.0) < until]
        return sorted(rows, key=lambda d: d.resolved_at or 0.0)

    # ── calibration ──────────────────────────────────────────────
    def calibration(self, since: float | None = None,
                    until: float | None = None) -> dict[str, Any]:
        """Predicted vs actual, honestly.

        ``accuracy`` / ``mean_confidence`` / ``brier`` are ``None``
        with no usable data — never 0%. ``accuracy`` counts only
        resolutions with a True/False verdict; ``brier`` counts only
        resolutions with both a confidence and a verdict.
        """
        rows = self.resolved(since, until)
        verdicts = [d for d in rows if d.outcome_success is not None]
        scored = [d for d in verdicts if d.confidence is not None]
        accuracy = (sum(1 for d in verdicts if d.outcome_success) / len(verdicts)
                    if verdicts else None)
        mean_conf = (sum(d.confidence for d in scored) / len(scored)
                     if scored else None)
        brier = None
        if scored:
            total = sum((d.confidence - (1.0 if d.outcome_success else 0.0)) ** 2
                        for d in scored)
            brier = total / len(scored)
        gap = (mean_conf - accuracy) if (mean_conf is not None
                                         and accuracy is not None) else None
        buckets: list[dict[str, Any]] = []
        for label, low, high in CONFIDENCE_BUCKETS:
            bucket = [d for d in scored if low <= d.confidence < high]
            bucket_verdicts = [d for d in bucket
                               if d.outcome_success is not None]
            buckets.append({
                "bucket": label, "n": len(bucket_verdicts),
                "hit_rate": (sum(1 for d in bucket_verdicts
                                 if d.outcome_success) / len(bucket_verdicts)
                             if bucket_verdicts else None),
            })
        return {
            "n_resolved": len(rows),
            "n_with_verdict": len(verdicts),
            "n_scored": len(scored),
            "accuracy": accuracy,
            "mean_confidence": mean_conf,
            "brier": brier,
            "calibration_gap": gap,
            "verdict": ("overconfident" if gap is not None and gap > 0.05
                        else "underconfident" if gap is not None and gap < -0.05
                        else "well-calibrated" if gap is not None else None),
            "buckets": buckets,
        }

    def calibration_sentence(self, since: float | None = None,
                             until: float | None = None) -> str | None:
        """Plain words: ``Your predictions have been 70% accurate.``

        ``None`` when there is nothing to calibrate — the caller must
        render "no data yet", not a fabricated percentage.
        """
        stats = self.calibration(since, until)
        if stats["n_with_verdict"] == 0 or stats["accuracy"] is None:
            return None
        n = stats["n_with_verdict"]
        base = (f"Your predictions have been {stats['accuracy']:.0%} "
                f"accurate across {n} resolved decision"
                f"{'s' if n != 1 else ''}")
        if stats["mean_confidence"] is not None:
            base += (f" (mean confidence {stats['mean_confidence']:.0%} — "
                     f"{stats['verdict']})")
        return base + "."

    # ── review ───────────────────────────────────────────────────
    def review(self, period: str = "weekly",
               now: float | None = None) -> dict[str, Any]:
        """Weekly / monthly summary: what was decided, what landed.

        ``period`` is ``"weekly"`` (last 7 days) or ``"monthly"``
        (last 30 days), measured on resolution time. Open decisions
        are always listed in full — they are the review's real payload.
        """
        if period not in ("weekly", "monthly"):
            raise ValueError("period must be weekly or monthly")
        now = _number(now, "now") if now is not None else time.time()
        window = 7 * 86400 if period == "weekly" else 30 * 86400
        since = now - window
        stats = self.calibration(since, now)
        recent = self.resolved(since, now)
        by_tag: dict[str, dict[str, int]] = {}
        for decision in recent:
            for tag in decision.tags or ["untagged"]:
                bucket = by_tag.setdefault(
                    tag, {"resolved": 0, "success": 0})
                bucket["resolved"] += 1
                if decision.outcome_success:
                    bucket["success"] += 1
        return {
            "period": period,
            "since": since, "until": now,
            "calibration": stats,
            "calibration_sentence": self.calibration_sentence(since, now),
            "resolved_this_period": [
                {"id": d.id, "decision": d.decision, "chosen": d.chosen,
                 "outcome": d.outcome, "success": d.outcome_success,
                 "confidence": d.confidence}
                for d in recent],
            "open_decisions": [
                {"id": d.id, "decision": d.decision, "chosen": d.chosen,
                 "confidence": d.confidence, "created_at": d.created_at,
                 "stakes": d.stakes}
                for d in self.open_decisions()],
            "by_tag": by_tag,
        }

    def render_review(self, period: str = "weekly",
                      now: float | None = None) -> str:
        """Owner-facing text for :meth:`review` — honest when empty."""
        data = self.review(period, now)
        lines = [f"🧭 Decision review ({period})"]
        if data["calibration_sentence"]:
            lines.append(data["calibration_sentence"])
        else:
            lines.append("No resolved decisions this period — "
                         "nothing to calibrate yet.")
        if data["resolved_this_period"]:
            lines.append(f"Resolved: {len(data['resolved_this_period'])}")
            for row in data["resolved_this_period"]:
                mark = ("✅" if row["success"] is True
                        else "❌" if row["success"] is False else "❔")
                lines.append(f"  {mark} {row['decision']} → {row['chosen']}"
                             f" — {row['outcome'] or 'no outcome noted'}")
        if data["open_decisions"]:
            lines.append(f"Still open: {len(data['open_decisions'])}")
            for row in data["open_decisions"]:
                lines.append(f"  ⏳ {row['decision']} → {row['chosen'] or 'undecided'}")
        return "\n".join(lines)
