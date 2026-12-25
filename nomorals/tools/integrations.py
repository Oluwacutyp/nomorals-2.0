"""Integrations brain tools: Devon's own handle on the integrations package.

The integrations in ``nomorals/integrations/`` (email, calendar, smart
home, digital twin, shopping, routines, voice, market data, payments)
had no direct brain-tool surface — Devon could only reach them through
other organs. These two tools give her the index and the honest backend
state, delegating to :mod:`nomorals.integrations.expose` (the one
canonical descriptor layer). Read-only: acting lives on the real
surfaces (``smarthome``, ``deals``, ``finance``, ``trading`` tools,
``/smarthome``, ``/markets``). A backend with no code path is reported
unavailable, never advertised as working.
"""

from __future__ import annotations

from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = ["register"]


def _sections() -> list[dict[str, Any]]:
    """The integrations index, with honest backend availability."""
    from ..integrations import expose as _expose

    email = _expose.describe_email_backends()
    calendar = _expose.describe_calendar_backends()
    home = _expose.describe_smart_home_backends()
    return [
        {
            "id": "email",
            "name": "Email",
            "backends": email,
            "live_surface": "gmail connector (/connectors status gmail)",
            "note": "gmail_api + imap are real; the browser backend has "
                    "no code path and is not advertised.",
        },
        {
            "id": "calendar",
            "name": "Calendar",
            "backends": calendar,
            "live_surface": "gcalendar connector + /gcal",
            "note": "google_api is real; CalDAV and the browser fallback "
                    "have no code path and are not advertised.",
        },
        {
            "id": "smarthome",
            "name": "Smart home",
            "backends": home,
            "live_surface": "smarthome tool + /smarthome",
            "note": "Home Assistant + native WeMo / Z-Wave. With no "
                    "backend at all, list_devices raises a named error — "
                    "never a silent empty list.",
        },
        {
            "id": "twin",
            "name": "Digital twin",
            "backends": [{
                "name": "home_twin",
                "transport": "persisted home model (HomeTwin)",
                "available": True,
                "note": "what_changed / diff_snapshots; needs Home "
                        "Assistant configured for live data.",
            }],
            "live_surface": "smarthome tool",
            "note": "The twin models the home; it does not poll devices.",
        },
        {
            "id": "shopping",
            "name": "Shopping",
            "backends": [{
                "name": "naija_shopping",
                "transport": "Jumia/Konga/Jiji scans + steal scores",
                "available": True,
                "note": "Steal score = savings vs 30-day median (50%) + "
                        "vs cross-site best (30%) + trust (20%).",
            }],
            "live_surface": "deals tool",
            "note": "Deal hunting + price alerts over the same engine.",
        },
        {
            "id": "routines",
            "name": "Routines",
            "backends": [{
                "name": "routines",
                "transport": "build → validate → confirm → HA automation",
                "available": True,
                "note": "activate only runs through an explicit call "
                        "with a confirmed routine.",
            }],
            "live_surface": "smarthome tool + /smarthome",
            "note": "Natural language → validated HA automations.",
        },
        {
            "id": "voice",
            "name": "Voice (STT)",
            "backends": [
                {"name": "faster-whisper", "transport": "local",
                 "available": True,
                 "note": "First choice (99 languages)."},
                {"name": "whisper", "transport": "local openai-whisper",
                 "available": True, "note": ""},
                {"name": "whisper-api", "transport": "OpenAI cloud",
                 "available": True,
                 "note": "Needs OPENAI_API_KEY."},
                {"name": "assemblyai", "transport": "cloud",
                 "available": True,
                 "note": "Needs ASSEMBLYAI_API_KEY."},
                {"name": "google-speech", "transport": "free cloud",
                 "available": True, "note": "Free fallback."},
            ],
            "live_surface": "voice.stt (UniversalSTT)",
            "note": "integrations.stt.SpeechToText is the compat façade "
                    "over the canonical voice.stt engine.",
        },
        {
            "id": "market",
            "name": "Market data",
            "backends": [{
                "name": "market_data",
                "transport": "keyless-first OHLCV/quotes (ccxt upgrades)",
                "available": True,
                "note": "Sentinel trading bridge alongside.",
            }],
            "live_surface": "finance tool + /markets",
            "note": "Quotes, charts, and the trading desk.",
        },
        {
            "id": "payments",
            "name": "Payments",
            "backends": [
                {"name": "virtual_cards",
                 "transport": "Flutterwave virtual cards (vault-stored)",
                 "available": True, "note": "create/list/deactivate."},
                {"name": "crypto",
                 "transport": "wallet reads; on-chain sends",
                 "available": False,
                 "note": "On-chain BTC/ETH sends are refused without "
                         "wallet keys — never faked, never a zero."},
            ],
            "live_surface": "finance / commerce tools",
            "note": "Reads are real where the provider exposes them.",
        },
    ]


def register(registry: Any) -> None:
    @registry.register(
        "integration_list",
        description=(
            "List every integration (email, calendar, smart home, digital "
            "twin, shopping, routines, voice, market data, payments) with "
            "its backends and honest availability. Use this to discover "
            "what an integration can do before asking for it."
        ),
        capability="net.out",
        parameters={},
    )
    # ``context`` defaults: the registry strips reserved kwargs
    # (context/actor/...) before invoking a tool fn, so a required
    # positional here made every registry call fail.  Direct callers
    # may still pass it; the index itself needs no context.
    def integration_list(context: Any = None) -> dict[str, Any]:
        try:
            sections = _sections()
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "integrations": sections,
                "count": len(sections)}

    @registry.register(
        "integration_status",
        description=(
            "Backend detail for one integration (or all): which backends "
            "are really available and which are advertised-but-absent. "
            "Args: integration (optional — omit for all). A backend with "
            "no code path is reported available=false, never as working."
        ),
        capability="net.out",
        parameters={
            "integration": "str — optional integration id, e.g. 'email'",
        },
    )
    def integration_status(context: Any = None,
                           integration: str = "") -> dict[str, Any]:
        try:
            sections = _sections()
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        if not integration:
            return {"ok": True, "integrations": sections}
        for section in sections:
            if section["id"] == integration:
                return {"ok": True, "integration": section}
        known = ", ".join(s["id"] for s in sections)
        return {"ok": False,
                "error": f"unknown integration {integration!r}; "
                         f"known: {known}"}
