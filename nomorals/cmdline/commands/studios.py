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

from typing import Any


def _words(args: Any) -> list[str]:
    return [str(w) for w in (getattr(args, "studio_args", None) or [])]


def _cmd_godtier(args: Any, context: Any) -> int:
    """God-tier scorecard studio: completeness census + work queue."""
    from ...godtier.scorecard import main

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
