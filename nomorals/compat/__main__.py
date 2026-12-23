"""Standalone entry: ``python -m nomorals.compat [demo|doctor|health|json|report]``.

Runs the department proof (cold serial census vs parallel lanes,
report, owner registration + cache recovery, QA) with no live
system, credentials or network.
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())
