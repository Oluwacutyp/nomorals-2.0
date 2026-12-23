"""Standalone entry: ``python -m nomorals.power [doctor|...]``.

Runs the department proof (doctor / capabilities / status / batch /
stats / self-test / demo / speed-proof) on synthetic samplers and
temp databases — never the live box unless ``--live``.
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())
