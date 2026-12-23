"""Standalone entry: ``python -m nomorals.context [doctor|...]``.

Runs the department proof on synthetic seams only — no real
chat is read.
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())
