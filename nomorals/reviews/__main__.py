"""Weekly/monthly reviews department standalone entry: ``python -m nomorals.reviews``."""

from __future__ import annotations

from .department import main

__all__ = ["main"]

if __name__ == "__main__":
    raise SystemExit(main())
