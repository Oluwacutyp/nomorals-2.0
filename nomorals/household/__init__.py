"""Household — the shared layer on top of per-person family state.

Reachable end-to-end (census #15): :class:`HouseholdService` +
``/household`` chat handler here, brain tool
``nomorals/tools/household_standalone.py``, CLI
``nomorals/cmdline/commands/household.py``. Shared-file wiring
snippets live in ``docs/HEALTH_LIFE_PEOPLE.md``.
"""

from .household import ROLE_RANK, Household
from .query import (
    HOUSEHOLD_QUERY_ACTIONS,
    household_is_write,
    household_query,
    format_household_query,
)
from .service import (
    HouseholdService,
    buttons_for_household,
    handle_household_command,
)

__all__ = ["ROLE_RANK", "Household", "HouseholdService",
           "buttons_for_household", "handle_household_command",
           "HOUSEHOLD_QUERY_ACTIONS", "household_is_write",
           "household_query", "format_household_query"]
