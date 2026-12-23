"""Standalone entry: ``python -m nomorals.studio [demo|doctor|health|json]``.

Runs the department proof (build packages -> parallel audit ->
parallel batch install -> enable/theme -> board -> integrity
verify -> corruption detection -> recovery -> QA) in an isolated
temp store with no live system, credentials or network.
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())
