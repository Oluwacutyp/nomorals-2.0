"""Standalone entry: ``python -m nomorals.documents [demo|doctor|health|json]``.

Runs the department proof (parallel parse/convert batch with
poison isolation, index, versions, corrupt-manifest recovery,
owner lane, speed proof, QA) in an isolated temp home with no
live system, credentials or network.
"""

from .department import main

__all__ = ["main"]

if __name__ == "__main__":
    raise SystemExit(main())
