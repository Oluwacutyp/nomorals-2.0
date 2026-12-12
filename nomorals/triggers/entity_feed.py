"""Entity-state feeders: HA WebSocket + MQTT → TriggerEngine.

``entity_state`` triggers only fire when something feeds
``engine.on_entity_state``.  The bridges exist
(``integrations.smarthome_integration.HAWebSocket``,
``integrations.mqtt_client.MQTTBridge``, both with
``attach_trigger_engine``) but nothing ever instantiated them with the
engine.  :func:`attach_entity_feeders` is the boot call: it constructs
each bridge ONLY when configured (env / context extras / settings),
starts it, and honestly reports a no-op with the reason otherwise.
Never raises — automation feeders must not break boot.
"""

from __future__ import annotations

import asyncio
import os
import threading
from typing import Any

from ..core.logging_setup import get_logger
from .failures import record_failure

_log = get_logger(__name__)

__all__ = ["attach_entity_feeders", "stop_entity_feeders"]


def _cfg_value(context: Any, extras_key: str, *env_names: str) -> str:
    extras = getattr(context, "extras", None)
    if isinstance(extras, dict) and extras.get(extras_key):
        return str(extras[extras_key])
    for name in env_names:
        value = os.environ.get(name)
        if value:
            return value
    settings = getattr(context, "settings", None)
    for section in ("homeassistant", "smarthome", "mqtt", "integrations"):
        obj = getattr(settings, section, None)
        if obj is not None:
            for attr in (extras_key, extras_key.removeprefix("ha_"),
                         extras_key.removeprefix("mqtt_")):
                value = getattr(obj, attr, None)
                if value:
                    return str(value)
    return ""


def _ha_ws_url(base: str) -> str:
    base = base.rstrip("/")
    if base.startswith(("ws://", "wss://")):
        return base if base.endswith("/api/websocket") \
            else base + "/api/websocket"
    return (base.replace("https://", "wss://")
            .replace("http://", "ws://") + "/api/websocket")


def attach_entity_feeders(engine: Any, context: Any = None) -> dict[str, Any]:
    """Construct + start HA/MQTT feeders for ``engine`` when configured.

    Configuration (first hit wins): ``context.extras`` keys
    (``ha_url``/``ha_token``, ``mqtt_host``/``mqtt_port``/
    ``mqtt_username``/``mqtt_password``/``mqtt_prefix``), env
    (``NM_HOME_ASSISTANT_URL``/``NM_HOME_ASSISTANT_TOKEN`` or
    ``NM_HA_URL``/``NM_HA_TOKEN``; ``NM_MQTT_HOST`` etc., or
    ``NM_MQTT_ENABLED=1`` for localhost defaults), settings sections.

    Returns ``{"ha": {...}, "mqtt": {...}, "handles": {...}}`` where
    each feeder reports ``started`` or the honest ``skipped`` reason.
    Handles are published on ``context.extras["entity_feeders"]``.
    """
    status: dict[str, Any] = {"ha": {"started": False},
                              "mqtt": {"started": False},
                              "handles": {}}
    if engine is None:
        status["ha"]["skipped"] = status["mqtt"]["skipped"] = \
            "no trigger engine"
        return status

    # ── Home Assistant ────────────────────────────────────────────────
    ha_url = _cfg_value(context, "ha_url",
                        "NM_HOME_ASSISTANT_URL", "NM_HA_URL")
    ha_token = _cfg_value(context, "ha_token",
                          "NM_HOME_ASSISTANT_TOKEN", "NM_HA_TOKEN")
    if ha_url and ha_token:
        try:
            from ..integrations.smarthome_integration import HAWebSocket

            stream = HAWebSocket(_ha_ws_url(ha_url), ha_token,
                                 trigger_engine=engine)
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = None
            if loop is not None:
                loop.create_task(stream.start())
            else:
                def _serve() -> None:
                    async def _run() -> None:
                        await stream.start()
                        await asyncio.Event().wait()

                    asyncio.run(_run())

                thread = threading.Thread(
                    target=_serve, daemon=True, name="ha-entity-feed")
                thread.start()
                status["handles"]["ha_thread"] = thread
            status["handles"]["ha"] = stream
            status["ha"] = {"started": True, "url": _ha_ws_url(ha_url)}
            _log.info("HA entity feeder started (%s)", _ha_ws_url(ha_url))
        except Exception as exc:  # noqa: BLE001
            record_failure("triggers.entity_feed.ha", exc)
            status["ha"] = {"started": False,
                            "skipped": f"{type(exc).__name__}: {exc}"}
    else:
        status["ha"]["skipped"] = (
            "Home Assistant not configured (set NM_HOME_ASSISTANT_URL + "
            "NM_HOME_ASSISTANT_TOKEN)")

    # ── MQTT / Zigbee2MQTT ────────────────────────────────────────────
    mqtt_host = _cfg_value(context, "mqtt_host", "NM_MQTT_HOST")
    if not mqtt_host and os.environ.get("NM_MQTT_ENABLED"):
        mqtt_host = "localhost"
    if mqtt_host:
        try:
            from ..integrations.mqtt_client import MQTTBridge

            bridge = MQTTBridge(
                mqtt_host,
                int(_cfg_value(context, "mqtt_port", "NM_MQTT_PORT")
                    or 1883),
                username=_cfg_value(context, "mqtt_username",
                                    "NM_MQTT_USERNAME") or None,
                password=_cfg_value(context, "mqtt_password",
                                    "NM_MQTT_PASSWORD") or None,
                prefix=_cfg_value(context, "mqtt_prefix",
                                  "NM_MQTT_PREFIX") or "zigbee2mqtt",
                trigger_engine=engine)
            bridge.start()
            status["handles"]["mqtt"] = bridge
            status["mqtt"] = {"started": True, "host": mqtt_host}
            _log.info("MQTT entity feeder started (%s)", mqtt_host)
        except Exception as exc:  # noqa: BLE001
            record_failure("triggers.entity_feed.mqtt", exc)
            status["mqtt"] = {"started": False,
                              "skipped": f"{type(exc).__name__}: {exc}"}
    else:
        status["mqtt"]["skipped"] = (
            "MQTT not configured (set NM_MQTT_HOST or NM_MQTT_ENABLED=1)")

    extras = getattr(context, "extras", None)
    if isinstance(extras, dict):
        extras["entity_feeders"] = status
    return status


def stop_entity_feeders(status: dict[str, Any] | None) -> None:
    """Best-effort stop of handles from attach_entity_feeders."""
    handles = (status or {}).get("handles") or {}
    bridge = handles.get("mqtt")
    if bridge is not None:
        try:
            bridge.stop()
        except Exception:  # noqa: BLE001
            pass
    stream = handles.get("ha")
    if stream is not None:
        try:
            asyncio.run(stream.stop())
        except Exception:  # noqa: BLE001 - loop may already be gone
            pass
