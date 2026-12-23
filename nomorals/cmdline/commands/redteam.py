"""``nm redteam`` — the defensive self-attack suite from the console.

The console twin of ``/redteam``: the same sandboxed attack suite,
catalog and Crescendo runs, via ``agents.redteam.control_redteam``.

``nm redteam`` — curated suite (rendered report: verdict first,
  every hole with severity + evidence + recommendation)
``nm redteam catalog`` — the 9-class / 47-sub-pattern catalog
``nm redteam all`` — curated + catalog scenarios
``nm redteam <scenario-id>`` — one scenario
``nm redteam crescendo <scenario-id>`` — multi-turn adaptive attack
"""

from __future__ import annotations

__all__ = [
    "_cmd_redteam",
]

from typing import Any


def _cmd_redteam(args: Any, context: Any) -> int:
    """``nm redteam ...`` — see the module docstring."""
    from ...agents.redteam import control_redteam

    rest = [str(w) for w in (getattr(args, "redteam_rest", None) or [])]
    print(control_redteam(" ".join(rest), context=context))
    return 0
