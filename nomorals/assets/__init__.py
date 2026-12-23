"""Assets — vehicle / device / appliance maintenance (MORE_TO_ADD gap 7).

Domain: :mod:`.maintenance` (registry, service records, reminders,
forecasts, auditable costs, durable/recovery ledger). Corporation:
:mod:`.department` (lanes, metrics, learning, QA, standalone proof).
Surface: :mod:`.surface` (tool registration + API-shaped dispatch).
"""

from .maintenance import (
    ASSET_KINDS,
    Asset,
    AssetLedger,
    Reminder,
    ServiceRecord,
    known_kinds,
    register_kind,
)

__all__ = [
    "ASSET_KINDS", "Asset", "AssetLedger", "Reminder", "ServiceRecord",
    "known_kinds", "register_kind",
]
