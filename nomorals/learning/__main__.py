"""Standalone entry: ``python -m nomorals.learning [doctor|...]``.

Runs the department proof (doctor / capabilities / teach / batch /
stats / self-test / demo / speed-proof) on synthetic sources with
no network, credentials or real store (``--live`` opts into real
research).
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())
