"""Standalone entry: ``python -m nomorals.codews [doctor|...]``.

Runs the department proof (doctor / capabilities / compute /
batch / snapshot / stats / self-test / demo / speed-proof) with
no live system, credentials or network.
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())
