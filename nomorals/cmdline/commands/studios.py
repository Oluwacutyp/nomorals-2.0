"""``nm godtier`` / ``nm verify-matrix`` / ``nm deep-eval`` — wave-2
studios on the system surface.

Each organ is a corporation that stands alone (its own departments,
pipeline, QA, quality bar, proven by running it alone) and composes
into the one system: same registry tools the brain calls
(``godtier_scorecard``, ``verification_matrix``, ``deep_eval``),
same stores, same policy. The CLI grammar belongs to the organ;
these handlers pass words through verbatim so there is exactly one
interface per studio, never a parallel parser to drift.
"""

from __future__ import annotations

__all__ = [
    "_cmd_godtier",
    "_cmd_verify_matrix",
    "_cmd_wiki",
    "_cmd_recruit",
    "_cmd_deep_eval",
    "_cmd_ladder",
    "_cmd_tier0_rollback",
    "_cmd_museum_failures",
    "_cmd_archives",
    "_cmd_verification",
    "_cmd_console",
    "_cmd_careers",
    "_cmd_assets",
    "_cmd_retrieval",
    "_cmd_hijack_guard",
]

from typing import Any


def _words(args: Any) -> list[str]:
    return [str(w) for w in (getattr(args, "studio_args", None) or [])]


def _cmd_godtier(args: Any, context: Any) -> int:
    """God-tier scorecard studio: completeness census + work queue."""
    from ...godtier.__main__ import main

    return main(_words(args))


def _cmd_verify_matrix(args: Any, context: Any) -> int:
    """Verification studio: verified/unverified capability matrix."""
    from ...tools.verification import main

    return main(_words(args))


def _cmd_wiki(args: Any, context: Any) -> int:
    """Wiki department: pages, index search, integrity, learning."""
    from ...wiki.operations import main

    return main(_words(args))


def _cmd_recruit(args: Any, context: Any) -> int:
    """Recruitment department: vacancies, pipeline, funnel, learning."""
    from ...recruitment.operations import main

    return main(_words(args))


def _cmd_deep_eval(args: Any, context: Any) -> int:
    """Deep eval studio: department quality bars beyond braineval."""
    from ...tools.deep_eval import main

    return main(_words(args))


def _cmd_ladder(args: Any, context: Any) -> int:
    """Capability ladder: vertical missions, held-out learning proof."""
    from ...capability_ladder.__main__ import main

    return main(_words(args))


# Wave-14 department commands: each delegates verbatim to the
# department corporation's own main() — one grammar per department,
# the same surface ``python -m nomorals.<dept>`` proves standalone.

def _cmd_tier0_rollback(args: Any, context: Any) -> int:
    """Tier0 rollback department: demo/doctor/health/metrics/learning."""
    from ...tier0_rollback.__main__ import main

    return main(_words(args))


def _cmd_museum_failures(args: Any, context: Any) -> int:
    """Museum failures department: demo/doctor/health/metrics/learning."""
    from ...museum_failures.corporation import main

    return main(_words(args))


def _cmd_archives(args: Any, context: Any) -> int:
    """Archives department: demo/doctor/health/metrics/learning."""
    from ...archives.department import main

    return main(_words(args))


def _cmd_verification(args: Any, context: Any) -> int:
    """Verification department: demo/doctor/health/metrics/learning/gaps."""
    from ...verification.department import main

    return main(_words(args))


def _cmd_console(args: Any, context: Any) -> int:
    """Console department: demo/doctor/health/json/tool-spec."""
    from ...console.department import main

    return main(_words(args))


def _cmd_careers(args: Any, context: Any) -> int:
    """Careers department: demo/doctor/health + pipeline verbs."""
    from ...careers.department import main

    return main(_words(args))


def _cmd_assets(args: Any, context: Any) -> int:
    """Assets department: demo/doctor/health/list/due/costs/metrics."""
    from ...assets.department import main

    return main(_words(args))


def _cmd_retrieval(args: Any, context: Any) -> int:
    """Retrieval department: parity verbs + legacy demo/doctor/health."""
    from ...retrieval.__main__ import main

    return main(_words(args))


def _cmd_hijack_guard(args: Any, context: Any) -> int:
    """Hijack guard: demo/check/health/metrics/learning/qa.

    Owner-sovereignty pre-write authorization for delegated work;
    Devon direct / override / self-provisioning always allowed.
    """
    from ...core.hijack_guard import main

    return main(_words(args))
