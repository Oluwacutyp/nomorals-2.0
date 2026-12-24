"""Native home & hardware backends (Echelon Wave 6).

Home Assistant is no longer the only wired smart-home backend:
:class:`WemoBackend` (Belkin WeMo, native UPnP/SOAP — the ``wemo.rs``
pattern) and :class:`RazberryBackend` (Z-Wave via a RaZberry/Z-Way
controller's HTTP JSON API — the ``razberry.rs`` pattern) join it under
one contract (:class:`HomeBackend`): capability data, read-only
discovery that degrades to named errors, and a single gated control
seam.

**Gate posture (owner rule, warn-first):** discovery and reads are
open; control of any device is OFF until the owner enables it per
device through :class:`ControlGate` (surfaced on
``SmartHomeIntegration`` as ``enable_device_control`` /
``disable_device_control``).  A control call on a non-enabled device
raises :class:`ControlNotEnabledError` before any transport use.

Wave 27 adds the department layers above the backends: unified
device registry (multi-route dedupe), local scenes/routines,
presence, energy, safety interlocks with owner sovereignty,
Matter/HomeKit/Alexa/Google/HA bridge translation + multi-admin,
and away parity (offline queue, state sync), composed by
:class:`HomeHub`.  See ``docs/WAVE27_HOME.md``.  Wave 28 wires the
hub into chat/CLI/brain surfaces (:mod:`.surface`), feeds sun
routines from a local NOAA provider (:mod:`.sun`) and samples metered
devices into the energy ledger (:mod:`.energy_poll`).  See
``docs/WAVE28_HOME.md``.  Wave 32 deepens home/away: geofence
presence + away/return planning (:mod:`.geofence`), energy
optimization (:mod:`.energy_opt`), device health (:mod:`.health`)
and routine learning (:mod:`.learning`), all on the shared surface.
See ``docs/WAVE32_HOME.md``.  Wave 35 deepens home/away again:
Matter + Home Assistant bridge adapters over strict fake transports
(:mod:`.matter_ha`), away security patrol (:mod:`.patrol`), energy
arbitrage with import/export spread + degradation + V2G
(:mod:`.arbitrage`) and multi-home tenancy with per-home principals
(:mod:`.tenants`), all on the shared surface.  See
``docs/WAVE35_HOME.md``.

The emulator doubles in :mod:`.emulators` are the test oracles: strict
protocol servers with assertion logs, implemented independently of
the backends.
"""

from __future__ import annotations

from .arbitrage import EnergyArbitrage, MarketSlot
from .away import Command, CommandQueue, StateSync
from .bridges import (
    ECOSYSTEMS,
    FakeEcosystemTransport,
    MultiAdmin,
    export_devices,
    import_devices,
    parity_report,
)
from .contract import BackendCapabilities, HomeBackend, HomeDevice, clamp_int
from .energy import EnergyLedger, Tariff
from .energy_opt import DeferrableLoad, EnergyOptimizer, Slot
from .energy_poll import EnergyPoller, extract_watts
from .errors import ControlNotEnabledError, HomeDeviceNotFoundError
from .fakes import FakeHomeBackend
from .gate import ControlGate
from .geofence import (
    AwayPlanner,
    GeofenceEngine,
    LocationFix,
    Zone,
    haversine_m,
)
from .health import DeviceHealthMonitor
from .hub import HomeHub
from .learning import ObservedAction, RoutineLearner
from .matter_ha import (
    FakeHATransport,
    FakeMatterTransport,
    HomeAssistantBridgeBackend,
    MatterBridgeBackend,
)
from .patrol import SecurityPatrol
from .tenants import HomeTenancy
from .presence import Person, PresenceTracker
from .registry import DeviceRecord, DeviceRegistry, Route
from .safety import InterlockEngine, Principal
from .scenes import Action, Routine, RoutineEngine, Scene, Trigger
from .subscriptions import (
    WemoSubscription,
    WemoSubscriptionManager,
    parse_state,
)
from .sun import SunTimesProvider, provider_from_env, sun_times
from .surface import ACTIONS as HOME_ACTIONS
from .surface import HomeSurface
from .wemo import UrllibWemoTransport, WemoBackend
from .zwave import RazberryBackend, UrllibZwaveTransport

__all__ = [
    "EnergyArbitrage",
    "FakeHATransport",
    "FakeMatterTransport",
    "HomeAssistantBridgeBackend",
    "HomeTenancy",
    "MarketSlot",
    "MatterBridgeBackend",
    "SecurityPatrol",
    "AwayPlanner",
    "DeferrableLoad",
    "DeviceHealthMonitor",
    "EnergyOptimizer",
    "GeofenceEngine",
    "LocationFix",
    "ObservedAction",
    "RoutineLearner",
    "Slot",
    "Zone",
    "haversine_m",
    "sun_times",
    "provider_from_env",
    "extract_watts",
    "SunTimesProvider",
    "HOME_ACTIONS",
    "HomeSurface",
    "EnergyPoller",
    "ECOSYSTEMS",
    "Action",
    "BackendCapabilities",
    "Command",
    "CommandQueue",
    "DeviceRecord",
    "DeviceRegistry",
    "EnergyLedger",
    "FakeEcosystemTransport",
    "FakeHomeBackend",
    "HomeHub",
    "InterlockEngine",
    "MultiAdmin",
    "Person",
    "PresenceTracker",
    "Principal",
    "Route",
    "Routine",
    "RoutineEngine",
    "Scene",
    "StateSync",
    "Tariff",
    "Trigger",
    "export_devices",
    "import_devices",
    "parity_report",
    "ControlGate",
    "ControlNotEnabledError",
    "HomeBackend",
    "HomeDevice",
    "HomeDeviceNotFoundError",
    "RazberryBackend",
    "UrllibWemoTransport",
    "UrllibZwaveTransport",
    "WemoBackend",
    "WemoSubscription",
    "WemoSubscriptionManager",
    "clamp_int",
    "parse_state",
]
