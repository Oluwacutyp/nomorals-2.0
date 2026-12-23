"""Standalone recruitment department: ``python -m nomorals.recruitment``.

Actions: health | doctor | integrity | metrics | funnel | self-test
| demo.  The self-test proves the department operable alone
(throwaway home, fake source client, no network/credentials).
"""

from .operations import main

if __name__ == "__main__":
    raise SystemExit(main())
