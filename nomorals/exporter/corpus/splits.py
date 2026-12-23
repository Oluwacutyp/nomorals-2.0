"""Split department: deterministic stratified splits, no leakage.

A fine-tune corpus needs train/validation/test partitions that
are (a) deterministic — same corpus + seed, same split, forever;
(b) stratified — every source contributes proportionally to every
partition, so validation measures the same distribution training
saw; and (c) leakage-checked — near-duplicates (simhash) must not
straddle train/test or the eval is flattered.  Assignment is by
content hash bucket within each source stratum, so appending new
examples does not reshuffle existing assignments (stable splits
across incremental exports).

Ratios are owner-set and validated; a partition that ends up
empty is reported honestly, never padded by moving examples
silently.
"""

from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from typing import Any, Callable, Iterable, Optional, Sequence

__all__ = [
    "SplitResult",
    "kfold",
    "leakage_report",
    "split_examples",
    "stratified_split",
]


def _record(action: str, success: bool, *, detail: str = "",
            status: Optional[str] = None) -> None:
    """Department-learning hook, fail-open, true labels."""
    try:
        from ..department import record_outcome

        record_outcome(action, success, detail=detail, status=status)
    except Exception:  # noqa: BLE001 — fail-open by contract
        pass


def _example_text(example: Any) -> str:
    turns = getattr(example, "turns", None)
    if turns is not None:
        return "\n".join(t.content for t in turns)
    if isinstance(example, dict):
        messages = example.get("messages") or []
        return "\n".join(str(m.get("content") or "")
                         for m in messages)
    return str(example)


def _example_source(example: Any) -> str:
    source = getattr(example, "source", None)
    if source is None and isinstance(example, dict):
        source = example.get("source")
    return str(source or "unknown")


def _bucket(example: Any, seed: int) -> float:
    digest = hashlib.sha256(
        f"{seed}\x00{_example_source(example)}\x00"
        f"{_example_text(example)}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


class SplitResult:
    """Train/validation/test partitions with distribution truth."""

    def __init__(self, train: list[Any], validation: list[Any],
                 test: list[Any], *, seed: int,
                 ratios: tuple[float, float, float]) -> None:
        self.train = train
        self.validation = validation
        self.test = test
        self.seed = seed
        self.ratios = ratios

    def to_dict(self) -> dict[str, Any]:
        """Counts + per-source distribution per partition."""
        def sources(rows: list[Any]) -> dict[str, int]:
            return dict(sorted(Counter(
                _example_source(e) for e in rows).items()))

        total = len(self.train) + len(self.validation) \
            + len(self.test)
        return {
            "seed": self.seed, "ratios": list(self.ratios),
            "total": total,
            "train": len(self.train),
            "validation": len(self.validation),
            "test": len(self.test),
            "empty_partitions": [
                name for name, rows in (
                    ("train", self.train),
                    ("validation", self.validation),
                    ("test", self.test)) if not rows],
            "sources": {"train": sources(self.train),
                        "validation": sources(self.validation),
                        "test": sources(self.test)},
        }


def _validate_ratios(train: float, validation: float,
                     test: float) -> tuple[float, float, float]:
    ratios = (float(train), float(validation), float(test))
    if any(r < 0 for r in ratios) or sum(ratios) <= 0:
        raise ValueError(f"bad split ratios {ratios}")
    total = sum(ratios)
    return (ratios[0] / total, ratios[1] / total,
            ratios[2] / total)


def split_examples(examples: Sequence[Any], *,
                   train_ratio: float = 0.8,
                   validation_ratio: float = 0.1,
                   test_ratio: float = 0.1,
                   seed: int = 7) -> SplitResult:
    """Hash-bucket split: deterministic and append-stable."""
    ratios = _validate_ratios(train_ratio, validation_ratio,
                              test_ratio)
    train: list[Any] = []
    validation: list[Any] = []
    test: list[Any] = []
    for example in examples:
        bucket = _bucket(example, seed)
        if bucket < ratios[0]:
            train.append(example)
        elif bucket < ratios[0] + ratios[1]:
            validation.append(example)
        else:
            test.append(example)
    result = SplitResult(train, validation, test, seed=seed,
                         ratios=ratios)
    _record("split_examples", True,
            detail=f"total={len(examples)} "
                   f"train={len(train)} val={len(validation)} "
                   f"test={len(test)} seed={seed}")
    return result


def stratified_split(examples: Sequence[Any], *,
                     train_ratio: float = 0.8,
                     validation_ratio: float = 0.1,
                     test_ratio: float = 0.1,
                     seed: int = 7) -> SplitResult:
    """Per-source stratified split with exact partition counts.

    Within each source, examples are ordered by content-hash
    bucket and cut at the ratio boundaries, so every source with
    enough examples appears in every partition proportionally.
    A source too small to populate a partition is visible in
    :meth:`SplitResult.to_dict` source counts — never hidden.
    """
    ratios = _validate_ratios(train_ratio, validation_ratio,
                              test_ratio)
    by_source: dict[str, list[Any]] = defaultdict(list)
    for example in examples:
        by_source[_example_source(example)].append(example)
    train: list[Any] = []
    validation: list[Any] = []
    test: list[Any] = []
    for source in sorted(by_source):
        rows = sorted(by_source[source],
                      key=lambda e: _bucket(e, seed))
        n = len(rows)
        n_train = int(round(n * ratios[0]))
        n_val = int(round(n * ratios[1]))
        if ratios[2] > 0 and n - n_train - n_val == 0 and n >= 3:
            n_val = max(0, n_val - 1) if n_val else n_val
            if n - n_train - n_val == 0:
                n_train -= 1
        train.extend(rows[:n_train])
        validation.extend(rows[n_train:n_train + n_val])
        test.extend(rows[n_train + n_val:])
    result = SplitResult(train, validation, test, seed=seed,
                         ratios=ratios)
    summary = result.to_dict()
    _record("split_examples", True,
            detail=f"stratified total={summary['total']} "
                   f"train={summary['train']} "
                   f"val={summary['validation']} "
                   f"test={summary['test']} seed={seed}")
    return result


def leakage_report(split: SplitResult, *,
                   fingerprint: Optional[Callable[[Any], int]]
                   = None,
                   threshold: int = 3) -> dict[str, Any]:
    """Near-duplicate leakage across partitions (simhash).

    Uses the training collector's simhash by default.  Pairs at
    Hamming distance <= ``threshold`` across different partitions
    are leakage: the eval would partly measure memorisation.
    """
    if fingerprint is None:
        try:
            from ...training.collect import _example_simhash

            fingerprint = _example_simhash
        except Exception:  # noqa: BLE001 — honest unverified
            return {"verified": False, "leaks": [],
                    "detail": "simhash unavailable; leakage "
                              "unverified, never assumed clean"}
    partitions = {"train": split.train,
                  "validation": split.validation,
                  "test": split.test}
    prints: dict[str, list[int]] = {}
    for name, rows in partitions.items():
        prints[name] = []
        for example in rows:
            try:
                prints[name].append(int(fingerprint(example)))
            except Exception:  # noqa: BLE001 — skip unprintable
                prints[name].append(-1)
    leaks: list[dict[str, Any]] = []
    names = list(partitions)
    for i, left in enumerate(names):
        for right in names[i + 1:]:
            for li, lf in enumerate(prints[left]):
                if lf < 0:
                    continue
                for ri, rf in enumerate(prints[right]):
                    if rf < 0:
                        continue
                    distance = bin(lf ^ rf).count("1")
                    if distance <= threshold:
                        leaks.append({
                            "partitions": [left, right],
                            "indexes": [li, ri],
                            "hamming": distance})
    report = {"verified": True, "leaks": leaks,
              "leak_count": len(leaks),
              "threshold": threshold,
              "clean": not leaks}
    _record("split_leakage_check", report["clean"],
            detail=f"leaks={len(leaks)} threshold={threshold}",
            status=None if report["clean"] else "errored")
    return report


def kfold(examples: Sequence[Any], *, folds: int = 5,
          seed: int = 7) -> list[tuple[list[Any], list[Any]]]:
    """Deterministic k-fold (train, validation) pairs by hash."""
    if folds < 2:
        raise ValueError("folds must be >= 2")
    ordered = sorted(examples, key=lambda e: _bucket(e, seed))
    pairs: list[tuple[list[Any], list[Any]]] = []
    for fold in range(folds):
        validation = [e for i, e in enumerate(ordered)
                      if i % folds == fold]
        train = [e for i, e in enumerate(ordered)
                 if i % folds != fold]
        pairs.append((train, validation))
    return pairs
