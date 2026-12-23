"""Standalone entry: ``python -m nomorals.native [demo|doctor|health|json|verify]``.

Demo/json run the full proof (QA + isolated parallel build of all
four kernels + parity verification) with no live system,
credentials or network.
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())
