"""``python -m nomorals.cognition [demo|doctor|health|json]``.

Standalone department surface: proof / doctor / health / JSON on a
throwaway DB — no network, no credentials, no real traffic.
"""

from __future__ import annotations

from .department import main

__all__ = ["main"]

if __name__ == "__main__":
    raise SystemExit(main())
