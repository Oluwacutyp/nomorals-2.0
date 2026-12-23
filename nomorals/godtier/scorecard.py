"""God-tier scorecard studio: an audit corporation for the whole system.

Stephanie's scale metaphor, made literal: even the smallest organ is a
complete system standing as a corporation of big teams — a Hollywood
studio production with its own departments, specialists, pipeline,
direction, QA, and quality bar — and it must *demonstrably* stand
alone, proven by running it, not merely look like it could.  This
module is the studio's public facade and CLI; the departments live
in sibling submodules, each a complete unit of its own:

- **Direction** (:mod:`nomorals.godtier.studio`) — brief, weights,
  pipeline, parallel parsing lanes, incremental cache, sign-off.
- **Inventory** (:mod:`nomorals.godtier.inventory`) — discovers
  every module, parses it with :mod:`ast` (target code is *never
  imported*), gathers test-file evidence.
- **Grading** (:mod:`nomorals.godtier.grading`) — seven specialists,
  one per signal; none sees the others' verdicts.
- **Aggregation** (:mod:`nomorals.godtier.aggregation`) — package /
  layer rollups and weakest/strongest rankings.
- **QA** (:mod:`nomorals.godtier.qa`) — audits the studio's own
  proxies before anything ships; failure is reported, never hidden.
- **Reporting** (:mod:`nomorals.godtier.reporting`) — human text and
  the stable, versioned JSON schema other organs consume.
- **Records** (:mod:`nomorals.godtier.records`) — shared paperwork.

Standalone, stdlib-only, in-tree::

    python nomorals/godtier/scorecard.py summary --limit 5
    python -m nomorals.godtier.scorecard weakest --limit 20
    python nomorals/godtier/scorecard.py json > scorecard.json
    python nomorals/godtier/scorecard.py selftest

A standalone corporation still composes into one coherent whole: the
same card is exposed through the tool registry
(``nomorals.tools.godtier``, ``godtier_scorecard``, read-only), a CLI
``main(argv)`` wired as ``nm godtier``, department learning with
true labels, and a versioned JSON ``work_queue`` (schema
``nomorals.godtier.scorecard/v1``) whose module names and
repo-relative paths match repo truth.

Honesty contract: every signal is a *proxy*, not proof.  A module can
score 100 and still be wrong; a terse, correct module can score low.
The ranking is a work queue for a brain (human or autonomous) to
inspect, never a verdict and never a gate that limits the owner.
The scorecard advises; the owner decides.

Scoring (0-100 per module, components always reported with maxima):
documentation 15, public API 15, typing 20, error handling 15,
completeness 20, size 5, tests 10.  Deterministic and offline: the
same tree always produces the same card (no timestamps, no timings
inside the payload), serial, parallel, or incremental-cache served.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Optional, Sequence

if __package__ in (None, ""):  # standalone script: bootstrap the tree
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "nomorals.godtier"

from .aggregation import AggregationDepartment  # noqa: E402
from .grading import SPECIALISTS  # noqa: E402
from .inventory import InventoryDepartment  # noqa: E402
from .qa import QADepartment  # noqa: E402
from .records import (  # noqa: E402
    DISCLAIMER,
    SCHEMA,
    ClassInfo,
    ModuleFacts,
    ModuleScore,
    PackageScore,
    Scorecard,
    SignalGrade,
    default_root,
    grade_for,
    layer_for,
)
from .reporting import (  # noqa: E402
    ReportingDepartment,
    render_module,
    render_package,
    render_summary,
    render_weakest,
)
from .studio import (  # noqa: E402
    ScorecardStudio,
    build_scorecard,
    cache_stats,
    clear_caches,
    health,
    learning_stats,
    metrics,
    resolve_workers,
    self_proof,
)

__all__ = [
    "DISCLAIMER",
    "SCHEMA",
    "SPECIALISTS",
    "AggregationDepartment",
    "ClassInfo",
    "InventoryDepartment",
    "ModuleFacts",
    "ModuleScore",
    "PackageScore",
    "QADepartment",
    "ReportingDepartment",
    "Scorecard",
    "ScorecardStudio",
    "SignalGrade",
    "build_scorecard",
    "cache_stats",
    "clear_caches",
    "default_root",
    "grade_for",
    "health",
    "layer_for",
    "learning_stats",
    "main",
    "metrics",
    "render_module",
    "render_package",
    "render_summary",
    "render_weakest",
    "resolve_workers",
    "self_proof",
]


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entry point: standalone alone, wireable as ``nm godtier``.

    ``main(["summary"|"weakest"|"package"|"module"|"json"|
    "departments"|"health"|"selftest", "--root", PATH, "--name",
    TARGET, "--limit", N, "--full", "--workers", N])``.
    Returns 0 on success, 2 for an unknown package/module target
    or a failed self-proof.
    """
    parser = argparse.ArgumentParser(
        prog="nm godtier",
        description="God-tier completeness scorecard studio "
                    "(proxies, not proof).")
    parser.add_argument("action", nargs="?", default="summary",
                        choices=["summary", "weakest", "package",
                                 "module", "json", "departments",
                                 "health", "selftest"])
    parser.add_argument("--root", default="",
                        help="repo root (default: discovered)")
    parser.add_argument("--name", default="",
                        help="package/module target for those actions")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--full", action="store_true",
                        help="json: include every module/package/class")
    parser.add_argument("--include-trivial", action="store_true",
                        help="weakest: include trivial __init__ modules")
    parser.add_argument("--workers", type=int, default=None,
                        help="parallel parsing lanes (default: machine)")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "health":
        print(json.dumps(health(), indent=2, sort_keys=True,
                         default=str))
        return 0
    if args.action == "selftest":
        proof = self_proof()
        print(json.dumps(proof, indent=2, sort_keys=True, default=str))
        return 0 if proof["ok"] else 2
    if args.action == "departments":
        # Department-contract studio: same grammar, lazy import (the
        # departments organ builds on this scorecard inventory).
        try:
            from .departments import main as _departments_main
        except ImportError:  # standalone script context
            import importlib.util as _ilu
            _spec = _ilu.spec_from_file_location(
                "godtier_departments_sibling",
                Path(__file__).resolve().parent / "departments.py")
            _mod = _ilu.module_from_spec(_spec)  # type: ignore[arg-type]
            sys.modules[_spec.name] = _mod
            _spec.loader.exec_module(_mod)  # type: ignore[union-attr]
            _departments_main = _mod.main
        forwarded = ["department" if args.name else "weakest",
                     "--limit", str(args.limit)]
        if args.root:
            forwarded += ["--root", args.root]
        if args.name:
            forwarded += ["--name", args.name]
        if args.full:
            forwarded = ["json", "--limit", str(args.limit)] + \
                (["--root", args.root] if args.root else [])
        return _departments_main(forwarded)
    try:
        card = build_scorecard(args.root or None, workers=args.workers)
        if args.action == "summary":
            print(render_summary(card, args.limit))
        elif args.action == "weakest":
            print(render_weakest(card, args.limit, args.include_trivial))
        elif args.action == "package":
            if not args.name:
                parser.error("package action needs --name")
            print(render_package(card, args.name, args.limit))
        elif args.action == "module":
            if not args.name:
                parser.error("module action needs --name")
            print(render_module(card, args.name))
        else:  # json
            payload: dict[str, Any] = card.to_dict(args.limit) \
                if args.full else card.summary_dict(args.limit)
            print(json.dumps(payload, indent=2, sort_keys=True))
    except (FileNotFoundError, LookupError) as exc:
        print(f"godtier: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
