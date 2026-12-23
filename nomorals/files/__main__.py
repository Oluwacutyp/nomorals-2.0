"""Standalone entry: ``python -m nomorals.files [demo|doctor|health|json]``.

Runs the department proof (intake → shelve → parallel index/hash →
search → dedupe → verify → pack → unpack → QA) in an isolated temp
home with no live system, credentials or network.
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())
