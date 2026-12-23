"""The partner runtime package (Wave H3 split of partner_runtime.py).

Public surface (all ``is``-identical to the historical
``nomorals.agents.partner_runtime`` names):

* :class:`PartnerBrain` — stateless-per-message cognition (.brain)
* :class:`PartnerRuntime` — the cross-platform loop (.runtime + mixins)
* :class:`PresenceOutcome` — one message's presence result (.outcome)
* ``_key_set`` / ``_direct_approve`` / ``_direct_deny`` — proposal helpers
  (.approvals), also re-exported by the ``partner_runtime`` facade.
"""

from __future__ import annotations

from .approvals import _direct_approve, _direct_deny, _key_set
from .brain import PartnerBrain
from .outcome import PresenceOutcome
from .runtime import PartnerRuntime

__all__ = [
    "PartnerBrain", "PartnerRuntime", "PresenceOutcome",
    "PartnerPipeline", "partner_sizing", "record_partner_outcome",
    "run_partner_department", "partner_department_status",
    "partner_department_health",
]


# Department organ surface, lazily loaded so
# ``python -m nomorals.agents.partner.department`` stays clean and
# importing the package never pays for the studio organ.
_DEPARTMENT_EXPORTS = {
    "PartnerPipeline": "PartnerPipeline",
    "partner_sizing": "partner_sizing",
    "record_partner_outcome": "record_partner_outcome",
    "run_partner_department": "run_partner_department",
    "partner_department_status": "department_status",
    "partner_department_health": "health",
}


def __getattr__(name: str):
    target = _DEPARTMENT_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no "
                             f"attribute {name!r}")
    from . import department as _department
    return getattr(_department, target)
