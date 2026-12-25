"""integrations department: email/calendar/market/mqtt/smarthome/payments honest backends. Complete corporation, standalone-proven. (wave 11)"""
from __future__ import annotations

__all__=["register"]
from ..integrations.department import register_tool as _r


def register(registry):
    return _r(registry)
