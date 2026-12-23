"""Reporting department: human text; versioned JSON lives on Scorecard.

Summary / weakest work queue / package / module renderings of the
signed card.  Every rendering carries the proxies-not-proof
disclaimer; rankings are a work queue for a brain to inspect,
never a verdict and never a gate on the owner.
"""

from __future__ import annotations

from .records import (
    COMPONENT_MAX as _COMPONENT_MAX,
)
from .records import DISCLAIMER, SCHEMA, ModuleScore, Scorecard

__all__ = [
    "ReportingDepartment", "render_module", "render_package",
    "render_summary", "render_weakest",
]

def _module_line(mod: ModuleScore) -> str:
    """One-line human summary of a module grade."""
    flags = ",".join(mod.flags) if mod.flags else "-"
    return (f"{mod.score:6.1f} {mod.grade:<9} {mod.module} "
            f"({mod.lines} lines, {mod.classes} classes, "
            f"{mod.functions} fns) [{flags}]")


class ReportingDepartment:
    """Renders the signed card for humans; JSON schema is versioned."""

    name = "reporting"
    mandate = ("human rankings with next actions plus stable "
               "versioned JSON for other organs")

    def summary(self, card: Scorecard, limit: int = 20) -> str:
        """Whole-system summary: studio, totals, layers, rankings."""
        summary = card.summary_dict(limit)
        totals = summary["totals"]
        lines = [
            "GOD-TIER SCORECARD STUDIO",
            DISCLAIMER,
            "",
            f"schema={SCHEMA} root={card.root} "
            f"prefix={card.prefix or '(none)'}",
            f"modules={totals['modules']} classes={totals['classes']} "
            f"functions={totals['functions']} lines={totals['lines']} "
            f"packages={totals['packages']} "
            f"test_files={totals['test_files_scanned']}",
            f"score (line-weighted)={totals['score_line_weighted']} "
            f"[{totals['grade']}] median(non-trivial)="
            f"{totals['score_median_nontrivial']}",
            f"grades={summary['grades']}",
            f"untested={totals['untested_modules']} "
            f"monoliths={totals['monoliths']} "
            f"stub_markers={totals['stub_markers']} "
            f"not_implemented={totals['not_implemented']} "
            f"parse_errors={totals['parse_errors']}",
            "",
            "Studio departments:",
        ]
        for dept in card.studio.get("departments", []):
            lines.append(f"  {dept['name']:<12} {dept['mandate']}")
            for spec in dept.get("specialists", []):
                lines.append(f"    - {spec['component']:<16} "
                             f"max={spec['max_score']:.0f} "
                             f"{spec['mandate']}")
        lines.append("Pipeline:")
        for step in card.studio.get("pipeline", []):
            lines.append(f"  {step['stage']:<34} {step['outputs']}")
        qa = card.studio.get("qa", {})
        lines.append(f"QA: ok={qa.get('ok')} "
                     f"checks={len(qa.get('checks', []))} "
                     f"failed={[c['check'] for c in qa.get('checks', []) if not c['ok']]}")
        lines += ["", "Layers:"]
        for name, agg in summary["layers"].items():
            lines.append(
                f"  {name:<11} score={agg['score']:6.1f} "
                f"modules={agg['modules']:<5} lines={agg['lines']:<8} "
                f"untested={agg['untested']}")
        lines += ["", "Weakest packages (>=5 modules when possible):"]
        for pkg in card.weakest_packages(limit):
            lines.append(
                f"  {pkg.score:6.1f} {pkg.grade:<9} {pkg.package} "
                f"(modules={pkg.modules} lines={pkg.lines} "
                f"untested={pkg.untested} weakest={pkg.weakest_module})")
        lines += ["", "Weakest modules (work queue):"]
        lines += ["  " + _module_line(m)
                  for m in card.weakest_modules(limit)]
        lines += ["", "Strongest modules:"]
        lines += ["  " + _module_line(m)
                  for m in card.strongest_modules(limit)]
        return "\n".join(lines)

    def weakest(self, card: Scorecard, limit: int = 20,
                include_trivial: bool = False) -> str:
        """Weakest-module ranking with next actions."""
        lines = ["WEAKEST MODULES (work queue)", DISCLAIMER, ""]
        for mod in card.weakest_modules(limit, include_trivial):
            lines.append(_module_line(mod))
            for action in mod.next_actions:
                lines.append(f"    -> {action}")
        return "\n".join(lines)

    def package(self, card: Scorecard, name: str,
                limit: int = 20) -> str:
        """Package report: aggregate plus weakest members."""
        pkg = card.find_package(name)
        if pkg is None:
            raise LookupError(f"no package matches {name!r}")
        members = [m for m in card.modules
                   if m.module == pkg.package
                   or m.module.startswith(pkg.package + ".")]
        members.sort(key=lambda m: (m.score, m.module))
        lines = [
            f"PACKAGE {pkg.package} [{pkg.layer}]",
            DISCLAIMER, "",
            f"score={pkg.score} [{pkg.grade}] median={pkg.median} "
            f"min={pkg.minimum} modules={pkg.modules} "
            f"lines={pkg.lines} untested={pkg.untested} "
            f"stub_markers={pkg.stub_markers}",
            f"grades={dict(sorted(pkg.grades.items()))}",
            "", "Weakest members:",
        ]
        lines += ["  " + _module_line(m) for m in members[:limit]]
        return "\n".join(lines)

    def module(self, card: Scorecard, name: str) -> str:
        """Single-module report with component breakdown."""
        mod = card.find_module(name)
        if mod is None:
            raise LookupError(f"no module matches {name!r}")
        lines = [
            f"MODULE {mod.module}", DISCLAIMER, "",
            f"path={mod.path} package={mod.package} layer={mod.layer} "
            f"kind={mod.kind} lines={mod.lines}",
            f"score={mod.score} [{mod.grade}] classes={mod.classes} "
            f"functions={mod.functions} "
            f"longest_function={mod.longest_function}",
            f"has_docstring={mod.has_docstring} has_all={mod.has_all} "
            f"docstring_coverage={mod.docstring_coverage} "
            f"typing_coverage={mod.typing_coverage}",
            f"error_handling_functions={mod.error_handling_functions} "
            f"bare_excepts={mod.bare_excepts} "
            f"stub_markers={mod.stub_markers} "
            f"stub_bodies={mod.stub_bodies} "
            f"not_implemented={mod.not_implemented}",
            f"public_names={mod.public_names}",
            f"test_files={mod.test_files}",
            "", "Components (specialist verdicts):",
        ]
        for key in sorted(_COMPONENT_MAX):
            lines.append(f"  {key:<16} {mod.components[key]:6.2f} / "
                         f"{_COMPONENT_MAX[key]:.0f}")
        lines += ["", f"flags={mod.flags}"]
        lines += [f"  -> {action}" for action in mod.next_actions]
        if mod.parse_error:
            lines.append(f"parse_error={mod.parse_error}")
        return "\n".join(lines)


_REPORTING = ReportingDepartment()


def render_summary(card: Scorecard, limit: int = 20) -> str:
    """Human-readable whole-system summary (reporting department)."""
    return _REPORTING.summary(card, limit)


def render_weakest(card: Scorecard, limit: int = 20,
                   include_trivial: bool = False) -> str:
    """Human-readable weakest ranking (reporting department)."""
    return _REPORTING.weakest(card, limit, include_trivial)


def render_package(card: Scorecard, name: str, limit: int = 20) -> str:
    """Human-readable package report (reporting department)."""
    return _REPORTING.package(card, name, limit)


def render_module(card: Scorecard, name: str) -> str:
    """Human-readable module report (reporting department)."""
    return _REPORTING.module(card, name)
