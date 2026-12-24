"""Trial workflow: research → signup assists (as many accounts as the
owner wants) → encrypted credential vault → delivery on
WhatsApp/Telegram (whichever are live)."""

from .flow import TrialFlow, active_delivery_platforms, new_id
from .vault import TrialVault, TrialVaultCapError

__all__ = ["TrialFlow", "TrialVault", "TrialVaultCapError", "active_delivery_platforms", "new_id"]
