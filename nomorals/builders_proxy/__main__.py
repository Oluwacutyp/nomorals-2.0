"""``python -m nomorals.builders_proxy`` entry point.

Two forms, both preserved/added without breaking either:
- proxy launch: ``--listen host:port --backend host:port [...]``
  (the detached-subprocess contract ``AppBuilder.deploy`` uses);
- department surface: ``demo|doctor|health|json`` standalone
  proof / doctor (default ``demo`` with no arguments).
"""

from __future__ import annotations

import sys

__all__ = ["_main"]


def _main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if any(a.startswith("--") for a in args):
        from . import main as proxy_main

        return proxy_main(args)
    from .department import main as department_main

    return department_main(args)


if __name__ == "__main__":
    raise SystemExit(_main())
