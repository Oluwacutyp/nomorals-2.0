"""``python -m nomorals.exporter [demo|doctor|health|json]``.

Standalone department surface: proof / doctor / health / JSON.
The harvest itself stays behind ``export_telegram`` / the
``export_training_data`` tool / ``nm train export-telegram`` —
this entry point never touches an account.
"""

from __future__ import annotations

from .department import main

__all__ = ["main"]

if __name__ == "__main__":
    raise SystemExit(main())
