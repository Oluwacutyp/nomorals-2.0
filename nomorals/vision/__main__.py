"""Standalone vision department entry: ``python -m nomorals.vision``.

Delegates to :func:`nomorals.vision.department.main` — doctor,
capabilities, analyze, stats, self-test, demo, speed-proof. The
department is demonstrably operable alone: no network, no key, no
model required for its native pipeline proof.
"""

from __future__ import annotations

from .department import main

__all__ = ["main"]

if __name__ == "__main__":
    raise SystemExit(main())
