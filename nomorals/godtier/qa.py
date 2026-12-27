"""QA department: verifies the studio's own proxies before shipping.

Weights sum to 100, specialists cover every component exactly
once, scores are in range and equal their component sums, ordering
is deterministic, parse errors are flagged, rankings are
consistent, work-queue paths are repo truth.  QA failure is
reported on the card, never hidden: the scorecard advises, the
owner decides, and a broken proxy must say so.
"""

from __future__ import annotations

from typing import Any

from .grading import SPECIALISTS
from .records import (
    COMPONENT_MAX as _COMPONENT_MAX,
)
from .records import DISCLAIMER, Scorecard

__all__ = ["QADepartment"]

class QADepartment:
    """Audits the scorecard itself; failure is reported, never hidden."""

    name = "qa"
    mandate = ("verify weights, specialist coverage, score arithmetic, "
               "deterministic ordering, and ranking consistency")

    def verify(self, card: Scorecard) -> dict[str, Any]:
        """Run all QA checks over an assembled card."""
        checks: list[dict[str, Any]] = []

        def check(name: str, ok: bool, detail: str) -> None:
            checks.append({"check": name, "ok": bool(ok),
                           "detail": detail})

        total = sum(_COMPONENT_MAX.values())
        check("weights-sum-100", abs(total - 100.0) < 1e-9,
              f"component maxima sum to {total}")
        covered = [s.component for s in SPECIALISTS]
        check("specialists-cover-components",
              sorted(covered) == sorted(_COMPONENT_MAX)
              and len(covered) == len(set(covered)),
              f"specialists={covered}")
        check("scores-in-range",
              all(0.0 <= m.score <= 100.0 for m in card.modules),
              f"{len(card.modules)} modules checked")
        check("component-sums-match-scores",
              all(abs(sum(m.components.values()) - m.score) < 0.02
                  or bool(m.parse_error) for m in card.modules),
              "score equals sum of specialist components")
        check("deterministic-ordering",
              [m.module for m in card.modules]
              == sorted(m.module for m in card.modules)
              and [(c.module, c.line) for c in card.classes]
              == sorted((c.module, c.line) for c in card.classes),
              "modules and classes sorted by name/line")
        check("every-module-classified",
              all(m.layer and m.package and m.path
                  for m in card.modules),
              "layer, package, and repo path present for all modules")
        broken = [m for m in card.modules if m.parse_error]
        check("parse-errors-flagged",
              all(m.score == 0.0 and "syntax-error" in m.flags
                  for m in broken),
              f"{len(broken)} parse errors, all scored 0 and flagged")
        weakest = card.weakest_modules(50)
        check("rankings-consistent",
              [m.score for m in weakest]
              == sorted(m.score for m in weakest),
              "weakest ranking is ascending by score")
        check("work-queue-paths-present",
              all(m.path.endswith(".py") for m in weakest),
              "work-queue entries carry repo-relative .py paths")
        notes = [
            DISCLAIMER,
            "test mapping is by import reference or filename; a module "
            "tested only indirectly may read as untested",
            "stub-marker scan is textual; markers inside strings or "
            "docs count too",
        ]
        return {
            "ok": all(c["ok"] for c in checks),
            "checks": checks,
            "notes": notes,
        }


# ---------------------------------------------------------------------------
# Direction — the studio itself: brief, pipeline, sign-off.
# ---------------------------------------------------------------------------
