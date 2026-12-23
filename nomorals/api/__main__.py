"""``python -m nomorals.api [demo|doctor|health|json]``.

Standalone department surface: proof / doctor / health / JSON on a
fake context — no socket, no network, no credentials.  Serving
real traffic stays ``nomorals.api.server.serve``.
"""

from __future__ import annotations

from .department import main

__all__ = ["main"]

if __name__ == "__main__":
    raise SystemExit(main())
