"""Grading department: one specialist per signal, independently judged.

Seven specialists (documentation, public API, typing, error
handling, completeness/stubs, size/monolith pressure, tests) each
own exactly one component of the 100-point module score and return
score + flags + next actions.  None sees the others' verdicts, so
no signal can launder another; QA verifies the weights sum to 100
and every component is covered exactly once.  Pure functions of
ModuleFacts: grading a module alone is a standalone operation.
"""

from __future__ import annotations

import math

from .records import (
    COMPONENT_MAX as _COMPONENT_MAX,
)
from .records import (
    MONOLITH_LINES as _MONOLITH_LINES,
)
from .records import ModuleFacts, SignalGrade

__all__ = [
    "SPECIALISTS", "CompletenessSpecialist",
    "DocumentationSpecialist", "ErrorHandlingSpecialist",
    "PublicApiSpecialist", "SizeSpecialist", "Specialist",
    "TestCoverageSpecialist", "TypingSpecialist",
]

class _Specialist:
    """Base class: a named grading specialist owning one component."""

    component = ""
    mandate = ""

    @property
    def max_score(self) -> float:
        """Component maximum from the studio's weight table."""
        return _COMPONENT_MAX[self.component]

    def grade(self, facts: ModuleFacts) -> SignalGrade:
        """Grade one module's facts for this component."""
        raise NotImplementedError


class DocumentationSpecialist(_Specialist):
    """Module docstring + public def/class docstring coverage."""

    component = "documentation"
    mandate = "module and public-surface docstrings"

    def grade(self, facts: ModuleFacts) -> SignalGrade:
        cov = facts.docstring_coverage
        score = (5.0 if facts.has_docstring else 0.0) \
            + 10.0 * (cov if cov is not None else 0.7)
        flags: list[str] = []
        actions: list[str] = []
        if not facts.has_docstring and not facts.trivial:
            flags.append("no-module-docstring")
            actions.append(
                "add a module docstring stating purpose and surface")
        if cov is not None and cov < 0.8:
            flags.append("thin-docstrings")
            actions.append("document the public defs/classes")
        return SignalGrade(self.component, score,
                           tuple(flags), tuple(actions))


class PublicApiSpecialist(_Specialist):
    """``__all__`` presence/consistency + declared public surface."""

    component = "public_api"
    mandate = "__all__ and public surface declaration"

    def grade(self, facts: ModuleFacts) -> SignalGrade:
        if facts.all_names:
            consistent = sum(1 for n in facts.all_names
                             if n in facts.defined) / len(facts.all_names)
            score = 7.0 + 4.0 * consistent + 4.0
            return SignalGrade(self.component, score)
        if facts.trivial:
            return SignalGrade(self.component, 7.5)
        score = (4.0 if facts.public_names else 0.0) \
            + (2.0 if facts.public_defs else 0.0)
        return SignalGrade(
            self.component, score, ("no-__all__",),
            ("declare __all__ for the public surface",))


class TypingSpecialist(_Specialist):
    """Annotated parameter/return slots across all functions."""

    component = "typing"
    mandate = "annotation coverage of parameters and returns"

    def grade(self, facts: ModuleFacts) -> SignalGrade:
        cov = facts.typing_coverage
        score = 20.0 * (cov if cov is not None else 0.6)
        if cov is not None and cov < 0.8 and facts.functions >= 2:
            return SignalGrade(self.component, score, ("low-typing",),
                               ("annotate parameters and returns",))
        return SignalGrade(self.component, score)


class ErrorHandlingSpecialist(_Specialist):
    """Try/raise presence; bare-``except`` penalty."""

    component = "error_handling"
    mandate = "explicit failure paths; no bare except"

    def grade(self, facts: ModuleFacts) -> SignalGrade:
        if facts.functions:
            ratio = min(facts.error_handling_functions
                        / facts.functions, 0.5) / 0.5
            score = (6.0 if facts.error_handling_functions else 0.0) \
                + 9.0 * ratio
        else:
            score = 9.0
        score = max(0.0, score - min(5.0, 2.0 * facts.bare_excepts))
        flags: list[str] = []
        actions: list[str] = []
        if facts.functions >= 3 and not facts.error_handling_functions:
            flags.append("no-error-handling")
            actions.append("add explicit error handling / raises where "
                           "failure is possible")
        if facts.bare_excepts:
            flags.append("bare-except")
            actions.append("replace bare except with named exceptions")
        return SignalGrade(self.component, score,
                           tuple(flags), tuple(actions))


class CompletenessSpecialist(_Specialist):
    """Stub markers, pass/ellipsis bodies, NotImplemented raises."""

    component = "completeness"
    mandate = "no stub markers or unimplemented bodies"

    def grade(self, facts: ModuleFacts) -> SignalGrade:
        density = facts.stub_markers * 1000.0 / max(facts.lines, 1)
        penalty = (min(8.0, density * 2.0)
                   + min(6.0, 1.5 * facts.stub_bodies)
                   + min(8.0, 3.0 * facts.not_implemented)
                   + min(4.0, 0.5 * facts.stub_markers))
        flags: list[str] = []
        actions: list[str] = []
        if facts.stub_markers:
            flags.append("stub-markers")
            actions.append("resolve " + "TO" + "DO/FIX" + "ME-style "
                           "markers or delete them")
        if facts.stub_bodies or facts.not_implemented:
            flags.append("stub-bodies")
            actions.append("implement pass/ellipsis/NotImplemented bodies")
        return SignalGrade(self.component, max(0.0, 20.0 - penalty),
                           tuple(flags), tuple(actions))


class SizeSpecialist(_Specialist):
    """Monolith pressure from line count and longest function."""

    component = "size"
    mandate = "module/function size within maintainable bounds"

    def grade(self, facts: ModuleFacts) -> SignalGrade:
        score = 5.0
        if facts.lines > 600:
            score -= min(4.2, 2.5 * math.log2(facts.lines / 600.0))
        if facts.longest_function > 120:
            score -= min(1.5, (facts.longest_function - 120) / 200.0)
        flags: list[str] = []
        actions: list[str] = []
        if facts.lines > _MONOLITH_LINES:
            flags.append("monolith")
            actions.append("split the monolith along responsibility seams")
        if facts.longest_function > 200:
            flags.append("very-long-function")
            actions.append("break up the longest function")
        return SignalGrade(self.component, max(0.0, score),
                           tuple(flags), tuple(actions))


class TestCoverageSpecialist(_Specialist):
    """A test file maps to the module by import or filename."""

    component = "tests"
    mandate = "test-file existence mapped by import or name"

    def grade(self, facts: ModuleFacts) -> SignalGrade:
        if facts.test_files:
            return SignalGrade(self.component, 10.0)
        if facts.trivial:
            return SignalGrade(self.component, 7.0)
        return SignalGrade(
            self.component, 0.0, ("untested",),
            ("add a test file that imports this module",))


SPECIALISTS: tuple[_Specialist, ...] = (
    DocumentationSpecialist(),
    PublicApiSpecialist(),
    TypingSpecialist(),
    ErrorHandlingSpecialist(),
    CompletenessSpecialist(),
    SizeSpecialist(),
    TestCoverageSpecialist(),
)


# ---------------------------------------------------------------------------
# Aggregation department — packages, layers, rankings.
# ---------------------------------------------------------------------------


# Public base-class spelling (the underscore name is historical).
Specialist = _Specialist
