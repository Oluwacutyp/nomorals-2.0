"""Standalone entry: ``python -m nomorals.matching [demo|doctor|health|json]``.

Runs the department proof (many groups curated serial-vs-parallel
with identical batches, many mechanism jobs serial-vs-parallel with
identical verified-stable results, feedback lanes, candidate index,
run ledger, QA) in an isolated temp workspace with no live system,
credentials or network.
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())
