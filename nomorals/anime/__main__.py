"""Standalone entry: ``python -m nomorals.anime [doctor|...]``.

Runs the department proof (doctor / capabilities / search /
batch / stats / self-test / demo / speed-proof) on a synthetic
injectable transport with no live system, credentials or network.
Synthetic answers are labeled synthetic.
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())
