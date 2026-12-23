"""Standalone entry: ``python -m nomorals.i18n [demo|doctor|health|json]``.

Proves parallel catalog load, the checker gate, batch translation
across locales, plurals/formatting/bidi/fold and health — pinned
catalog data only, no network.
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())
