"""Standalone entry: ``python -m nomorals.hardware [doctor|...]``.

Runs the department proof (doctor / capabilities / fleet / frames /
stats / self-test / demo / speed-proof) on loopback robots and
synthetic frames — no real device, SDK, credentials or network.
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())
