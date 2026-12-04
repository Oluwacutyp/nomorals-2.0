"""Outcome steward — a lost claim race must not kill the sweep.

2026-12-04: the durable "outcome steward sweep" job failed with
"case oc-... moved under the claim — re-read and retry". Two runs
(one still investigating, the next cycle's run_pending) claimed the
same case; the generation fence did its job, but nothing caught
StaleCaseGeneration, so the exception killed the whole cycle instead
of skipping the one contested case. The sweep must record the case
as claimed-elsewhere and carry on with the rest.
"""

from __future__ import annotations

import threading
import unittest
from unittest import mock

from nomorals.agents.outcome_cases import (
    OutcomeCaseStore,
    StaleCaseGeneration,
)
from nomorals.agents.outcome_steward import OutcomeSteward
from nomorals.core.jobs import JobRegistry
from nomorals.storage.db import Database


def _db() -> Database:
    db = Database(":memory:")
    db.migrate()
    return db


def _open(store: OutcomeCaseStore, key: str):
    case, _created = store.open_case(
        domain="missions", kind="stalled", subject=f"mission {key}",
        subject_key=f"mission-{key}", reason="stalled",
        detail={}, actor="test")
    return case


class StewardRaceTests(unittest.TestCase):
    def test_concurrent_claims_fence_the_loser(self) -> None:
        """Two runs claiming the same case at once: one wins, one
        gets StaleCaseGeneration. The barrier forces both reads to
        land before either write, so the race is real, not luck."""
        store = OutcomeCaseStore(_db())
        case = _open(store, "race")
        barrier = threading.Barrier(2)
        orig_read = store._case_or_raise

        def _read(case_id: str):
            found = orig_read(case_id)
            barrier.wait(timeout=10)
            return found

        results: list[str] = []

        def _try_claim() -> None:
            try:
                store.claim(case.id, actor="test")
                results.append("claimed")
            except StaleCaseGeneration:
                results.append("stale")

        with mock.patch.object(store, "_case_or_raise",
                               side_effect=_read):
            first = threading.Thread(target=_try_claim)
            second = threading.Thread(target=_try_claim)
            first.start()
            second.start()
            first.join(timeout=15)
            second.join(timeout=15)
        self.assertEqual(sorted(results), ["claimed", "stale"])

    def test_run_pending_skips_a_case_claimed_elsewhere(self) -> None:
        """A case whose claim loses the race is recorded as
        claimed-elsewhere and the cycle carries on with the rest —
        it must not kill the sweep."""
        db = _db()
        steward = OutcomeSteward(db, registry=JobRegistry())
        raced = _open(steward.cases, "raced")
        held = _open(steward.cases, "held")
        steward.cases.acknowledge(held.id, actor="owner")
        orig_claim = steward.cases.claim

        def _claim(case_id: str, *, actor: str = ""):
            if case_id == raced.id:
                raise StaleCaseGeneration(
                    f"case {case_id} moved under the claim — "
                    "re-read and retry")
            return orig_claim(case_id, actor=actor)

        with mock.patch.object(steward.cases, "claim",
                               side_effect=_claim):
            report = steward.run_pending()
        by_id = {r["case_id"]: r["outcome"]
                 for r in report["results"]}
        self.assertEqual(by_id[raced.id], "claimed-elsewhere")
        self.assertEqual(by_id[held.id], "acknowledged-held")
        self.assertEqual(report["claimed-elsewhere"], 1)
        self.assertEqual(report["ran"], 1)


if __name__ == "__main__":
    unittest.main()
