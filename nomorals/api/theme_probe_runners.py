"""Deployment runner for the themes/design live probe (Wave 34).

Wave 33 owed live proof of the rotating Neon/Royal/Lagos Pop
themes: preview cards in a real group, a rotation changeover,
SVG/cards/buttons on Telegram + WhatsApp, Stephanie tapping.
``nomorals/designux/live_proof.py`` renders and checks every
theme x platform cell and proves the tap shape over a fake
transport; this module is the deployment half that can turn that
packet into real sends — and, just as importantly, refuses to
when it cannot:

* Destinations come from deployment env only
  (``NM_PROBE_THEMES_TENANT``,
  ``NM_PROBE_THEMES_WHATSAPP_CHAT``,
  ``NM_PROBE_THEMES_TELEGRAM_CHAT``, ``NM_PROBE_THEMES_MEMBER``).
  A request body can name themes/platforms/variant, never a chat,
  group, or member.
* No tenant/chat config -> no runner -> the endpoint answers an
  honest 503 ``runner_not_wired`` naming the missing env.
* Config present but the live sender seam
  (``themes_probe_sender``) or tap waiter
  (``themes_probe_tap_waiter``) not bound on the context/runtime
  at call time -> :class:`ThemeProbeUnconfigured` *before anything
  is sent*, which the endpoint also answers 503.  The fake
  transport is never substituted for a live send: the only fake
  runner here is :func:`make_fake_theme_runner`, explicitly named,
  and its ack carries ``fake=True, live=False`` so the endpoint
  and the campaign script both refuse to mint a live claim from it.
* A live run preflights every requested platform's destination +
  sender + tap waiter, then sends one themed card per
  theme x platform cell through the sender seam, reads the render
  verdict the seam reports (``native`` vs ``numbered``/``text``
  fallback vs ``unknown`` — a fallback working is not buttons
  working), and waits for Stephanie's tap on each cell's ``keep``
  button through the tap waiter.  Counts/flags/hashes only leave
  this module; no chat id, member id, or card body is returned.

Sender seam contract (bound by the integrator over the real
gateway/adapters; resolved per call so adapter pairing may attach
after the API starts)::

    sender(cell, destination=..., member=..., timeout_s=...)
        -> {"sent": bool, "render": "native|numbered|text|unknown",
            "route": "baileys|whatsmeow|cloud|telegram-bot|..."}
    tap_waiter(action, member=..., timeout_s=...)
        -> {"tap_received": bool, "dispatched_once": bool,
            "duplicate_dispatches": int}

``cell`` is the checked packet cell (message text/plain, button
payload, card/preview hashes + alt text, palette/fonts/audit).
Building a runner sends nothing and reads no credential.
Checklist: ``docs/WAVE34_THEMES_LIVE_PROOF.md``.
"""
from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from ..designux.identity import THEME_NAMES
from ..designux.live_proof import (
    THEME_PROBE_PLATFORMS,
    build_theme_probe_packet,
    run_fake_theme_probe,
)

__all__ = [
    "CONFIG_ENV", "ThemeProbeConfig", "ThemeProbeUnconfigured",
    "theme_probe_config", "build_theme_probe_runner",
    "make_fake_theme_runner",
]

CONFIG_ENV = {
    "tenant": "NM_PROBE_THEMES_TENANT",
    "whatsapp": "NM_PROBE_THEMES_WHATSAPP_CHAT",
    "telegram": "NM_PROBE_THEMES_TELEGRAM_CHAT",
    "member": "NM_PROBE_THEMES_MEMBER",
}

_SENDER_ATTRS = ("themes_probe_sender", "design_probe_sender",
                 "theme_probe_sender")
_WAITER_ATTRS = ("themes_probe_tap_waiter", "design_probe_tap_waiter",
                 "theme_probe_tap_waiter")


class ThemeProbeUnconfigured(Exception):
    """Live themes probe cannot run as configured; carries the
    missing env/seam *names* only.  Raised before any send; the
    endpoint answers 503 and mints nothing."""

    def __init__(self, missing: list[str]) -> None:
        super().__init__(", ".join(missing))
        self.missing = list(missing)


@dataclass(frozen=True)
class ThemeProbeConfig:
    """Probe destinations from env only (never request input)."""

    tenant: str = ""
    whatsapp_chat: str = ""
    telegram_chat: str = ""
    member: str = ""

    def destination(self, platform: str) -> str:
        return {"whatsapp": self.whatsapp_chat,
                "telegram": self.telegram_chat}.get(platform, "")

    def missing(self, platforms: tuple[str, ...] = THEME_PROBE_PLATFORMS,
                ) -> list[str]:
        out = []
        if not self.tenant:
            out.append(CONFIG_ENV["tenant"])
        for platform in platforms:
            if not self.destination(platform):
                out.append(CONFIG_ENV[platform])
        if not self.member:
            out.append(CONFIG_ENV["member"])
        return out

    @property
    def configured(self) -> bool:
        """Enough config to build a runner at all (tenant + member
        + at least one platform destination).  Per-request platform
        gaps still 503 at call time via :meth:`missing`."""
        return bool(self.tenant and self.member
                    and (self.whatsapp_chat or self.telegram_chat))


def theme_probe_config(env: Mapping[str, str] | None = None,
                       ) -> ThemeProbeConfig:
    environ = os.environ if env is None else env
    get = lambda name: str(environ.get(name, "") or "").strip()  # noqa: E731
    return ThemeProbeConfig(
        tenant=get(CONFIG_ENV["tenant"]),
        whatsapp_chat=get(CONFIG_ENV["whatsapp"]),
        telegram_chat=get(CONFIG_ENV["telegram"]),
        member=get(CONFIG_ENV["member"]))


def _seam(context: Any, attrs: tuple[str, ...]) -> Callable | None:
    for holder in (context, getattr(context, "partner_runtime", None),
                   getattr(context, "runtime", None)):
        if holder is None:
            continue
        for attr in attrs:
            seam = getattr(holder, attr, None)
            if callable(seam):
                return seam
    return None


def make_fake_theme_runner(tenant: str = "theme-probe",
                           day: date | None = None) -> Callable:
    """The explicitly-fake runner: full packet + fake transport +
    bound taps, ack ``fake=True, live=False``.  For tests and the
    script's ``--fake`` shape proof; wiring it into the deployment
    endpoint still cannot mint a live claim (the endpoint marks
    fake acks ``ok=false`` and the script refuses them under
    ``--live``)."""

    def runner(request: Mapping[str, Any], timeout_s: float) -> dict:
        return run_fake_theme_probe(
            tenant, day,
            themes=tuple(request.get("themes") or THEME_NAMES),
            platforms=tuple(request.get("platforms")
                            or THEME_PROBE_PLATFORMS),
            dark=request.get("dark"))

    return runner


def build_theme_probe_runner(
        context: Any, env: Mapping[str, str] | None = None,
        ) -> tuple[Callable | None, dict[str, Any]]:
    """``(runner|None, wiring)`` from deployment env.

    Unconfigured (no tenant/member/destination) -> ``(None,
    wiring)`` and the endpoint stays an honest 503.  Wiring is
    booleans + env names only — never a configured destination.
    The sender/tap seams resolve per call from the context, so a
    runner built before adapter pairing still works once the
    runtime binds them; until then each call 503s pre-send.
    """
    config = theme_probe_config(env)
    wiring = {
        "probe": "themes-design",
        "path": "/probe/themes-design",
        "bearer_env": "LIVE_PROOF_THEMES_BEARER",
        "config_env": dict(CONFIG_ENV),
        "configured": config.configured,
        "missing_env": config.missing(),
        "sender_seam_bound_at_build":
            _seam(context, _SENDER_ATTRS) is not None,
        "tap_waiter_bound_at_build":
            _seam(context, _WAITER_ATTRS) is not None,
    }
    if not config.configured:
        return None, wiring

    def runner(request: Mapping[str, Any], timeout_s: float) -> dict:
        themes = tuple(request.get("themes") or THEME_NAMES)
        platforms = tuple(request.get("platforms")
                          or THEME_PROBE_PLATFORMS)
        # Preflight everything before the first send: a probe that
        # sent WhatsApp cards and then discovered Telegram was
        # unconfigured would leave Stephanie half-tapped and the
        # ack half-true.
        missing = config.missing(platforms)
        sender = _seam(context, _SENDER_ATTRS)
        waiter = _seam(context, _WAITER_ATTRS)
        if sender is None:
            missing.append("themes_probe_sender (live sender seam)")
        if waiter is None:
            missing.append(
                "themes_probe_tap_waiter (live tap waiter seam)")
        if missing:
            raise ThemeProbeUnconfigured(missing)

        packet = build_theme_probe_packet(
            config.tenant, themes=themes, platforms=platforms,
            dark=request.get("dark"))
        cells = packet["cells"]
        per_cell_timeout = max(1.0, float(timeout_s) / max(1, len(cells)))
        sent = taps = duplicate_dispatches = 0
        renders: dict[str, str] = {}
        routes: dict[str, str] = {}
        for cell in cells:
            verdict = sender(
                cell, destination=config.destination(cell["platform"]),
                member=config.member, timeout_s=per_cell_timeout)
            verdict = verdict if isinstance(verdict, Mapping) else {}
            render = str(verdict.get("render") or "unknown")
            route = str(verdict.get("route") or "")
            # Worst verdict per platform wins: one numbered card
            # among natives is not a native-buttons pass.
            prior = renders.get(cell["platform"])
            if prior is None or (prior == "native"
                                 and render != "native"):
                renders[cell["platform"]] = render
                routes[cell["platform"]] = route
            if verdict.get("sent") is not True:
                continue
            sent += 1
            tap = waiter(f"theme:{cell['theme']}:keep",
                         member=config.member,
                         timeout_s=per_cell_timeout)
            tap = tap if isinstance(tap, Mapping) else {}
            if tap.get("tap_received") is True \
                    and tap.get("dispatched_once") is True:
                taps += 1
            dup = tap.get("duplicate_dispatches")
            if isinstance(dup, int) and not isinstance(dup, bool) \
                    and dup > 0:
                duplicate_dispatches += dup
        fake_ack = run_fake_theme_probe(
            config.tenant, themes=themes, platforms=platforms,
            dark=request.get("dark"))
        # The fake pass above is only the render/tap *shape* check
        # (fonts/cards/buttons/WCAG/rotation); live truth comes
        # from the sender/tap verdicts counted here.
        return {
            "ok": bool(packet["ok"] and sent == len(cells)
                       and taps == len(cells)
                       and duplicate_dispatches == 0
                       and all(r == "native" for r in renders.values())),
            "probe": "themes-design",
            "fake": False,
            "live": True,
            "status": packet["status"],
            "pick": "rotate",
            "themes_rendered": sorted({c["theme"] for c in cells}),
            "platforms_rendered": sorted({c["platform"]
                                          for c in cells}),
            "cells_total": len(cells),
            "cells_ok": packet["cells_ok"],
            "fonts_ok": fake_ack["fonts_ok"],
            "cards_ok": fake_ack["cards_ok"],
            "buttons_ok": fake_ack["buttons_ok"],
            "wcag_ok": fake_ack["wcag_ok"],
            "sent": sent,
            "taps_dispatched": taps,
            "duplicate_dispatches": duplicate_dispatches,
            "renders": renders,
            "routes": routes,
            "rotation_ok": packet["rotation"]["ok"],
            "today_theme": packet["rotation"]["today_theme"],
            "next_change": packet["rotation"]["next_change"],
            "families_covered":
                packet["rotation"]["families_covered"],
            "block_repeats": packet["rotation"]["block_repeats"],
            "gaps": fake_ack["gaps"],
            "evidence_sha256": fake_ack["evidence_sha256"],
        }

    return runner, wiring
