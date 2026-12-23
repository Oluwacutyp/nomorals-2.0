"""Standalone entry: ``python -m nomorals.webgames [doctor|...]``.

Runs the department proof on synthetic seams only — no real
browser, network or account is touched.
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())
