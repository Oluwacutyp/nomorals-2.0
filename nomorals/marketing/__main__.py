"""Standalone entry: ``python -m nomorals.marketing [doctor|...]``.

Runs the department proof (doctor / capabilities / aeo / batch /
stats / self-test / demo / speed-proof) with synthetic seams: no
live system, credentials, network, or real sends.
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    'main',
]
