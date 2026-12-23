"""Standalone entry: ``python -m nomorals.organs_bus [demo|doctor|health|json]``.

Runs the department proof (publish → parallel per-topic dispatch →
ordering/no-head-of-line/owner-lane → dead-letter/replay →
compaction/reopen → QA + speed proof) in an isolated temp home
with no live system, credentials or network.
"""

from .department import main

__all__ = ["main"]

if __name__ == "__main__":
    raise SystemExit(main())
