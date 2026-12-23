"""Verdict-store department: durable scam intelligence state.

Scoring was stateless: every assessment vanished, owner feedback
("that was actually fine" / "that was a scam") had nowhere to
land, and allow/block decisions for known senders/domains could
not persist.  This store is the durable memory: append-only
verdict journal (schema-versioned JSONL, rotation, corrupt-line
recovery), owner feedback labels with precision/recall truth
against past verdicts, and allow/block lists with owner override
— an owner allow always wins over a heuristic score, and that
override is recorded as owner decision, never as model success.

Privacy: verdict records store a hash of the assessed text by
default, not the text; flags/scores/indicators are kept so
campaign analysis can cluster without retaining message bodies.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any, Iterator, Mapping, Optional

__all__ = [
    "STORE_SCHEMA",
    "VerdictStore",
    "text_hash",
]

STORE_SCHEMA = 1
FEEDBACK_LABELS = ("scam", "legit", "unsure")


def _record(action: str, success: bool, *, detail: str = "",
            status: Optional[str] = None) -> None:
    """Department-learning hook, fail-open, true labels."""
    try:
        from ..department import record_outcome

        record_outcome(action, success, detail=detail, status=status)
    except Exception:  # noqa: BLE001 — fail-open by contract
        pass


def text_hash(text: str) -> str:
    """SHA-256 identity of assessed text (body not stored)."""
    return hashlib.sha256(
        (text or "").strip().lower().encode("utf-8")).hexdigest()


class VerdictStore:
    """Durable verdict journal + feedback + allow/block lists."""

    def __init__(self, directory: str | Path, *,
                 max_bytes: int = 10_000_000,
                 keep: int = 5) -> None:
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.journal_path = self.directory / "verdicts.jsonl"
        self.lists_path = self.directory / "lists.json"
        self.max_bytes = int(max_bytes)
        self.keep = int(keep)
        self._lock = threading.Lock()
        self.appended = 0
        self.rotations = 0
        self.recovery: list[str] = []
        self._allow: dict[str, dict[str, Any]] = {}
        self._block: dict[str, dict[str, Any]] = {}
        self._load_lists()

    # -- allow / block lists -------------------------------------------
    def _load_lists(self) -> None:
        if not self.lists_path.exists():
            return
        try:
            raw = json.loads(
                self.lists_path.read_text(encoding="utf-8"))
            self._allow = dict(raw.get("allow") or {})
            self._block = dict(raw.get("block") or {})
        except (OSError, ValueError, AttributeError) as exc:
            quarantine = self.directory / \
                f"lists.json.corrupt-{int(time.time())}"
            try:
                self.lists_path.rename(quarantine)
            except OSError:
                pass
            self.recovery.append(
                f"corrupt lists quarantined to {quarantine.name}: "
                f"{exc}; rebuilt empty")
            _record("scam_store_recover", False,
                    detail=self.recovery[-1], status="errored")

    def _save_lists_locked(self) -> None:
        payload = {"schema": STORE_SCHEMA, "allow": self._allow,
                   "block": self._block}
        tmp = self.directory / "lists.json.tmp"
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True),
                       encoding="utf-8")
        os.replace(tmp, self.lists_path)

    @staticmethod
    def _key(indicator: str) -> str:
        return indicator.strip().lower()

    def allow(self, indicator: str, *, reason: str = "") -> None:
        """Owner-allow an indicator (sender/domain/wallet/…)."""
        with self._lock:
            self._allow[self._key(indicator)] = {
                "reason": reason, "at_s": time.time()}
            self._block.pop(self._key(indicator), None)
            self._save_lists_locked()
        _record("scam_list_allow", True, detail=indicator[:80])

    def block(self, indicator: str, *, reason: str = "") -> None:
        """Owner-block an indicator."""
        with self._lock:
            self._block[self._key(indicator)] = {
                "reason": reason, "at_s": time.time()}
            self._allow.pop(self._key(indicator), None)
            self._save_lists_locked()
        _record("scam_list_block", True, detail=indicator[:80])

    def unlist(self, indicator: str) -> bool:
        """Remove an indicator from both lists."""
        with self._lock:
            removed = self._allow.pop(
                self._key(indicator), None) is not None
            removed = self._block.pop(
                self._key(indicator), None) is not None or removed
            if removed:
                self._save_lists_locked()
            return removed

    def list_verdict(self, indicator: str) -> Optional[str]:
        """``allow`` / ``block`` / None for an indicator."""
        key = self._key(indicator)
        with self._lock:
            if key in self._allow:
                return "allow"
            if key in self._block:
                return "block"
        return None

    def apply_lists(self, result: Mapping[str, Any],
                    indicators: Any) -> dict[str, Any]:
        """Fold owner lists into an assessment result.

        Owner allow wins over any heuristic score (recorded as
        owner override); owner block forces suspicious.  The
        original heuristic verdict is preserved in the record.
        """
        verdicts = {str(i): self.list_verdict(str(i))
                    for i in indicators}
        out = dict(result)
        out["list_verdicts"] = verdicts
        if "allow" in verdicts.values():
            out["heuristic_verdict"] = result.get("verdict")
            out["verdict"] = "ok"
            out["owner_override"] = "allow"
            _record("scam_owner_override", True,
                    detail="allow list override", status="denied")
        elif "block" in verdicts.values():
            out["heuristic_verdict"] = result.get("verdict")
            out["verdict"] = "suspicious"
            out["owner_override"] = "block"
            _record("scam_owner_override", True,
                    detail="block list override", status="denied")
        return out

    # -- verdict journal --------------------------------------------------
    def record_verdict(self, result: Mapping[str, Any], *,
                       text: str = "",
                       indicators: Any = ()) -> dict[str, Any]:
        """Append one assessment to the durable journal."""
        record = {
            "schema": STORE_SCHEMA,
            "at_s": time.time(),
            "text_hash": text_hash(text) if text else "",
            "verdict": result.get("verdict"),
            "score": result.get("score"),
            "flags": list(result.get("flags") or []),
            "kind": result.get("kind") or "message",
            "indicators": [str(i).lower() for i in indicators],
            "owner_override": result.get("owner_override", ""),
            "feedback": "",
        }
        self._append(record)
        return record

    def record_feedback(self, hash_value: str, label: str) -> bool:
        """Owner ground-truth label for a past verdict hash.

        Appends a feedback record (journal stays append-only);
        returns False for an unknown label — loud, not silent.
        """
        if label not in FEEDBACK_LABELS:
            _record("scam_feedback", False,
                    detail=f"unknown label {label!r}",
                    status="errored")
            return False
        self._append({
            "schema": STORE_SCHEMA, "at_s": time.time(),
            "text_hash": hash_value, "feedback": label,
            "verdict": "", "flags": [], "indicators": [],
        })
        _record("scam_feedback", True,
                detail=f"label={label} hash={hash_value[:12]}")
        return True

    def _append(self, record: dict[str, Any]) -> None:
        line = json.dumps(record, sort_keys=True) + "\n"
        with self._lock:
            self._rotate_locked(len(line.encode("utf-8")))
            with self.journal_path.open(
                    "a", encoding="utf-8") as handle:
                handle.write(line)
                handle.flush()
            self.appended += 1

    def _rotate_locked(self, incoming_bytes: int) -> None:
        if self.max_bytes <= 0 or not self.journal_path.exists():
            return
        try:
            size = self.journal_path.stat().st_size
        except OSError:
            return
        if size == 0 or size + incoming_bytes <= self.max_bytes:
            return
        index = 1
        while self.journal_path.with_name(
                f"{self.journal_path.name}.{index}").exists():
            index += 1
        if self.keep > 0 and index > self.keep:
            oldest = self.journal_path.with_name(
                f"{self.journal_path.name}.{self.keep}")
            try:
                oldest.unlink()
            except OSError as exc:
                self.recovery.append(f"rotation unlink: {exc}")
            for n in range(self.keep - 1, 0, -1):
                src = self.journal_path.with_name(
                    f"{self.journal_path.name}.{n}")
                if src.exists():
                    src.rename(self.journal_path.with_name(
                        f"{self.journal_path.name}.{n + 1}"))
            index = 1
        self.journal_path.rename(self.journal_path.with_name(
            f"{self.journal_path.name}.{index}"))
        self.rotations += 1

    def _files_oldest_first(self) -> list[Path]:
        rotated = []
        index = 1
        while True:
            candidate = self.journal_path.with_name(
                f"{self.journal_path.name}.{index}")
            if not candidate.exists():
                break
            rotated.append(candidate)
            index += 1
        return list(reversed(rotated)) + \
            ([self.journal_path] if self.journal_path.exists()
             else [])

    def records(self) -> Iterator[dict[str, Any]]:
        """Stream journal records; corruption is reported."""
        for file_path in self._files_oldest_first():
            try:
                handle = file_path.open(encoding="utf-8")
            except OSError as exc:
                self.recovery.append(f"unreadable {file_path}: {exc}")
                continue
            with handle:
                for line_no, line in enumerate(handle, 1):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        record = json.loads(line)
                    except ValueError:
                        self.recovery.append(
                            f"corrupt line {file_path.name}:{line_no}")
                        continue
                    if isinstance(record, dict):
                        yield record

    # -- truth from feedback ------------------------------------------------
    def stats(self) -> dict[str, Any]:
        """Verdict/feedback truth: counts, precision, recall.

        Precision/recall are computed only over owner-labelled
        verdicts (suspicious/review = predicted scam); with no
        labels they are ``None`` — unverified, never invented.
        """
        verdicts: dict[str, dict[str, Any]] = {}
        feedback: dict[str, str] = {}
        flag_counts: Counter[str] = Counter()
        verdict_counts: Counter[str] = Counter()
        for record in self.records():
            if record.get("feedback"):
                feedback[record["text_hash"]] = record["feedback"]
            elif record.get("verdict"):
                verdict_counts[record["verdict"]] += 1
                flag_counts.update(record.get("flags") or [])
                if record.get("text_hash"):
                    verdicts[record["text_hash"]] = record
        tp = fp = fn = tn = 0
        for hash_value, label in feedback.items():
            if label == "unsure" or hash_value not in verdicts:
                continue
            predicted_scam = verdicts[hash_value]["verdict"] in (
                "suspicious", "review")
            if label == "scam" and predicted_scam:
                tp += 1
            elif label == "scam":
                fn += 1
            elif predicted_scam:
                fp += 1
            else:
                tn += 1
        labelled = tp + fp + fn + tn
        return {
            "schema": STORE_SCHEMA,
            "directory": str(self.directory),
            "verdicts": dict(sorted(verdict_counts.items())),
            "top_flags": dict(flag_counts.most_common(20)),
            "feedback_labels": len(feedback),
            "labelled_verdicts": labelled,
            "precision": round(tp / (tp + fp), 4)
            if tp + fp else None,
            "recall": round(tp / (tp + fn), 4)
            if tp + fn else None,
            "confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
            "allow_list": len(self._allow),
            "block_list": len(self._block),
            "rotations": self.rotations,
            "recovery": list(self.recovery),
        }
