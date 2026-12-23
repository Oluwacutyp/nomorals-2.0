"""Standalone entry: ``python -m nomorals.craftlibs [doctor|...]``.

Runs the department proof (doctor / capabilities / codec /
noise / i18n / ai / parity / attribution / batch / stats /
self-test / demo / speed-proof) on synthetic jobs with no live
system, credentials or network.
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())
