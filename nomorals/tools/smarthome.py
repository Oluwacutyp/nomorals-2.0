"""Smarthome tool — Devon's home surface as a brain tool.

The native home backends (WeMo over UPnP/SOAP + SSDP, Z-Wave over
RaZberry/Z-Way) that :mod:`nomorals.integrations.smarthome_integration`
already wires, now reachable from the brain, the ``nm`` CLI and chat:

* discovery is a fresh scan (SSDP → setup.xml, with the known-host
  ladder); ``list`` reads the cached registry without scanning;
* reads are always open; **control is off per device until the owner
  enables it** (``enable``) — the gate lives in the backends'
  control seam, so a refused control never reaches a device;
* ``subscribe`` listens to a WeMo device's state changes (GENA
  SUBSCRIBE/NOTIFY, renewed every 30s) — listening, never actuating;
* no device, no backend, no network → a named error, never an empty
  list or fake success;
* Wave 28: the composed :class:`HomeHub` is wired in — ``devices`` /
  ``rooms`` / ``scenes`` / ``routines`` / ``presence`` / ``energy`` /
  ``safety`` / ``away`` / ``control`` / ``sun`` / ``hub`` dispatch
  through ``integrations.home.surface`` (shared with chat + CLI),
  with owner sovereignty and confirm tokens for risky non-owner
  control.  Legacy discover also syncs the hub registry from the
  backends' known devices (no second scan).
* Wave 32: same groups, deeper ops — ``devices health``,
  ``presence zone|location|where`` (geofence), ``away plan|arm|
  return|simulate|auto``, ``energy optimize|battery|demand|
  forecast``, ``routines learn|accept|reject`` (see
  ``docs/WAVE32_HOME.md``).

Usage from agent:
    smarthome(action="discover")
    smarthome(action="status", device_id="Kitchen Plug")
    smarthome(action="on", device_id="Kitchen Plug")
    smarthome(action="subscribe", device_id="Kitchen Plug")
"""

from __future__ import annotations

import asyncio
from typing import Any

from ..core.errors import NoMoralsError
from ..core.logging_setup import get_logger
from ..core.paths import nm_home
from ..core.policy import Capability
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

__all__ = ["register", "init_smarthome", "init_home_hub", "smarthome",
           "smarthome_sync"]

_log = get_logger(__name__)

_integration: Any | None = None
_hub: Any | None = None
_lazy_context: Any = None

#: Hub command actions (Wave 28), dispatched via HomeSurface.
HUB_ACTIONS = ("devices", "rooms", "scenes", "routines", "presence",
               "energy", "safety", "away", "control", "sun", "hub",
               "tick", "bridges", "security", "homes")


class _NoCredentials:
    """Credential manager with nothing stored — env-only config
    (NM_WEMO_HOSTS / NM_WEMO_ENABLED) still works without a vault."""

    def get_credential(self, *args: Any, **kwargs: Any) -> Any:
        raise KeyError("no credential")


class _NoSessions:
    """Session manager stand-in; the home integration never uses it."""


def init_smarthome(integration: Any | None,
                   hub: Any | None = None) -> None:
    """Inject the integration (tests, or a pre-built one), and
    optionally a pre-built HomeHub.  Clearing the integration clears
    the hub too, so test teardown never leaks a stale home."""
    global _integration, _hub
    _integration = integration
    _hub = hub
    _log.info("smarthome tool initialized")


def init_home_hub(hub: Any | None) -> None:
    """Inject a HomeHub directly (tests with fake backends)."""
    global _hub
    _hub = hub


def _sync_hub_known(hub: Any, integration: Any) -> None:
    """Ingest backends' already-known devices into the hub registry
    without a rescan — legacy discover/list keep the hub current."""
    for backend in getattr(integration, "_native_backends",
                           lambda: [])():
        known = backend.known_devices()
        if known:
            hub.registry.ingest(known)


def _get_hub() -> Any:
    """The composed HomeHub over the integration's native backends,
    sharing the owner's control gate.  Built once, lazily; sun feed
    comes from NM_HOME_LATITUDE/LONGITUDE when the owner set them."""
    global _hub
    if _hub is not None:
        return _hub
    integration = _get_integration()
    hub = getattr(integration, "home_hub", None)
    if hub is None:
        from ..integrations.home.hub import HomeHub
        backends = {}
        for backend in getattr(integration, "_native_backends",
                               lambda: [])():
            backends[backend.name] = backend
        gate = None
        gate_fn = getattr(integration, "_gate", None)
        if gate_fn is not None:
            gate = gate_fn()
        hub = HomeHub(backends, gate=gate)
        _sync_hub_known(hub, integration)
    _hub = hub
    return hub


def _build_integration() -> Any:
    """Build the integration from the registry context, the deals-tool
    way: a vault-backed AccountManager when the vault opens, else
    no-credential managers so env-configured backends still work."""
    from ..accounts.manager import AccountManager
    from ..accounts.sessions import SessionManager
    from ..accounts.vault import open_vault
    from ..integrations.smarthome_integration import SmartHomeIntegration
    from ..storage.db import Database

    db = getattr(_lazy_context, "db", None) if _lazy_context else None
    if db is None:
        import os
        # Slice 196: was ``os.path.expanduser("~/.nomorals")`` (frozen)
        # — the smart-home DB ignored NM_HOME, the deals/price-history
        # shape. It now resolves through the home seam.
        home = str(nm_home())
        os.makedirs(home, exist_ok=True)
        db = Database(os.path.join(home, "smarthome.db"))
    try:
        vault = open_vault(db, context=_lazy_context, actor="smarthome")
        managers: Any = (AccountManager(vault), SessionManager(vault))
    except Exception as exc:  # noqa: BLE001 — no vault = env-only config
        _log.debug("smarthome: vault unavailable (%s); env-only", exc)
        managers = (_NoCredentials(), _NoSessions())
    return SmartHomeIntegration(*managers)


def _get_integration() -> Any:
    global _integration
    if _integration is None:
        _integration = _build_integration()
    return _integration


def _device_id(kwargs: dict[str, Any]) -> str:
    device_id = str(kwargs.get("device_id") or kwargs.get("device") or "")
    if not device_id.strip():
        raise ValueError("smarthome needs device_id (id or name)")
    return device_id.strip()


def _gate_enabled(integration: Any, device_id: str) -> bool:
    """Per-device control-enable state, from the public home_status."""
    status = integration.home_status()
    for record in status.get("control_gate", []):
        if record.get("device_id") == device_id:
            return bool(record.get("enabled"))
    return False


async def _status_payload(integration: Any,
                          device_id: str) -> dict[str, Any]:
    """One device's status, with the RAW backend state at the top
    (binary_state/state/on/...) — the DeviceState wrapper's
    ``attributes`` nesting is an integration detail, not the tool's
    shape."""
    state = await integration.get_device_status(device_id)
    device = await integration.get_device(device_id)
    return {
        "device_id": state.device_id,
        "device": device.to_dict() if device is not None else None,
        "is_on": state.is_on,
        "brightness": state.brightness,
        "state": dict(state.attributes),
        "control_enabled": _gate_enabled(integration, state.device_id),
    }


async def smarthome(action: str, **kwargs: Any) -> dict[str, Any]:
    """Smarthome tool — discover, read, control (gated) and subscribe.

    Args:
        action: discover, list, status, on, off, toggle, brightness,
            enable, disable, gate, subscribe, unsubscribe,
            subscriptions, events, health, plus hub actions devices,
            rooms, scenes, routines, presence, energy, safety, away,
            control, sun, hub, tick (see integrations.home.surface;
            ``op`` selects the sub-verb, ``role``/``principal_name``
            the principal — owner by default and never confirm-gated,
            ``confirm_token`` completes a member's risky control)
        device_id: device id or friendly name (status/on/off/toggle/
            brightness/enable/disable/subscribe)
        value: brightness percent 0-100 (brightness)
        sid: subscription id (unsubscribe/events)
        timeout_s: subscription TTL seconds (subscribe)
    """
    try:
        if action in HUB_ACTIONS:
            from ..integrations.home.surface import HomeSurface
            hub = _get_hub()
            surface_action = ("status" if action == "hub"
                              else "routines" if action == "tick"
                              else action)
            if action == "tick":
                kwargs.setdefault("op", "tick")
            return await asyncio.to_thread(
                HomeSurface(hub).handle, surface_action, **kwargs)

        integration = _get_integration()

        if action == "discover":
            devices = await integration.list_devices()
            hub_info: dict[str, Any] = {}
            try:
                hub = _get_hub()
                _sync_hub_known(hub, integration)
                hub_info = {"hub_devices": len(hub.registry.all()),
                            "rooms": hub.registry.rooms()}
            except Exception as exc:  # noqa: BLE001 — named, not fatal
                hub_info = {"hub_sync_error": str(exc)}
            return {"ok": True,
                    "devices": [d.to_dict() for d in devices],
                    **hub_info}

        if action == "list":
            status = await asyncio.to_thread(integration.home_status)
            devices: list[dict[str, Any]] = []
            for backend in status.get("backends", []):
                for device in backend.get("devices", []):
                    devices.append(device)
            return {"ok": True, "devices": devices}

        if action == "health":
            status = await asyncio.to_thread(integration.home_status)
            return {"ok": True, **status}

        if action == "gate":
            status = await asyncio.to_thread(integration.home_status)
            return {"ok": True, "gate": status.get("control_gate", [])}

        if action == "status":
            device_id = _device_id(kwargs)
            payload = await _status_payload(integration, device_id)
            return {"ok": True, **payload}

        if action in ("on", "off", "toggle"):
            device_id = _device_id(kwargs)
            if action == "on":
                done = await integration.turn_on(device_id)
            elif action == "off":
                done = await integration.turn_off(device_id)
            else:
                done = await integration.toggle(device_id)
            payload = await _status_payload(integration, device_id)
            return {"ok": bool(done), **payload}

        if action == "brightness":
            device_id = _device_id(kwargs)
            try:
                value = int(kwargs.get("value", 0))
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"brightness needs an integer value, got "
                    f"{kwargs.get('value')!r}") from exc
            # Percent 0-100 — the integration converts to the
            # device's 0-255 for WeMo dimmers.
            value = max(0, min(100, value))
            done = await integration.set_light(
                device_id, brightness=value)
            payload = await _status_payload(integration, device_id)
            return {"ok": bool(done), **payload}

        if action in ("enable", "disable"):
            device_id = _device_id(kwargs)
            backend = str(kwargs.get("backend") or "wemo")
            fn = (integration.enable_device_control
                  if action == "enable"
                  else integration.disable_device_control)
            record = await asyncio.to_thread(
                fn, backend, device_id)
            return {"ok": True, "device_id": device_id,
                    "backend": backend, "record": record}

        if action == "subscribe":
            device_id = _device_id(kwargs)
            timeout_s = int(kwargs.get("timeout_s", 300))
            sub = await asyncio.to_thread(
                integration.subscribe_wemo, device_id,
                timeout_s=timeout_s)
            return {"ok": True, **sub}

        if action == "unsubscribe":
            sid = str(kwargs.get("sid") or "").strip()
            if not sid:
                raise ValueError("unsubscribe needs sid")
            removed = await asyncio.to_thread(
                integration.unsubscribe_wemo, sid)
            return {"ok": True, "sid": sid, "removed": bool(removed)}

        if action == "subscriptions":
            subs = await asyncio.to_thread(
                integration.wemo_subscriptions)
            return {"ok": True, "subscriptions": subs}

        if action == "events":
            sid = str(kwargs.get("sid") or "").strip() or None
            events = await asyncio.to_thread(
                integration.wemo_subscription_events, sid)
            return {"ok": True, "events": events}

        return {"ok": False,
                "error": f"unknown action {action!r} (discover, list, "
                         f"status, on, off, toggle, brightness, enable, "
                         f"disable, gate, subscribe, unsubscribe, "
                         f"subscriptions, events, health, "
                         f"{', '.join(HUB_ACTIONS)})"}
    except NoMoralsError as exc:
        return {"ok": False, "error": str(exc),
                "code": getattr(exc, "code", "")}
    except (ValueError, KeyError) as exc:
        return {"ok": False, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 — the tool never raises out
        _log.warning("smarthome action %r failed: %s", action, exc)
        return {"ok": False, "error": str(exc)}


def smarthome_sync(action: str, **kwargs: Any) -> dict[str, Any]:
    """Sync entry — the registry and the chat handler dispatch
    synchronously; the async tool runs in its own loop."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop is not None:
        import concurrent.futures
        with ThreadPoolExecutor(max_workers=1, work_kind="io") as pool:  # device/network calls
            return pool.submit(
                asyncio.run, smarthome(action, **kwargs)).result()
    return asyncio.run(smarthome(action, **kwargs))


def register(registry: Any) -> None:
    """Register the smarthome tool with the tool registry."""
    global _lazy_context
    _lazy_context = getattr(registry, "context", None)

    registry.register(
        name="smarthome",
        fn=smarthome_sync,
        description=(
            "Smart home — WeMo/Z-Wave backends plus the composed "
            "HomeHub: discover, devices/rooms registry, scenes, "
            "routines (time/sun/presence), presence, energy ledger + "
            "polling, safety interlocks, away queue, sun times. "
            "Reads open; control gated per device by the owner; "
            "owner never confirm-gated, members confirm risky "
            "actions with a single-use token."),
        capability=Capability.NET_OUT,
        parameters={
            "action": {
                "type": "string",
                "enum": ["discover", "list", "status", "on", "off",
                         "toggle", "brightness", "enable", "disable",
                         "gate", "subscribe", "unsubscribe",
                         "subscriptions", "events", "health",
                         *HUB_ACTIONS],
                "description": "Action to perform",
            },
            "op": {
                "type": "string",
                "description": "Hub sub-verb (devices discover, "
                               "scenes run/capture, energy poll, "
                               "away offline, control unlock, ...)",
            },
            "name": {"type": "string",
                     "description": "Scene/routine/person name"},
            "room": {"type": "string", "description": "Room name"},
            "role": {
                "type": "string",
                "enum": ["owner", "member", "guest", "tenant",
                         "automation"],
                "description": "Principal role (default owner; "
                               "owner is never confirm-gated)",
            },
            "principal_name": {"type": "string"},
            "confirm_token": {
                "type": "string",
                "description": "Single-use token from a "
                               "needs_confirmation control result",
            },
            "dry_run": {"type": "boolean"},
            "device_id": {
                "type": "string",
                "description": "Device id or friendly name (status/on/"
                               "off/toggle/brightness/enable/disable/"
                               "subscribe)",
            },
            "value": {
                "type": "integer",
                "description": "Brightness percent 0-100 (brightness)",
            },
            "sid": {
                "type": "string",
                "description": "Subscription id (unsubscribe/events)",
            },
            "timeout_s": {
                "type": "integer",
                "description": "Subscription TTL seconds (subscribe)",
            },
            "backend": {
                "type": "string",
                "description": "Backend for enable/disable "
                               "(default 'wemo')",
            },
        },
    )
