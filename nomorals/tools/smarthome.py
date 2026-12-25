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
  ``git history``).

Wave 134: ``smarthome_query`` composes the same organ into a
paged, validated query + ``GET/POST /v1/devon/smarthome``.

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
           "smarthome_sync", "smarthome_query",
           "format_smarthome_query"]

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


# ── Wave 134: composed query surface ────────────────────────────────
# One query over the same organ path (smarthome_sync → integration /
# HomeHub surface): paged catalogue + device/gate/subscription lists,
# validation before any backend touch, honest error kinds, provenance
# named.  Reads open; control stays behind the owner's per-device
# enable gate and member confirm tokens — owner sovereignty, kept
# exactly as the organ has it, no cap or limit added here.

_QUERY_SOURCE = "smarthome organ (WeMo/Z-Wave backends + HomeHub)"
_QUERY_READS = ("status", "home", "actions", "backends", "list",
                "gate", "health", "subscriptions", "events",
                "device")
_QUERY_ACTIONS = _QUERY_READS + (
    "discover", "on", "off", "toggle", "brightness", "enable",
    "disable", "subscribe", "unsubscribe", *HUB_ACTIONS)
_BACKEND_NOTES = {
    "wemo": "WeMo over UPnP/SOAP + SSDP discovery, GENA events",
    "zwave": "Z-Wave over RaZberry/Z-Way",
    "homeassistant": "Home Assistant bridge when configured",
    "hub": "composed HomeHub: rooms/scenes/routines/presence/"
           "energy/safety/away over the same backends",
}
_ROLES = ("owner", "member", "guest", "tenant", "automation")
_DEVICE_ACTIONS = ("device", "on", "off", "toggle", "brightness",
                   "enable", "disable", "subscribe")
_LIST_KEYS = {"list": "devices", "discover": "devices",
              "gate": "gate", "subscriptions": "subscriptions",
              "events": "events"}


def _qbad(msg: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": "bad_input", "error": msg,
            "source": _QUERY_SOURCE}


def _qerr(kind: str, msg: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": msg[:400],
            "source": _QUERY_SOURCE}


def _qpage(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _classify(result: dict[str, Any]) -> str | None:
    """Honest error kind for an organ result, None on success.
    A member's risky control awaiting its confirm token is a named
    refusal, never dressed as done."""
    if result.get("status") == "needs_confirmation":
        return "refused"
    if result.get("ok"):
        return None
    code = str(result.get("code") or "")
    error = str(result.get("error") or "").lower()
    if code == "home.control_not_enabled" or \
            "control is not enabled" in error or \
            "not enabled for" in error:
        return "refused"
    if code == "dependency.failed" or "no_backend" in error or \
            "not configured" in error:
        return "unavailable"
    if "unknown action" in error or "needs" in error:
        return "bad_input"
    if "not found" in error or "unknown device" in error or \
            "no such" in error:
        return "not_found"
    return "upstream"


def smarthome_query(action="status", *, params=None, op="",
                    device_id="", name="", room="", role="owner",
                    principal_name="", confirm_token="",
                    dry_run=None, value=None, sid="",
                    timeout_s=None, backend="",
                    limit=20, offset=0):
    """Composed smarthome surface: paged actions/backends catalogue,
    device/gate/subscription/event lists, device reads, gated
    control, and hub groups (devices/rooms/scenes/routines/
    presence/energy/safety/away/control/sun/hub/tick/bridges/
    security/homes) delegating to the organ exactly — no second
    registry, gate, or store.  Validation before any backend
    touch; provenance named; lists paged with known total."""
    action = str(action or "status").strip().lower()
    if params is not None and not isinstance(params, dict):
        return _qbad("params must be an object")
    args = dict(params or {})

    def pick(key: str, explicit: Any, default: Any = "") -> Any:
        if explicit not in (None, ""):
            return explicit
        return args.get(key, default)

    if action not in _QUERY_ACTIONS:
        return _qbad(f"unknown smarthome action {action!r}")
    for key, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _qbad(f"{key} must be an integer")
    if limit < 1 or offset < 0:
        return _qbad("limit >= 1, offset >= 0")
    role = str(pick("role", role) or "owner").strip().lower()
    if role not in _ROLES:
        return _qbad(f"unknown role {role!r}")
    dry = pick("dry_run", dry_run, None)
    if dry is not None and not isinstance(dry, bool):
        return _qbad("dry_run must be a boolean")
    device_id = str(pick("device_id", device_id)
                    or args.get("device") or "").strip()
    if action in _DEVICE_ACTIONS and not device_id:
        return _qbad(f"smarthome {action} needs device_id")
    brightness = pick("value", value, None)
    if action == "brightness":
        if isinstance(brightness, bool) or \
                not isinstance(brightness, int):
            return _qbad("brightness needs an integer value")
        if not 0 <= brightness <= 100:
            return _qbad("brightness value must be 0-100")
    timeout = pick("timeout_s", timeout_s, None)
    if timeout is not None and (isinstance(timeout, bool)
                                or not isinstance(timeout, int)
                                or timeout < 1):
        return _qbad("timeout_s must be a positive integer")
    sid = str(pick("sid", sid) or "").strip()
    if action == "unsubscribe" and not sid:
        return _qbad("smarthome unsubscribe needs sid")
    try:
        if action == "home":
            return {"ok": True, "action": action,
                    "actions": list(_QUERY_ACTIONS),
                    "reads": list(_QUERY_READS),
                    "hub_actions": list(HUB_ACTIONS),
                    "backends": list(_BACKEND_NOTES),
                    "roles": list(_ROLES),
                    "source": _QUERY_SOURCE,
                    "note": "reads open; control off per device "
                            "until the owner enables it; owner "
                            "never confirm-gated"}
        if action in ("actions", "backends"):
            notes = ({a: "hub group" if a in HUB_ACTIONS else
                      "read" if a in _QUERY_READS else "control"
                      for a in _QUERY_ACTIONS}
                     if action == "actions" else _BACKEND_NOTES)
            rows = [{"name": n, "note": notes[n]} for n in notes]
            page, meta = _qpage(rows, limit, offset)
            return {"ok": True, "action": action, action: page,
                    **meta, "source": _QUERY_SOURCE}
        if action == "status":
            result = smarthome_sync("health")
        elif action == "device":
            result = smarthome_sync("status", device_id=device_id)
        elif action in HUB_ACTIONS:
            kw: dict[str, Any] = {}
            for key, val in (("op", pick("op", op)),
                             ("name", pick("name", name)),
                             ("room", pick("room", room)),
                             ("device", device_id),
                             ("principal_name",
                              pick("principal_name",
                                   principal_name)),
                             ("confirm_token",
                              pick("confirm_token",
                                   confirm_token))):
                if val not in (None, ""):
                    kw[key] = str(val)
            kw["role"] = role
            if dry is not None:
                kw["dry_run"] = dry
            result = smarthome_sync(action, **kw)
        elif action in ("on", "off", "toggle"):
            result = smarthome_sync(action, device_id=device_id)
        elif action == "brightness":
            result = smarthome_sync(action, device_id=device_id,
                                    value=brightness)
        elif action in ("enable", "disable"):
            result = smarthome_sync(
                action, device_id=device_id,
                backend=str(pick("backend", backend)
                            or "wemo"))
        elif action == "subscribe":
            result = smarthome_sync(
                action, device_id=device_id,
                timeout_s=timeout if timeout is not None else 300)
        elif action == "unsubscribe":
            result = smarthome_sync(action, sid=sid)
        elif action == "events":
            result = smarthome_sync(
                action, **({"sid": sid} if sid else {}))
        else:  # discover / list / gate / health / subscriptions
            result = smarthome_sync(action)
        if not isinstance(result, dict) or not result:
            return _qerr("upstream",
                         f"smarthome {action} returned no result")
        kind = _classify(result)
        if kind:
            detail = str(result.get("error")
                         or result.get("status") or kind)
            if kind == "refused" and \
                    result.get("status") == "needs_confirmation":
                detail = ("needs_confirmation: risky control by "
                          f"{role} awaits its confirm token")
            out = _qerr(kind, detail)
            out["action"] = action
            if result.get("confirm_token"):
                out["confirm_token"] = result["confirm_token"]
            return out
        out = {"ok": True, "action": action, **result,
               "source": _QUERY_SOURCE}
        key = _LIST_KEYS.get(action)
        rows = result.get(key) if key else None
        if isinstance(rows, list):
            page, meta = _qpage(rows, limit, offset)
            out[key] = page
            out.update(meta)
        return out
    except Exception as exc:  # noqa: BLE001 — named, never faked
        return _qerr("upstream", f"smarthome {action} failed: {exc}")


def format_smarthome_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not out.get("ok"):
        return f"smarthome: {out.get('error') or 'failed'}"
    action = out.get("action")
    if action == "home":
        return ("Home ready — devices, rooms, scenes, routines, "
                "presence, energy, safety and away. Say 'list my "
                "devices' or 'turn on the kitchen plug'")
    if action in ("actions", "backends"):
        lines = [f"smarthome {action} ({out.get('total', 0)})"]
        lines += [f"- {r['name']}: {r['note']}"
                  for r in out.get(action) or []]
        return "\n".join(lines)
    key = _LIST_KEYS.get(str(action))
    if key and isinstance(out.get(key), list):
        rows = out[key]
        if not rows and out.get("total", 0) == 0:
            return f"no {key} yet — say 'discover devices'"
        lines = [f"smarthome {action} ({out.get('total', 0)})"]
        for row in rows:
            if isinstance(row, dict):
                label = (row.get("name") or row.get("device_id")
                         or row.get("sid") or row)
                extra = ""
                if "enabled" in row:
                    extra = (" control on" if row["enabled"]
                             else " control off")
                lines.append(f"- {label}{extra}")
            else:
                lines.append(f"- {row}")
        return "\n".join(lines)
    if action == "device":
        state = "on" if out.get("is_on") else "off"
        gate = ("control on" if out.get("control_enabled")
                else "control off (owner enables it)")
        return f"{out.get('device_id')}: {state}, {gate}"
    if action in ("on", "off", "toggle", "brightness"):
        state = "on" if out.get("is_on") else "off"
        return f"{out.get('device_id')} is now {state}"
    return str(out.get("text") or out.get("status")
               or f"smarthome {action} done")
