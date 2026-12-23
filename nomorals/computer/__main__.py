"""Standalone entry: ``python -m nomorals.computer [demo|doctor|health|json]``.

Runs the department proof (session store + sticky gate, protocol
vs labelled fake bridge, control loop, watch, parallel per-session
batch, owner lane, speed proof, corrupt-state recovery, QA) in an
isolated temp home with no live desktop, credentials or network.
"""

from .department import main

__all__ = ["main"]

if __name__ == "__main__":
    raise SystemExit(main())
