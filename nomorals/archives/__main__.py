"""Standalone entry: ``python -m nomorals.archives [demo|doctor|health|json]``.

Runs the department proof (parallel create → identify → index cold
→ index cached → member search → bundle verify → extract → corrupt
honest failure → QA, with serial-vs-parallel hash timing) in an
isolated temp workspace with no live system, credentials or network.
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())
