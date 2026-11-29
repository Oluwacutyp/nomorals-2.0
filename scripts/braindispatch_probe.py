#!/usr/bin/env python3
"""Brain-dispatch probe: print the derived needs-brain flag for every tool.

Prints one line per tool: ``<name>\t<True|False>\t<evidence>``.
Evidence comes from derive_tool_needs_brain; tools whose flag was
already stored by register_builtins print "derived at registration".

Usage:
    python3 scripts/braindispatch_probe.py [--json] [--only NAME ...]

The JSON form is the machine-readable census input for the gate's
command-level classification (see nomorals/agents/partner/brain_dispatch.py).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nomorals.tools.registry import ToolRegistry, derive_tool_needs_brain  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true",
                        help="emit a JSON object {name: {needs_brain, evidence}}")
    parser.add_argument("--only", nargs="+", default=None,
                        help="only print these tool names")
    args = parser.parse_args(argv)

    registry = ToolRegistry()
    registry.register_builtins()
    names = sorted(registry._tools)
    if args.only:
        names = [n for n in names if n in set(args.only)]

    rows: dict[str, dict[str, object]] = {}
    for name in names:
        spec = registry._tools[name]
        if spec.needs_brain is not None:
            rows[name] = {"needs_brain": spec.needs_brain,
                          "evidence": "derived at registration"}
        else:
            flag, evidence, _deferred = derive_tool_needs_brain(spec, registry)
            rows[name] = {"needs_brain": flag, "evidence": evidence}

    if args.json:
        print(json.dumps(rows, indent=2, sort_keys=True))
    else:
        for name in names:
            row = rows[name]
            print(f"{name}\t{row['needs_brain']}\t{row['evidence']}")
    n_true = sum(1 for row in rows.values() if row["needs_brain"])
    print(f"# {len(rows)} tools, {n_true} needs-brain", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
