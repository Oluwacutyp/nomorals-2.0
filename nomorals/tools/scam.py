"""Brain tool ``scam_assess`` — general scam assessment.

Thin surface over :mod:`nomorals.scam.signals` (the one scoring
core). Composition lives here because tools is L4: listing checks
delegate to ``property.scam.check_listing`` and, when link mode is
``feeds``, link evidence delegates to the group scam-link feed
ladder (``social.chat.group_scamlink.check_link``) — the same
feeds group defence uses, merged into the same report. Default
link mode is offline heuristic; no network unless asked/configured.
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability

__all__ = ["composed_assess", "register"]


def _check_listing_fn():
    from ..property.scam import check_listing

    return check_listing


def _link_checker():
    from ..social.chat.group_scamlink import check_link

    return check_link


def composed_assess(action: str, text: str = "", *,
                    kind: str = "message",
                    evidence: list[str] | None = None,
                    threshold_mode: str = "",
                    link_mode: str = "",
                    check_listing_fn: Any = None,
                    link_checker: Any = None) -> dict[str, Any]:
    """One composed assessment for brain/chat/CLI parity.

    ``action``: assess | listing | status | caps.
    """
    from ..scam.signals import (
        assess,
        assess_listing,
        caps,
        extract_urls,
        merge_link_verdict,
        status,
    )

    action = (action or "assess").strip().lower()
    if action == "status":
        return status()
    if action == "caps":
        return {"ok": True, "action": "caps", **caps()}
    if action not in ("assess", "listing"):
        raise ValueError(
            "scam_assess action must be assess|listing|status|caps")
    if not (text or "").strip():
        raise ValueError(f"scam_assess {action} needs text")
    options: dict[str, Any] = {}
    if threshold_mode:
        options["threshold_mode"] = threshold_mode
    if link_mode:
        options["link_mode"] = link_mode
    if action == "listing":
        result = assess_listing(
            text,
            check_listing_fn=check_listing_fn or _check_listing_fn(),
            assess_kwargs=options)
    else:
        result = assess(text, kind=kind or "message",
                        evidence=evidence, **options)
    effective_link_mode = options.get("link_mode") or caps()["link_mode"]
    if effective_link_mode == "feeds":
        checker = link_checker or _link_checker()
        for url in extract_urls(text):
            try:
                verdict = checker(url)
            except Exception as exc:  # noqa: BLE001 — honest unknown
                verdict = {"url": url, "verdict": "unknown",
                           "detail": f"feed check failed: {exc}",
                           "sources": []}
            result = merge_link_verdict(result, verdict)
    result["ok"] = True
    result["action"] = action
    return result


def register(registry: Any) -> None:
    """Attach the ``scam_assess`` tool."""

    @registry.register(
        "scam_assess",
        description=(
            "Assess any message, text, URL or listing for scam "
            "signals: descriptor scoring (urgency, advance-fee, "
            "impersonation, credential/OTP requests, too-good "
            "pricing, off-platform pressure…) plus offline "
            "structural URL checks (lookalike brands, IP hosts, "
            "shorteners). action=assess scores text; action=listing "
            "also runs the property rental checks (delegated); "
            "link_mode=feeds additionally runs the live threat-feed "
            "ladder (urlhaus/ThreatFox/urlscan/DNS/RDAP) on links "
            "in the text; action=status|caps reports sources, "
            "heuristic-vs-verified limits and configurable caps "
            "(NM_SCAM_*, unlimited by default). Heuristic verdicts "
            "are patterns, not proof. action=<assess|listing|"
            "status|caps>; text=<message/url/listing>; "
            "kind=<message|listing|payment|…>; "
            "threshold_mode=<corroboration|strict|lenient>; "
            "link_mode=<heuristic|feeds|off>; "
            "evidence=<descriptor ids already established>."
        ),
        capability=Capability.NET_OUT,
    )
    def scam_assess_tool(action: str = "assess", text: str = "",
                         kind: str = "message",
                         evidence: list[str] | None = None,
                         threshold_mode: str = "",
                         link_mode: str = "") -> dict[str, Any]:
        return composed_assess(
            action, text, kind=kind, evidence=evidence,
            threshold_mode=threshold_mode, link_mode=link_mode)
