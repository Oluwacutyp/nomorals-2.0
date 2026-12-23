"""Standalone entry: `python -m nomorals.location [demo|doctor|health|json|tool-spec]`.

Runs the location department proof in isolated temp state with no live
system, credentials or network (see `department.self_proof`).
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())
