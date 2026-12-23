"""Standalone entry: ``python -m nomorals.execbox [demo|doctor|health|json|languages]``.

Runs the department proof (single run -> failing run -> honest-red
repair loop -> parallel batch speed proof -> QA) with no live
system, credentials or network.
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())
