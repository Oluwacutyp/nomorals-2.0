"""``python -m nomorals.integrations [demo|doctor|health|json]``.

Standalone department surface: proof / doctor / health / JSON with
fake integrations — no network, no credentials, no real traffic.
"""

from __future__ import annotations

from .department import main

__all__ = ["main"]

if __name__ == "__main__":
    raise SystemExit(main())
