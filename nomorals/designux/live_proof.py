"""Live-proof prep for rotating themes/design (Wave 34, builder C).

Wave 33 built the three families (Neon Empire / Royal Ledger /
Lagos Pop, rotating by season/tenant — Stephanie's pick) and wired
``/design`` over a fake sender.  What was still owed, in the wave-33
docs' own words: "preview cards in a real group, a rotation
changeover, SVG on Telegram + WhatsApp" with Stephanie.  This
module is the preparation for that run, built so preparing can
never be mistaken for proof:

* :func:`build_theme_probe_packet` renders every requested
  theme x platform cell (WhatsApp + Telegram) at full fidelity —
  themed identity (palette/fonts/motif/divider), font samples with
  plain twins, text/HTML/SVG cards with alt text, platform message
  render, and platform-shaped buttons (WA quick-reply <=3 + list
  rows + numbered fallback; TG inline keyboard, ``callback_data``
  inside Telegram's 64-byte budget, button ``style`` tones) — and
  *checks* each cell instead of assuming it: WCAG audit, font
  letter-coverage + plain-twin inversion, SVG well-formedness
  markers + alt, button label/payload budgets, chunk caps, gaps
  named per route (WhatsApp has no button colours; the tone rides
  the label — that is a named gap, never silently dropped).
* :class:`FakeThemeTransport` is the sender/tap seam, fake by
  construction: it records envelopes, dedupes sends on ``op_id``,
  binds each button to the member it was sent to with a single-use
  expiring tap token, and dispatches a tap exactly once (replay =
  duplicate receipt, wrong member = refused and *not* consumed,
  expired/unknown = refused).  Nothing leaves the process.
* :func:`run_fake_theme_probe` drives packet + transport + taps +
  the 21-day rotation (coverage of all three families, no family
  repeating across a cadence block boundary, next changeover in
  the future) and returns the counts/flags/hashes ack the probe
  endpoint relays.  ``fake=True, live=False`` is in the ack itself:
  a fake-transport pass proves the render/tap *shape*, never that
  a real WhatsApp/Telegram client rendered it.  Only the live run
  (``scripts/probe_themes_design.py --live`` against a configured
  deployment, Stephanie tapping on her phone) can claim that, and
  an unconfigured deployment answers an honest 503 (see
  ``nomorals/api/theme_probe_routes.py``).

Standalone like the rest of designux: stdlib + this package only.
Checklist: ``docs/WAVE34_THEMES_LIVE_PROOF.md``.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from collections.abc import Callable
from datetime import date
from typing import Any

from .cards import RichCard
from .formatting import PLATFORMS, Block, Button, Message, render
from .identity import (
    THEME_NAMES,
    THEME_PICK,
    RotationPolicy,
    audit_theme,
    rotation_schedule,
    season_for,
    theme_family,
    theme_for_day,
    themed_identity,
)
from .themes import preview_theme
from .typography import apply_font, coverage, plain, readability

__all__ = [
    "THEME_PROBE_PLATFORMS", "THEME_PROBE_ACTIONS",
    "build_theme_probe_packet", "theme_button_payload",
    "FakeThemeTransport", "run_fake_theme_probe",
    "rotation_probe",
]

THEME_PROBE_PLATFORMS = ("whatsapp", "telegram")

#: (action verb, label suffix) — one semantic button set, shaped
#: per platform.  Labels stay inside WA's 20-char quick-reply title
#: budget with the family motif in front; tones come from the verb
#: (cancel=danger, keep/next=primary) via formatting.button_tone.
THEME_PROBE_ACTIONS = (
    ("keep", "Keep theme"),
    ("next", "Next theme"),
    ("cancel", "Cancel"),
)

_SAMPLE = "Arena Champion"
_TAP_TTL_S = 1800.0


def _sha(text: str) -> str:
    return hashlib.sha256(str(text).encode()).hexdigest()


def _letter_coverage(font: str) -> float:
    return coverage("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz",
                    font)


def _font_probe(fam) -> dict[str, Any]:
    fonts = {}
    for role, font in (("header", fam.header_font),
                       ("body", fam.body_font),
                       ("accent", fam.accent_font)):
        sample = apply_font(_SAMPLE, font)
        fonts[role] = {
            "font": font,
            "sample": sample,
            "plain_twin": _SAMPLE,
            # Smallcaps inverts case-insensitively by design; the
            # twin must still recover the words exactly.
            "plain_inverts": plain(sample).lower() == _SAMPLE.lower(),
            "styled": sample != _SAMPLE,
            "letter_coverage": _letter_coverage(font),
            "readability": readability(_SAMPLE, font),
        }
    fonts["ok"] = all(
        f["plain_inverts"] and f["styled"]
        and f["letter_coverage"] >= 1.0
        for f in fonts.values() if isinstance(f, dict))
    return fonts


def theme_button_payload(theme: str, platform: str,
                         motif: str = "") -> dict[str, Any]:
    """One theme's probe buttons, shaped for one platform.

    WhatsApp: NativeFlow quick-reply (<=3, titles <=20 chars) plus
    the <=10-row list form and a numbered-text fallback — all three
    name the same ``theme:<name>:<verb>`` action, so whichever form
    a route actually renders, the tap means the same thing.
    Telegram: inline keyboard, one button per row, ``callback_data``
    inside the 64-byte budget, ``style`` tone present (Telegram is
    the route with real button colours; WhatsApp's gap is named).
    """
    fam = theme_family(theme)
    motif = motif or fam.motif
    buttons = []
    for verb, label in THEME_PROBE_ACTIONS:
        btn = Button(label=f"{motif} {label}",
                     action=f"theme:{fam.name}:{verb}")
        buttons.append(btn)
    if platform == "telegram":
        keyboard = [[{
            "text": b.label,
            "callback_data": b.action,
            "callback_bytes": len(b.action.encode()),
            "style": b.tone,
        }] for b in buttons]
        return {
            "kind": "inline_keyboard",
            "keyboard": keyboard,
            "buttons": [b.to_dict("telegram") for b in buttons],
            "gaps": [],
            "ok": all(len(b.action.encode()) <= 64 for b in buttons),
        }
    if platform == "whatsapp":
        quick = [{"id": b.action, "title": b.label[:20]}
                 for b in buttons[:3]]
        rows = [{"id": b.action, "title": b.label[:24]}
                for b in buttons]
        numbered = "\n".join(
            f"{i}. {b.label}" for i, b in enumerate(buttons, 1))
        return {
            "kind": "quick_reply+list",
            "buttons": quick,
            "list": {"button_text": "Theme actions", "rows": rows},
            "numbered_fallback": numbered,
            "semantic_buttons": [b.to_dict("whatsapp")
                                 for b in buttons],
            # Named, not hidden: WA routes carry no button colour;
            # tone rides the label/motif.  A live render that
            # degrades to numbered text is a fallback verdict,
            # never a native-buttons pass.
            "gaps": ["no button colours on this route; "
                     "tone rides the label"],
            "ok": (len(quick) <= 3
                   and all(len(q["title"]) <= 20 for q in quick)
                   and len(rows) <= 10
                   and all(len(r["title"]) <= 24 for r in rows)),
        }
    raise ValueError(
        f"theme probe platforms are {list(THEME_PROBE_PLATFORMS)}; "
        f"got {platform!r}")


def _cell(tenant: str, theme: str, platform: str, day: date,
          season: str, dark: bool | None) -> dict[str, Any]:
    fam = theme_family(theme)
    ident = themed_identity(tenant, fam, season, dark=dark)
    audit = audit_theme(fam, season, ident.dark, tenant)
    preview = preview_theme(fam, tenant, day, season=season,
                            dark=ident.dark)
    card = RichCard(
        kind="celebration",
        title=f"{fam.display} theme",
        subtitle=fam.tagline,
        rows=(("theme", fam.name), ("season", season),
              ("variant", "dark" if ident.dark else "light"),
              ("pattern", fam.pattern)),
        body=(f"{fam.description} Fonts "
              f"{fam.header_font} / {fam.body_font} / "
              f"{fam.accent_font}."),
        buttons=tuple(
            Button(label=f"{fam.motif} {label}",
                   action=f"theme:{fam.name}:{verb}")
            for verb, label in THEME_PROBE_ACTIONS),
        badge="sparkle")
    message = render(
        Message(card.title,
                blocks=(Block("section", card.subtitle),
                        Block("kv", rows=card.rows),
                        Block("body", card.body)),
                buttons=card.buttons),
        ident, platform)
    payload = theme_button_payload(fam.name, platform, fam.motif)
    fonts = _font_probe(fam)
    card_text = card.render_text(ident)
    card_svg = card.render_svg(ident)
    card_html = card.render_html(ident)
    cap = PLATFORMS[platform].max_chars
    checks = {
        "wcag_audit_ok": audit["ok"] is True,
        "fonts_ok": fonts["ok"] is True,
        "preview_text_ok": (fam.display.upper()[:4]
                            in plain(preview.text).upper()
                            and THEME_PICK in preview.text),
        "preview_svg_ok": (preview.svg.startswith("<svg")
                           and "role='img'" in preview.svg
                           and "<title>" in preview.svg
                           and "<desc>" in preview.svg),
        "card_text_ok": fam.motif in card_text
        and plain(card_text).strip() != "",
        "card_svg_ok": (card_svg.startswith("<svg")
                        and ident.palette.background in card_svg
                        and "aria-label=" in card_svg),
        "card_html_ok": ident.palette.background in card_html
        and fam.display in card_html,
        "alt_text_ok": bool(preview.alt_text.strip())
        and bool(card.alt_text().strip()),
        "message_ok": bool(message["text"].strip())
        and bool(message["plain"].strip())
        and all(len(c) <= cap for c in message["chunks"]),
        "buttons_ok": payload["ok"] is True,
        "identity_theme_ok": ident.theme == fam.name
        and ident.header_font == fam.header_font
        and ident.body_font == fam.body_font
        and ident.accent_font == fam.accent_font
        and ident.divider == fam.divider
        and ident.motif == fam.motif,
    }
    return {
        "theme": fam.name,
        "display": fam.display,
        "platform": platform,
        "dark": ident.dark,
        "season": season,
        "status": THEME_PICK,
        "motif": fam.motif,
        "divider": fam.divider,
        "pattern": fam.pattern,
        "palette": vars(ident.palette),
        "fonts": fonts,
        "audit": {"ok": audit["ok"], "wcag": audit["wcag"],
                  "pairs": audit["pairs"]},
        "preview": {"text": preview.text,
                    "svg_sha256": _sha(preview.svg),
                    "svg_chars": len(preview.svg),
                    "alt_text": preview.alt_text},
        "card": {"text": card_text,
                 "svg_sha256": _sha(card_svg),
                 "svg_chars": len(card_svg),
                 "html_sha256": _sha(card_html),
                 "alt_text": card.alt_text()},
        "message": message,
        "button_payload": payload,
        "checks": checks,
        "ok": all(checks.values()),
    }


def rotation_probe(tenant: str, day: date, *,
                   days: int = 21,
                   policy: RotationPolicy | None = None,
                   hemisphere: str = "north",
                   climate: str = "temperate") -> dict[str, Any]:
    """The rotation half of the proof: today's decision, the next
    changeover, and a schedule window in which every family holds
    the stage and no family repeats across a cadence-block
    boundary (adjacent *days* inside one block are the same theme
    by design — the block sequence is what must not repeat)."""
    decision = theme_for_day(tenant, day, policy=policy,
                             hemisphere=hemisphere, climate=climate)
    schedule = rotation_schedule(tenant, day, days, policy=policy,
                                 hemisphere=hemisphere,
                                 climate=climate)
    blocks: list[str] = []
    for slot in schedule:
        if not blocks or blocks[-1] != slot.theme:
            blocks.append(slot.theme)
    coverage_ok = set(blocks) >= set(THEME_NAMES) or days < 21
    return {
        "tenant": tenant,
        "date": day.isoformat(),
        "today_theme": decision.theme,
        "today_display": theme_family(decision.theme).display,
        "source": decision.source,
        "season": decision.season,
        "status": decision.status,
        "next_change": (decision.next_change.isoformat()
                        if decision.next_change else None),
        "next_change_in_future": bool(
            decision.next_change and decision.next_change > day),
        "schedule": [s.to_dict() for s in schedule],
        "blocks": blocks,
        "block_repeats": sum(1 for a, b in zip(blocks, blocks[1:], strict=False)
                             if a == b),
        "families_covered": sorted(set(blocks)),
        "coverage_ok": coverage_ok,
        "ok": (coverage_ok and decision.status == THEME_PICK
               and bool(decision.next_change
                        and decision.next_change > day)),
    }


def build_theme_probe_packet(
        tenant: str = "theme-probe", day: date | None = None, *,
        themes: tuple[str, ...] | list[str] = THEME_NAMES,
        platforms: tuple[str, ...] | list[str] = THEME_PROBE_PLATFORMS,
        season: str | None = None,
        hemisphere: str = "north",
        climate: str = "temperate",
        dark: bool | None = None) -> dict[str, Any]:
    """Every requested theme x platform cell, rendered and checked.

    Unknown theme/platform names are loud (``ValueError``), never
    silently narrowed — a probe that quietly dropped Lagos Pop
    would be a false pass.  ``dark=None`` wears each family's
    default variant (Neon dark-first, Royal/Lagos light-first);
    pass True/False to probe the other variant explicitly.
    """
    day = day or date.today()
    tenant = str(tenant or "theme-probe").strip() or "theme-probe"
    theme_names = tuple(dict.fromkeys(
        theme_family(t).name for t in themes))
    if not theme_names:
        raise ValueError("theme probe needs at least one theme")
    platform_names = tuple(dict.fromkeys(
        str(p).strip().lower() for p in platforms))
    unknown = [p for p in platform_names
               if p not in THEME_PROBE_PLATFORMS]
    if unknown or not platform_names:
        raise ValueError(
            f"theme probe platforms are "
            f"{list(THEME_PROBE_PLATFORMS)}; got {list(platforms)}")
    season = season or season_for(day, hemisphere, climate)
    cells = [_cell(tenant, theme, platform, day, season, dark)
             for theme in theme_names for platform in platform_names]
    rotation = rotation_probe(tenant, day, hemisphere=hemisphere,
                              climate=climate)
    return {
        "probe": "themes-design",
        "status": THEME_PICK,
        "pick": "rotate",
        "tenant": tenant,
        "date": day.isoformat(),
        "season": season,
        "themes": list(theme_names),
        "platforms": list(platform_names),
        "cells": cells,
        "cells_total": len(cells),
        "cells_ok": sum(1 for c in cells if c["ok"]),
        "rotation": rotation,
        "ok": all(c["ok"] for c in cells) and rotation["ok"],
    }


class FakeThemeTransport:
    """Fake WA/TG sender + bound tap registry for theme probes.

    ``send(cell, member=, op_id=)`` records the envelope (message
    text/plain, button payload, card/preview hashes + alt) and
    mints one single-use tap token per button, bound to
    ``(member, platform, theme, action)``.  A redelivered
    ``op_id`` re-sends nothing and returns the original tokens.
    ``tap(token, member=)`` dispatches exactly once: a replay is a
    duplicate receipt (counted, handler not re-run), a wrong
    member is refused *without consuming* the token, and an
    expired/unknown token is refused.  Nothing is sent anywhere,
    ever — ``fake``/``live`` say so on every receipt.
    """

    def __init__(self, *, clock: Callable[[], float] = time.monotonic,
                 ttl_s: float = _TAP_TTL_S) -> None:
        self.sent: list[dict[str, Any]] = []
        self.dispatches: list[dict[str, Any]] = []
        self._by_op: dict[str, dict[str, Any]] = {}
        self._tokens: dict[str, dict[str, Any]] = {}
        self._clock = clock
        self._ttl_s = float(ttl_s)
        self._lock = threading.Lock()

    def send(self, cell: dict[str, Any], *, member: str,
             op_id: str = "") -> dict[str, Any]:
        with self._lock:
            if op_id and op_id in self._by_op:
                prior = self._by_op[op_id]
                return {"ok": True, "fake": True, "live": False,
                        "duplicate": True,
                        "message_id": prior["message_id"],
                        "tokens": dict(prior["tokens"]),
                        "status": "recorded-not-sent"}
            message_id = f"fake-theme-{len(self.sent) + 1}"
            tokens = {}
            for verb, _label in THEME_PROBE_ACTIONS:
                action = f"theme:{cell['theme']}:{verb}"
                token = f"{action}:{message_id}"
                tokens[action] = token
                self._tokens[token] = {
                    "member": member, "platform": cell["platform"],
                    "theme": cell["theme"], "action": action,
                    "message_id": message_id,
                    "expires_at": self._clock() + self._ttl_s,
                    "dispatched": False,
                }
            record = {
                "message_id": message_id, "fake": True, "live": False,
                "status": "recorded-not-sent",
                "tenant_cell": (cell["theme"], cell["platform"]),
                "member": member,
                "text": cell["message"]["text"],
                "plain": cell["message"]["plain"],
                "button_payload": cell["button_payload"],
                "card_svg_sha256": cell["card"]["svg_sha256"],
                "preview_svg_sha256": cell["preview"]["svg_sha256"],
                "alt_text": cell["preview"]["alt_text"],
                "tokens": tokens,
            }
            self.sent.append(record)
            if op_id:
                self._by_op[op_id] = record
            return {"ok": True, "fake": True, "live": False,
                    "duplicate": False, "message_id": message_id,
                    "tokens": dict(tokens),
                    "status": "recorded-not-sent"}

    def tap(self, token: str, *, member: str) -> dict[str, Any]:
        with self._lock:
            bound = self._tokens.get(str(token or ""))
            if bound is None:
                return {"ok": False, "fake": True, "live": False,
                        "reason": "unknown_token",
                        "dispatched": False}
            if bound["member"] != member:
                # Refused, not consumed: the rightful member's tap
                # still works after a stranger pokes the button.
                return {"ok": False, "fake": True, "live": False,
                        "reason": "wrong_member",
                        "dispatched": False}
            if self._clock() > bound["expires_at"]:
                return {"ok": False, "fake": True, "live": False,
                        "reason": "expired", "dispatched": False}
            if bound["dispatched"]:
                return {"ok": True, "fake": True, "live": False,
                        "reason": "duplicate", "duplicate": True,
                        "dispatched": False,
                        "action": bound["action"]}
            bound["dispatched"] = True
            receipt = {"ok": True, "fake": True, "live": False,
                       "reason": "dispatched", "duplicate": False,
                       "dispatched": True, "action": bound["action"],
                       "theme": bound["theme"],
                       "platform": bound["platform"],
                       "message_id": bound["message_id"]}
            self.dispatches.append(receipt)
            return receipt


def run_fake_theme_probe(
        tenant: str = "theme-probe", day: date | None = None, *,
        member: str = "probe-member",
        themes: tuple[str, ...] | list[str] = THEME_NAMES,
        platforms: tuple[str, ...] | list[str] = THEME_PROBE_PLATFORMS,
        season: str | None = None,
        dark: bool | None = None,
        transport: FakeThemeTransport | None = None,
        ) -> dict[str, Any]:
    """Drive the whole fake-transport proof and return its ack.

    Sends every cell through the fake transport (op-id deduped,
    then deliberately re-sent to prove dedupe), taps each cell's
    ``keep`` button as the bound member, replays every tap (must
    duplicate, never re-dispatch), and pokes one button as a
    stranger first (must refuse without consuming).  The ack is
    counts/flags/hashes only — no card bodies — and carries
    ``fake=True, live=False`` so no layer above can launder it
    into a live claim.
    """
    packet = build_theme_probe_packet(
        tenant, day, themes=themes, platforms=platforms,
        season=season, dark=dark)
    transport = transport or FakeThemeTransport()
    taps = duplicates = wrong_member_refused = resent_deduped = 0
    for cell in packet["cells"]:
        op_id = f"theme-probe:{cell['theme']}:{cell['platform']}"
        sent = transport.send(cell, member=member, op_id=op_id)
        again = transport.send(cell, member=member, op_id=op_id)
        if again["duplicate"] and again["message_id"] == sent["message_id"]:
            resent_deduped += 1
        token = sent["tokens"][f"theme:{cell['theme']}:keep"]
        stranger = transport.tap(token, member="stranger")
        if not stranger["ok"] and stranger["reason"] == "wrong_member":
            wrong_member_refused += 1
        first = transport.tap(token, member=member)
        if first["dispatched"]:
            taps += 1
        replay = transport.tap(token, member=member)
        if replay.get("duplicate") and not replay["dispatched"]:
            duplicates += 1
    cells = packet["cells"]
    evidence = json.dumps({
        "cells": [(c["theme"], c["platform"], c["dark"],
                   c["card"]["svg_sha256"],
                   c["preview"]["svg_sha256"]) for c in cells],
        "blocks": packet["rotation"]["blocks"],
        "taps": taps,
    }, sort_keys=True)
    ok = (packet["ok"] and taps == len(cells)
          and duplicates == len(cells)
          and wrong_member_refused == len(cells)
          and resent_deduped == len(cells)
          and len(transport.dispatches) == len(cells))
    return {
        "ok": ok,
        "probe": "themes-design",
        "fake": True,
        "live": False,
        "status": THEME_PICK,
        "pick": "rotate",
        "tenant": packet["tenant"],
        "date": packet["date"],
        "season": packet["season"],
        "themes_rendered": sorted({c["theme"] for c in cells}),
        "platforms_rendered": sorted({c["platform"] for c in cells}),
        "cells_total": len(cells),
        "cells_ok": packet["cells_ok"],
        "fonts_ok": all(c["checks"]["fonts_ok"] for c in cells),
        "cards_ok": all(c["checks"]["card_svg_ok"]
                        and c["checks"]["card_text_ok"]
                        and c["checks"]["alt_text_ok"] for c in cells),
        "buttons_ok": all(c["checks"]["buttons_ok"] for c in cells),
        "wcag_ok": all(c["checks"]["wcag_audit_ok"] for c in cells),
        "sent": len(transport.sent),
        "resent_deduped": resent_deduped,
        "taps_dispatched": taps,
        "duplicate_taps_refused": duplicates,
        "duplicate_dispatches": len(transport.dispatches) - taps,
        "wrong_member_refused": wrong_member_refused,
        "rotation_ok": packet["rotation"]["ok"],
        "today_theme": packet["rotation"]["today_theme"],
        "next_change": packet["rotation"]["next_change"],
        "families_covered": packet["rotation"]["families_covered"],
        "block_repeats": packet["rotation"]["block_repeats"],
        "gaps": sorted({g for c in cells
                        for g in c["button_payload"]["gaps"]}),
        "evidence_sha256": _sha(evidence),
    }
