"""Standalone entry: ``python -m nomorals.compat [action] [flags]``.

Legacy department actions keep their exact shapes with no flags
(``demo|doctor|health|json|report|snapshot|history|environment|
plan`` — the standalone proof / doctor). Every parity-query action,
and any legacy action given query flags, delegates to
:func:`nomorals.compat.query.compat_query` — the same composition
the brain tool and ``GET/POST /v1/devon/compat`` use. Examples:
  python -m nomorals.compat status
  python -m nomorals.compat features --present-only --limit 5
  python -m nomorals.compat feature --name numpy
  python -m nomorals.compat plan --json
  python -m nomorals.compat capture --label before-upgrade
Reads create nothing; capture writes the snapshot history under
``$NM_HOME/compat/snapshots.json`` (owner override
``NM_COMPAT_SNAPSHOT``).
"""
from __future__ import annotations

import argparse
import json
import sys

from .department import main as _department_main
from .query import (COMPAT_QUERY_ACTIONS, compat_query,
                    format_compat_query)

__all__ = ["main"]

_LEGACY = {"demo", "doctor", "health", "json", "report", "snapshot",
           "history", "environment", "plan"}


def main(argv: list[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    if isinstance(argv, (str, bytes)):
        print("compat: argv must be a list of arguments",
              file=sys.stderr)
        return 2
    if not args_list or (args_list[0] in _LEGACY
                         and len(args_list) == 1):
        return _department_main(args_list)
    parser = argparse.ArgumentParser(prog="python -m nomorals.compat")
    parser.add_argument("action", nargs="?", default="status",
                        choices=list(COMPAT_QUERY_ACTIONS)
                        + ["doctor", "env", "missing", "snapshot"])
    parser.add_argument("--text", default="")
    parser.add_argument("--name", default="")
    parser.add_argument("--module", default="")
    parser.add_argument("--purpose", default="")
    parser.add_argument("--install", default="")
    parser.add_argument("--fallback", default="")
    parser.add_argument("--dist-name", default="")
    parser.add_argument("--min-version", default="")
    parser.add_argument("--label", default="")
    parser.add_argument("--present-only", action="store_true")
    parser.add_argument("--missing-only", action="store_true")
    parser.add_argument("--no-versions", action="store_true")
    parser.add_argument("--binary-versions", action="store_true")
    parser.add_argument("--allow-import", action="store_true")
    parser.add_argument("--extra-env", action="append", default=[])
    parser.add_argument("--keep", type=int, default=None)
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--old-index", type=int, default=None)
    parser.add_argument("--new-index", type=int, default=None)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--root", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(args_list)
    fields = {k: v for k, v in vars(args).items()
              if k not in ("action", "json", "no_versions")
              and v not in ("", None, False, [])}
    if args.no_versions:
        fields["versions"] = False
    out = compat_query(args.action, **fields)
    if args.json:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_compat_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
