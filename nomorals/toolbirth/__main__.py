"""Tool-birth standalone entry: ``python -m nomorals.toolbirth``.

Delegates to the parity query (same composition chat, brain and the
HTTP endpoint use). Examples:
  python -m nomorals.toolbirth status
  python -m nomorals.toolbirth needs --tenant t1 --owner alice
  python -m nomorals.toolbirth record_need --tenant t1 --owner alice \
      --capability "read scanned receipts" --lane owner
  python -m nomorals.toolbirth command --tenant t1 --owner alice \
      --text "learn to read scanned receipts"
  python -m nomorals.toolbirth submit_spec --tenant t1 --owner alice \
      --spec-file spec.json
Slice 1 records needs, specs and receipts; it does not claim a tool
was born or live-proven.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .query import TOOLBIRTH_QUERY_ACTIONS, format_toolbirth_query, toolbirth_query

__all__ = ["main"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m nomorals.toolbirth")
    parser.add_argument("action", nargs="?", default="status",
                        choices=list(TOOLBIRTH_QUERY_ACTIONS))
    parser.add_argument("--text", default="")
    parser.add_argument("--capability", default="")
    parser.add_argument("--tenant", dest="tenant_id", default="")
    parser.add_argument("--owner", dest="owner_id", default="")
    parser.add_argument("--source", default="")
    parser.add_argument("--lane", default="")
    parser.add_argument("--priority", type=float, default=None)
    parser.add_argument("--evidence", action="append", default=[])
    parser.add_argument("--need-id", default="")
    parser.add_argument("--spec-file", default="")
    parser.add_argument("--stage", default="")
    parser.add_argument("--subject", default="")
    parser.add_argument("--resolution", default="")
    parser.add_argument("--status-filter", default="")
    parser.add_argument("--name", default="")
    parser.add_argument("--version", default="")
    parser.add_argument("--code-file", default="")
    parser.add_argument("--payload", default="")
    parser.add_argument("--cases-file", default="")
    parser.add_argument("--signals-file", default="")
    parser.add_argument("--language", default="")
    parser.add_argument("--want", action="append", default=[])
    parser.add_argument("--have", action="append", default=[])
    parser.add_argument("--owner-override", default="")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--root", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    fields = {k: v for k, v in vars(args).items()
              if k not in ("action", "json", "spec_file", "code_file",
                           "cases_file", "signals_file", "payload")
              and v not in ("", None, [])}
    if args.spec_file:
        try:
            fields["spec"] = json.loads(
                Path(args.spec_file).expanduser().read_text(
                    encoding="utf-8"))
        except (OSError, ValueError):
            print("Toolbirth: spec file is unreadable or not JSON",
                  file=sys.stderr)
            return 1
    if args.code_file:
        try:
            fields["code"] = Path(args.code_file).expanduser().read_text(
                encoding="utf-8")
        except OSError:
            print("Toolbirth: code file is unreadable", file=sys.stderr)
            return 1
    if args.cases_file:
        try:
            fields["cases"] = json.loads(
                Path(args.cases_file).expanduser().read_text(
                    encoding="utf-8"))
        except (OSError, ValueError):
            print("Toolbirth: cases file is unreadable or not JSON",
                  file=sys.stderr)
            return 1
    if args.signals_file:
        try:
            fields["signals"] = json.loads(
                Path(args.signals_file).expanduser().read_text(
                    encoding="utf-8"))
        except (OSError, ValueError):
            print("Toolbirth: signals file is unreadable or not JSON",
                  file=sys.stderr)
            return 1
    if args.payload:
        try:
            fields["payload"] = json.loads(args.payload)
        except ValueError:
            print("Toolbirth: payload is not JSON", file=sys.stderr)
            return 1
    out = toolbirth_query(args.action, **fields)
    if args.json:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_toolbirth_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
