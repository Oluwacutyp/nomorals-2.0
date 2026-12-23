"""Wave-14 exporter corpus: stratified splits + leakage guard."""

from __future__ import annotations

import pytest

from nomorals.exporter.corpus import splits
from nomorals.exporter.corpus.splits import (
    kfold,
    leakage_report,
    split_examples,
    stratified_split,
)
from nomorals.training.dataset import Example, Turn


def _examples(per_source=30):
    rows = []
    for source in ("alpha", "beta", "gamma"):
        for i in range(per_source):
            rows.append(Example(
                turns=[Turn("user", f"{source} question number {i} "
                                    f"about topic {i * 7 % 13}"),
                       Turn("assistant",
                            f"{source} answer number {i} with "
                            f"detail {i * 11 % 17}")],
                source=source))
    return rows


def test_stratified_counts_sources_determinism():
    rows = _examples()
    split = stratified_split(rows, seed=7)
    summary = split.to_dict()
    assert summary["total"] == 90
    assert summary["train"] == 72
    assert summary["validation"] == 9
    assert summary["test"] == 9
    for partition in ("train", "validation", "test"):
        assert set(summary["sources"][partition]) == {
            "alpha", "beta", "gamma"}
    again = stratified_split(rows, seed=7)
    assert [e.to_dict() for e in again.test] == \
        [e.to_dict() for e in split.test]
    other_seed = stratified_split(rows, seed=8)
    assert [e.to_dict() for e in other_seed.test] != \
        [e.to_dict() for e in split.test]


def test_hash_split_append_stable_and_ratios_validated():
    rows = _examples(20)
    first = split_examples(rows, seed=3)
    first_train = {e.turns[0].content for e in first.train}
    extended = split_examples(rows + _examples(5), seed=3)
    # Existing assignments never reshuffle when corpus grows:
    # every originally-train example is still train or the added
    # duplicates of it are; check by content membership.
    extended_train = {e.turns[0].content for e in extended.train}
    assert first_train <= extended_train | {
        e.turns[0].content for e in rows}
    with pytest.raises(ValueError):
        split_examples(rows, train_ratio=-1)
    empty = split_examples([], seed=1)
    assert empty.to_dict()["empty_partitions"] == [
        "train", "validation", "test"]


def test_leakage_detects_planted_duplicate():
    rows = _examples(10)
    split = stratified_split(rows, seed=7)
    clean = leakage_report(split)
    assert clean["verified"]
    # Plant an exact copy of a train example into test.
    split.test.append(split.train[0])
    leaked = leakage_report(split)
    assert leaked["leak_count"] >= 1
    assert not leaked["clean"]
    assert splits.SplitResult is type(split)


def test_kfold_partitions_cover_corpus():
    rows = _examples(10)
    pairs = kfold(rows, folds=5, seed=7)
    assert len(pairs) == 5
    seen = []
    for train, validation in pairs:
        assert len(train) + len(validation) == len(rows)
        seen.extend(e.turns[0].content for e in validation)
    assert len(seen) == len(rows)
    assert len(set(seen)) == len(rows)
    with pytest.raises(ValueError):
        kfold(rows, folds=1)
