"""Standalone entry: ``python -m nomorals.legal [demo|doctor|health|json]``.

Runs the department proof (review -> portfolio -> aid/research ->
regulatory watch -> parallel ticks -> QA) in an isolated temp home
with no live system, credentials or network. Legal information,
never legal advice.
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())
