"""Standalone entry: ``python -m nomorals.museum [demo|doctor|health|json]``.

Runs the department proof (parallel census with slow shelves →
search → index snapshot → zip/unzip many → companions cite →
dedupe → QA, with serial-vs-parallel census and indexed-vs-linear
search timing) in an isolated temp home with no live system,
credentials or network.
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())
