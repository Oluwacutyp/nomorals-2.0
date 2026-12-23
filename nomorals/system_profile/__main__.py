"""Standalone entry: ``python -m nomorals.system_profile [demo|doctor|health|json]``.

Proves probe lanes vs serial, non-blocking snapshot reads during a
slow refresh, backoff/recovery, and a real offline detect — no
credentials or network.
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())
