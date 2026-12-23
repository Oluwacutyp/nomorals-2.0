"""Aggregation department: package/layer rollups and rankings.

Rolls module grades into recursive package aggregates (blend of
line-weighted and plain means, so neither one huge file nor many
trivia can hide the truth) and ranks weakest/strongest.  Pure and
deterministic: same module scores in, same aggregates out.
"""

from __future__ import annotations

from .records import (
    ModuleScore,
    PackageScore,
    grade_for,
    layer_for,
)
from .records import (
    median as _median,
)

__all__ = ["AggregationDepartment"]

class AggregationDepartment:
    """Rolls module grades into recursive package aggregates."""

    name = "aggregation"
    mandate = "package/layer rollups and weakest/strongest rankings"

    def packages(self, modules: list[ModuleScore],
                 prefix: str) -> list[PackageScore]:
        """Recursive aggregates for every ancestor package."""
        groups: dict[str, list[ModuleScore]] = {}
        for mod in modules:
            parts = mod.module.split(".")
            ancestors = {".".join(parts[:i]) for i in range(1, len(parts))}
            if mod.path.endswith("__init__.py") or mod.module == prefix:
                ancestors.add(mod.module)
            for anc in ancestors:
                if anc:
                    groups.setdefault(anc, []).append(mod)
        out: list[PackageScore] = []
        for name in sorted(groups):
            mods = groups[name]
            weight = sum(max(m.lines, 1) for m in mods)
            weighted = sum(m.score * max(m.lines, 1)
                           for m in mods) / weight
            plain = sum(m.score for m in mods) / len(mods)
            # Blend: pure line-weighting lets one huge file hide many
            # small stub modules; pure mean lets trivia dominate.
            score = (weighted + plain) / 2.0
            grades: dict[str, int] = {}
            for mod in mods:
                grades[mod.grade] = grades.get(mod.grade, 0) + 1
            weakest = min(mods, key=lambda m: (m.score, m.module))
            out.append(PackageScore(
                package=name,
                layer=layer_for(name + ".x") if name != prefix else "root",
                modules=len(mods), lines=sum(m.lines for m in mods),
                score=round(score, 2),
                median=_median(sorted(m.score for m in mods)),
                minimum=weakest.score, grade=grade_for(score),
                grades=grades,
                untested=sum(1 for m in mods
                             if not m.tested and m.kind != "trivial"),
                stub_markers=sum(m.stub_markers for m in mods),
                weakest_module=weakest.module,
            ))
        return out


# ---------------------------------------------------------------------------
# QA department — verifies the studio's own proxies before shipping.
# ---------------------------------------------------------------------------
