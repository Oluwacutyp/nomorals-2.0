"""Standalone entry: ``python -m nomorals.sync [demo|doctor|health|json]``.

Proves parallel peer lanes vs serial, owner-lane reserve, per-key
merge safety under concurrency, cursor monotonicity, ledger
recovery, and real two-store convergence — no credentials or network.
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())
