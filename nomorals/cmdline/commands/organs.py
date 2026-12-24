"""``nm organs`` — the dormant-organ inventory, served (AA-48/AA-49).

Two meta organs existed with no production consumer:
``meta/dormant_inventory.py`` mechanically scans the source tree for
modules nothing references, and ``meta/expose_dormant.py`` keeps a
hand-verified catalogue of organs (name, module, what it does, how to
invoke it, and an honest per-entry status: wired / dormant / partial
with the entry-point evidence).  This command is the consumer.

Actions (parser restricts ``action`` to list/scan/find, so verify and
status filters ride on the existing ``list`` action's keyword slot):

* ``nm organs`` / ``nm organs list`` — the catalogue with statuses.
* ``nm organs list wired|dormant|partial`` — one status only.
* ``nm organs list verify`` — verify files + symbols + status census
  (also accepted as a direct ``verify`` action for programmatic
  callers; the CLI parser's choices do not include it yet).
* ``nm organs find <keyword>`` — search the catalogue.
* ``nm organs scan`` — live source-tree inventory cross-checked
  against the catalogue.  The scan is a source-tree AST walk over
  ``nomorals/`` + ``tests/`` — far too heavy for startup — so it runs
  ONLY on demand, never at boot and never in ``nm doctor``'s default
  path (doctor carries an exit-code contract on the owner's EC2
  deploys).  Progress goes to stderr so ``--json`` stdout stays clean.
  The catalogue itself is cheap and is served directly.

Every action accepts ``--json``; JSON entries carry symbols, status
and evidence, and scan paths are repo-relative.
"""

from __future__ import annotations

__all__ = [
    "_cmd_verify",
    "_cmd_list",
    "_cmd_find",
    "_cmd_scan",
    "_cmd_organs",
]

import argparse
import json
import sys
import time
from typing import Any

_COPYABLE_COMMANDS = (
    "nm organs list",
    "nm organs list wired",
    "nm organs list dormant",
    "nm organs list partial",
    "nm organs list verify",
    "nm organs find <keyword>",
    "nm organs scan",
    "nm organs scan --json",
)


def _entry_dict(entry: Any) -> dict[str, Any]:
    return {
        "name": entry.name,
        "module": entry.module,
        "path": entry.path,
        "what": entry.what,
        "invoke": entry.invoke,
        "symbols": list(entry.symbols),
        "status": entry.status,
        "evidence": entry.evidence,
    }


def _render_entry(entry: Any, status: str = "") -> str:
    shown = status or getattr(entry, "status", "")
    head = f"• {entry.name} — {entry.module}"
    if shown:
        head += f" [{shown}]"
    lines = [head, f"    {entry.what}"]
    if getattr(entry, "evidence", ""):
        lines.append(f"    evidence: {entry.evidence}")
    if getattr(entry, "symbols", ()):
        lines.append(f"    symbols: {', '.join(entry.symbols)}")
    lines.append(f"    invoke: {entry.invoke}")
    return "\n".join(lines)


def _print_commands() -> None:
    print("commands (each line copies on its own):")
    for command in _COPYABLE_COMMANDS:
        print(command)


def _counts_line(expose_dormant: Any) -> str:
    counts = expose_dormant.status_counts()
    total = sum(counts.values())
    return (f"{total} organs — {counts['wired']} wired · "
            f"{counts['dormant']} dormant · {counts['partial']} partial")


def _cmd_verify(expose_dormant: Any, as_json: bool) -> int:
    ok, problems = expose_dormant.verify_all()
    counts = expose_dormant.status_counts()
    if as_json:
        print(json.dumps({
            "verified": len(ok),
            "problems": [{"name": e.name, "module": e.module,
                          "status": e.status, "problem": reason}
                         for e, reason in problems],
            "counts": counts,
            "entries": [_entry_dict(e) for e in ok],
        }, indent=2))
    else:
        print(f"catalogue verification: {len(ok)} verified, "
              f"{len(problems)} problem(s)")
        print(f"  {_counts_line(expose_dormant)}")
        for entry, reason in problems:
            print(f"  ✗ {entry.name} — {entry.module} [{entry.status}]: {reason}")
        if not problems:
            print("  every file exists, every symbol is defined, "
                  "every status has evidence")
        _print_commands()
    return 0 if not problems else 1


def _cmd_list(expose_dormant: Any, keyword: str, as_json: bool) -> int:
    keyword = (keyword or "").strip().lower()
    if keyword == "verify":
        return _cmd_verify(expose_dormant, as_json)
    if keyword in expose_dormant.STATUSES:
        shown = expose_dormant.entries(status=keyword)
        heading = f"dormant-organ catalogue [{keyword}]: {len(shown)} organs"
    elif keyword:
        shown = expose_dormant.find(keyword)
        heading = (f"dormant-organ catalogue matching {keyword!r}: "
                   f"{len(shown)} organs")
    else:
        shown = expose_dormant.entries()
        heading = f"dormant-organ catalogue: {_counts_line(expose_dormant)}"
    if as_json:
        print(json.dumps(
            {"counts": expose_dormant.status_counts(),
             "organs": [_entry_dict(e) for e in shown]},
            indent=2))
        return 0
    print(heading)
    print("(status is the census truth, not a promise: wired = entry "
          "point named in evidence, dormant = none, partial = legacy "
          "path only; run `nm organs scan` for the live inventory)")
    for entry in shown:
        print(_render_entry(entry))
    _print_commands()
    return 0


def _cmd_find(expose_dormant: Any, keyword: str, as_json: bool) -> int:
    found = expose_dormant.find(keyword)
    if as_json:
        print(json.dumps(
            {"keyword": keyword,
             "found": [_entry_dict(e) for e in found]},
            indent=2))
    else:
        print(f"organs matching {keyword!r}: {len(found)}")
        for entry in found:
            print(_render_entry(entry))
        _print_commands()
    return 0


def _cmd_scan(dormant_inventory: Any, expose_dormant: Any,
              as_json: bool) -> int:
    def _progress(done: int, total: int, _module: str) -> None:
        if done == total or done % 1000 == 0:
            print(f"  scan progress: {done}/{total} files",
                  file=sys.stderr)

    started = time.monotonic()
    result = dormant_inventory.scan(progress=_progress)
    seconds = round(time.monotonic() - started, 2)
    dormant_mods = {d.module for d in result.dormant}
    catalogue = expose_dormant.entries()
    still = [e for e in catalogue if e.module in dormant_mods]
    wired = [e for e in catalogue if e.module not in dormant_mods]
    # Honest cross-check: where the catalogue status and the mechanical
    # scan disagree, say so instead of smoothing it over. (The scan
    # excludes meta catalogue strings, so this is no longer vacuous.)
    discrepancies = []
    for entry in catalogue:
        in_scan_dormant = entry.module in dormant_mods
        if entry.status == "wired" and in_scan_dormant:
            discrepancies.append({
                "name": entry.name, "module": entry.module,
                "catalogue_status": entry.status,
                "scan": "dormant",
                "note": "catalogue claims wired but scan finds no "
                        "production reference",
            })
        elif entry.status == "dormant" and not in_scan_dormant:
            discrepancies.append({
                "name": entry.name, "module": entry.module,
                "catalogue_status": entry.status,
                "scan": "referenced",
                "note": "catalogue claims dormant but scan finds a "
                        "production reference (may be a package "
                        "re-export or sibling import, not an entry point)",
            })
    if as_json:
        print(json.dumps({
            "scanned": result.scanned,
            "referenced": result.referenced_count,
            "dormant_count": len(result.dormant),
            "dormant": [d.to_dict() for d in result.dormant],
            "unparsable": list(result.unparsable),
            "dynamic_loaders": list(result.dynamic_loaders),
            "truncated": result.truncated,
            "catalogue": {
                "total": len(catalogue),
                "counts": expose_dormant.status_counts(),
                "still_dormant": [e.module for e in still],
                "now_wired": [e.module for e in wired],
                "discrepancies": discrepancies,
                "entries": [_entry_dict(e) for e in catalogue],
            },
            "scan_seconds": seconds,
        }, indent=2))
        return 0
    print(f"dormant-organ scan ({seconds:.2f}s, on demand):")
    print(f"  modules scanned: {result.scanned} · "
          f"referenced: {result.referenced_count} · "
          f"dormant: {len(result.dormant)}"
          + (" · TRUNCATED (partial)" if result.truncated else ""))
    for d in result.dormant:
        print(f"  • {d.module} — {d.reason}")
    print(f"catalogue cross-check: {_counts_line(expose_dormant)}; "
          f"scan finds {len(still)} catalogue modules dormant, "
          f"{len(wired)} referenced")
    for entry in still:
        print(_render_entry(entry, f"scan: dormant · catalogue: {entry.status}"))
    if discrepancies:
        print(f"discrepancies ({len(discrepancies)}):")
        for item in discrepancies:
            print(f"  ! {item['name']} — {item['module']}: "
                  f"catalogue {item['catalogue_status']} vs scan "
                  f"{item['scan']} ({item['note']})")
    else:
        print("discrepancies: none — catalogue status and scan agree "
              "on wired/dormant (partial entries may sit either side)")
    _print_commands()
    return 0


def _cmd_organs(args: argparse.Namespace, settings: Any) -> int:
    from ...meta import dormant_inventory, expose_dormant

    action = (getattr(args, "action", None) or "list").strip().lower()
    keyword = getattr(args, "keyword", "") or ""
    as_json = bool(getattr(args, "json", False))

    if action == "find":
        return _cmd_find(expose_dormant, keyword, as_json)
    if action == "scan":
        return _cmd_scan(dormant_inventory, expose_dormant, as_json)
    if action == "verify":
        # Not reachable through the CLI parser yet (choices are
        # list/scan/find); `nm organs list verify` is the CLI route.
        return _cmd_verify(expose_dormant, as_json)
    if action == "list":
        return _cmd_list(expose_dormant, keyword, as_json)
    print(f"unknown organs action {action!r} — use list, find or scan",
          file=sys.stderr)
    _print_commands()
    return 2
