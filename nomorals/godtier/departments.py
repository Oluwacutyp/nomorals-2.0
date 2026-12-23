"""Department-contract studio: is every department *complete*?

The scorecard (:mod:`nomorals.godtier.scorecard`) grades modules.
This organ grades *departments* — every top-level package — against
the corporation contract: a department that stands alone as a
Hollywood/Google/Apple-grade operation must cover everything in its
domain, not just its happy path. Ten contract dimensions, each
evidence-based (AST facts from the scorecard inventory plus bounded
text signals over the department's own source; target code is never
imported):

- **surface** — CLI / tool / API / declared public surface.
- **state_persistence** — durable state, store, schema, migration.
- **pipeline_departments** — internal structure: sub-departments,
  pipeline stages, registry/dispatch, breadth of specialists.
- **qa_tests** — test-file mapping ratio and QA depth.
- **metrics_observability** — logging, metrics, health, status, audit.
- **recovery_supervision** — error handling, retry/backoff, fallback,
  supervision, fail-open posture.
- **learning_evolution** — measured from *real wiring*, not
  presence: AST evidence of ``record_outcome`` /
  ``record_action`` call sites into the shared department-learning
  contract (``nomorals.core.department_learning``) or
  living-learning, success AND failure branches (literal flags /
  except-handler recording), stats/target consumption, and —
  opt-in via ``--learning-stats`` — live outcomes in the
  department-learning ledger.  Keyword mentions alone earn only a
  capped fraction; a department that merely *talks about* learning
  is flagged ``learning-keywords-only``.
- **docs** — docstring coverage plus docs/ coverage of the department.
- **standalone_proof** — ``main``/``__main__``/demo/self-test/doctor
  entry points: demonstrably operable alone, not just in theory.
- **speed_starvation** — lanes/parallelism/per-key ordering/owner
  lane/backpressure vs serial queues, single-worker pools, global
  locks, polling sleeps. Graded *with* completeness, never instead
  of it: a department that bought speed by cutting depth/capability,
  or designed down to the weakest machine/profile, is flagged
  (``speed-by-cutting`` / ``designed-to-weakest-profile``) and
  penalised. Full god-tier AND super fast, both, always — speed
  comes from architecture.

One synthetic department is graded on its own checklist:
**profile-runtime** — the profile/runtime department spanning
``core/profile.py`` (EnvironmentProfile + LiveSignals),
``core/runtune.py`` (RuntimeTune), ``profiles/`` (switchable
per-person profile), the ``nm profile`` surface, live-signal
adaptation, sizing adoption by lanes/groups/commands/scheduler/
browser/tools, and owner override. Truth, not the stale census
headline: ``docs/PROFILE_RUNTIME_CENSUS.md`` found no switchable
per-person profile and five meanings of "profile"; that gap is now
CLOSED (``profiles/service.py:ProfileService``, active per
chat_key, ``nm profile``). The organ consumes the owners' gap-flag
data — ``core.runtune.profile_department_gap()`` (five meanings +
closed census gap + remaining gaps + capability-invariant rule) —
defensively by AST inspection (never importing target code), and
re-verifies each remaining gap against the current tree: tune
publication (``context.extras['tune']`` setter), ``nm profile``
environment-tune surface, ``RuntimeSettings`` sizing fields, and
sizing adoption by lanes/groups/commands/scheduler/browser/tools.
A gap the tree has closed stops costing grade; a gap still open
stays flagged with its evidence.

Standalone: ``python nomorals/godtier/departments.py weakest`` runs
with nothing but the standard library (the scorecard sibling is
loaded by path when there is no package context). Composed: the
``godtier_scorecard`` tool gains ``action="departments"`` and
``nm godtier departments`` rides the same CLI grammar — one
interface, no parallel parser, no new tool census entry.

Output schema ``nomorals.godtier.departments/v1`` carries a ranked
``work_queue`` (department × dimension gaps with priority, evidence
and next action) consumable by the evolution/failure/learning
organs. Honesty contract: signals are proxies, not proof — keyword
evidence can be gamed and a terse complete department can score
low. The organ advises; it never gates the owner, who can override
or ignore any grade. Deterministic and offline for a given tree.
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

from .contract import (  # noqa: E402
    CONTRACT,
    DEPARTMENTS_DISCLAIMER,
    DEPARTMENTS_SCHEMA,
    DepartmentGrade,
    DepartmentReport,
    DimensionGrade,
)
from .dept_studio import (  # noqa: E402
    build_departments,
    clear_caches,
    health,
    metrics,
    self_proof,
)

__all__ = [
    "CONTRACT",
    "DEPARTMENTS_DISCLAIMER",
    "DEPARTMENTS_SCHEMA",
    "DepartmentGrade",
    "DepartmentReport",
    "DimensionGrade",
    "build_departments",
    "clear_caches",
    "health",
    "main",
    "metrics",
    "render_departments",
    "render_department",
    "self_proof",
]

def render_departments(report: DepartmentReport,
                       limit: int = 15) -> str:
    """Human weakest-departments ranking with dimension gaps."""
    lines = ["DEPARTMENT CONTRACT — weakest departments",
             DEPARTMENTS_DISCLAIMER, "",
             f"schema={DEPARTMENTS_SCHEMA} root={report.root} "
             f"departments={len(report.departments)} "
             f"qa_ok={report.qa.get('ok')}"]
    for dept in report.weakest(limit):
        weak_dims = sorted(dept.dimensions.values(),
                           key=lambda g: g.ratio)[:4]
        lines.append(
            f"{dept.score:6.1f} {dept.grade:<9} {dept.department} "
            f"[{dept.kind}] modules={dept.modules} lines={dept.lines} "
            f"completeness={dept.completeness_score} "
            f"speed={dept.speed_score} flags={dept.flags or '-'}")
        for dim in weak_dims:
            lines.append(
                f"    {dim.dimension:<24} {dim.score:5.1f}/"
                f"{dim.max_score:.0f} {dim.flags or ''} "
                f"-> {CONTRACT[dim.dimension][2]}")
    lines += ["", "Top gap work queue (evolution/failure consumable):"]
    for item in report.work_queue(20):
        lines.append(
            f"  #{item['rank']:<3} priority={item['priority']:<7} "
            f"{item['department']}.{item['dimension']} "
            f"{item['score']}/{item['max_score']:.0f} {item['flags']}")
    return "\n".join(lines)


def render_department(report: DepartmentReport, name: str) -> str:
    """Human single-department contract report."""
    dept = report.find(name)
    if dept is None:
        raise LookupError(f"no department matches {name!r}")
    lines = [f"DEPARTMENT {dept.department} [{dept.kind}]",
             DEPARTMENTS_DISCLAIMER, "",
             f"score={dept.score} [{dept.grade}] "
             f"completeness={dept.completeness_score} "
             f"speed={dept.speed_score} modules={dept.modules} "
             f"lines={dept.lines} flags={dept.flags}",
             f"weakest_module={dept.weakest_module}"]
    for dim_name in CONTRACT:
        dim = dept.dimensions[dim_name]
        lines.append(f"  {dim_name:<24} {dim.score:5.1f}/"
                     f"{dim.max_score:.0f} flags={dim.flags} "
                     f"evidence={json.dumps(dim.evidence, default=str)[:300]}")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``departments|weakest|department|json|health|selftest``."""
    parser = argparse.ArgumentParser(
        prog="nm godtier departments",
        description="Department-contract completeness studio "
                    "(proxies, not proof).")
    parser.add_argument("action", nargs="?", default="weakest",
                        choices=["departments", "weakest",
                                 "department", "json", "health",
                                 "selftest"])
    parser.add_argument("--root", default="")
    parser.add_argument("--name", default="")
    parser.add_argument("--limit", type=int, default=15)
    parser.add_argument("--workers", type=int, default=None,
                        help="parallel evidence lanes (default: machine)")
    parser.add_argument(
        "--learning-stats", action="store_true",
        help="credit live department-learning ledger outcomes "
             "(reads $NM_HOME; default grading is tree-only)")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "health":
        print(json.dumps(health(), indent=2, sort_keys=True,
                         default=str))
        return 0
    if args.action == "selftest":
        proof = self_proof()
        print(json.dumps(proof, indent=2, sort_keys=True, default=str))
        return 0 if proof["ok"] else 2
    try:
        live_stats = None
        if args.learning_stats:
            try:
                from ..core.department_learning import \
                    all_department_stats
            except ImportError:  # standalone script: load by path
                import importlib.util as _ilu2

                _spec2 = _ilu2.spec_from_file_location(
                    "department_learning_sibling",
                    Path(__file__).resolve().parent.parent
                    / "core" / "department_learning.py")
                _dl = _ilu2.module_from_spec(_spec2)  # type: ignore[arg-type]
                sys.modules[_spec2.name] = _dl
                _spec2.loader.exec_module(_dl)  # type: ignore[union-attr]
                all_department_stats = _dl.all_department_stats
            live_stats = {row["department"]: row
                          for row in all_department_stats()}
        report = build_departments(args.root or None,
                                   learning_stats=live_stats,
                                   workers=args.workers)
        if args.action in ("departments", "weakest"):
            print(render_departments(report, args.limit))
        elif args.action == "department":
            if not args.name:
                parser.error("department action needs --name")
            print(render_department(report, args.name))
        else:
            print(json.dumps(report.to_dict(args.limit), indent=2,
                             sort_keys=True))
    except (FileNotFoundError, LookupError) as exc:
        print(f"godtier departments: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
