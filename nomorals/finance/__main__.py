"""Standalone entry: `python -m nomorals.finance [demo|doctor|health|json|tool-spec]`.

Runs the finance department proof in isolated temp state with no live
system, credentials, network or money movement (see
`department.self_proof`).
"""

from .department import main

if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    'main',
]
