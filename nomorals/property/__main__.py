"""Standalone entry: ``python -m nomorals.property [doctor|...]``.

Runs the department proof (doctor / capabilities / assess / batch /
stats / self-test / demo / speed-proof) with no live system,
credentials or network.
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())
