"""Standalone entry: ``python -m nomorals.self_improvement [demo|doctor|health|json]``.

Demo/json run the full proof (QA + evolution brief + complete
native collect→promote pipeline) in an isolated temp home with no
live system, credentials or network.
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())
