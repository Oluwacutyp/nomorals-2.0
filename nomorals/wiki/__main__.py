"""Standalone wiki department: ``python -m nomorals.wiki [action]``.

Actions: health | doctor | integrity | metrics | self-test | demo.
The self-test proves the department operable alone (throwaway home,
no network, no credentials); the rest read the process-home store.
"""

from .operations import main

if __name__ == "__main__":
    raise SystemExit(main())
