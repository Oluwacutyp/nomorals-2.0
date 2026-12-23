"""Standalone entry: ``python -m nomorals.triage [doctor|...]``.

Runs the department proof (doctor / capabilities / classify /
batch / stats / self-test / demo / speed-proof) with no live
system, credentials or network.
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())
