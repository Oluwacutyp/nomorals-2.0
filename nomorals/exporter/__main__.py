"""``python -m nomorals.exporter [action]``.

Standalone department surface: the parity query actions (status,
actions, specialists, formats, exclusions, history, preview, ...)
plus the original proof verbs demo|doctor|health|json (health with
no scope flags keeps the department proof shape). The harvest
itself stays behind ``export_telegram`` / the
``export_training_data`` tool / ``nm train export-telegram`` — this
entry point never touches an account. Examples:
  python -m nomorals.exporter status
  python -m nomorals.exporter history --tenant t1 --owner alice
  python -m nomorals.exporter preview --tenant t1 --owner alice \
      --dialogs-file dialogs.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .query import (EXPORTER_QUERY_ACTIONS, exporter_query,
                    format_exporter_query)

__all__ = ["main"]

_PROOF = ("demo", "doctor", "json")


def main(argv: list[str] | None = None) -> int:
    argv = list(argv) if argv is not None else sys.argv[1:]
    if argv and (argv[0] in _PROOF or argv == ["health"]):
        from .department import main as department_main
        return department_main(argv)
    parser = argparse.ArgumentParser(prog="python -m nomorals.exporter")
    parser.add_argument("action", nargs="?", default="status",
                        choices=list(EXPORTER_QUERY_ACTIONS))
    parser.add_argument("--text", default="")
    parser.add_argument("--tenant", dest="tenant_id", default="")
    parser.add_argument("--owner", dest="owner_id", default="")
    parser.add_argument("--format", default="")
    parser.add_argument("--name", default="")
    parser.add_argument("--dialogs-file", default="")
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--owner-override-exclusions",
                        action="store_true", default=None)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--root", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    fields = {k: v for k, v in vars(args).items()
              if k not in ("action", "json", "dialogs_file")
              and v not in ("", None)}
    if args.dialogs_file:
        try:
            fields["dialogs"] = json.loads(
                Path(args.dialogs_file).expanduser().read_text(
                    encoding="utf-8"))
        except (OSError, ValueError):
            print("Exporter: dialogs file is unreadable or not JSON",
                  file=sys.stderr)
            return 1
    out = exporter_query(args.action, **fields)
    if args.json:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_exporter_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
