"""Motion-card delivery wiring: festival / arena-moment packets
into the card photo lane + Telegram live-edit lane (wave 54).

Wave 53 built Motion Cards (``designux.motion_cards``): generated
festival/arena storyboards, preview packets, honest WA/TG legs,
fake transport only.  It declared two commands —
``festival_card`` / ``arena_moment_card`` — and named the owed
seams.  This module is the arena-owned half of those seams,
mirroring ``card_delivery`` (wave 51) + ``card_photo_lane``
(wave 52):

* **Poster PNG through the wave-50 atelier.**  The storyboard
  finale becomes a ``CardArtSpec`` (same primitives, contrast
  repair, typography pairing) and ``render_png`` rasterizes it.
  The packet then carries the exact shape the card photo lane
  already consumes (``raster_status`` / ``image`` b64+sha256 pin
  / ``svg`` / ``caption`` / ``plain_caption`` / legs), so
  ``deliver_card_photo`` / ``card_photo_media_head`` — and the
  runtime ``_arena_card_photo`` seam via ``result["card_art"]``
  — carry it with exactly-once claim, caption + buttons, and
  the honest SVG/text fallback.  No Pillow (or a renderer that
  returns nothing / non-PNG bytes) is ``raster_unavailable`` /
  ``raster_invalid`` by name; SVG is never dressed as a photo.
* **Telegram live-edit lane.**  The wave-53 TG frames are
  per-scene; ``LiveEditSession.update`` is monotonic-cumulative
  (the display never goes backwards), so the wired frames are
  cumulative storyboard text, spaced by the scene schedule,
  and the terminal ``finish`` lands the complete storyboard
  with the packet's inline buttons — complete even if every
  interim edit is coalesced or refused (the session's own
  exactly-one fallback send).  Reduced motion never edits:
  one complete static send, labelled.
* **WhatsApp leg, honestly labelled.**  No live edit on
  WhatsApp, and the animated sticker is still a *spec* — no
  sticker bytes are rendered here.  What actually rides is
  the poster PNG through the photo lane + caption + buttons/
  list rows, or poster+caption under reduced motion / over
  the house sticker cap.  Every WA leg carries that sentence
  in ``wa_leg_label`` so no surface can overclaim it.
* **Declared intents, data only.**  ``catalog_entries`` /
  ``control_entries`` / ``parity_cells`` pin the two kinds for
  the integrator (control/parity/departments/census are not
  edited here).  Parity stays ``degraded`` on WA/TG until a
  real storyboard tap/photo is probed with Stephanie;
  numbered text works.

Fake legs only in tests: injected gateway/adapter/transport,
no network opened here, nothing faked sent.  Domain naming:
festival card, arena moment card, motion card.
"""
from __future__ import annotations

import base64
import hashlib
import json
from datetime import date
from typing import Any, Callable, Sequence

from ..designux.card_atelier import (
    CardArtSpec,
    audit_card_art,
    pillow_status,
    render_png,
    render_svg,
)
from ..designux.identity import repair_contrast
from ..designux.motion_cards import (
    ARENA_MOMENTS,
    Storyboard,
    arena_card,
    build_preview_packet,
    festival_card,
)
from ..designux.typography import wrap_display
from .card_photo_lane import (
    CardPhotoLane,
    card_photo_media_head,
    deliver_card_photo,
    photo_lane_note,
)

__all__ = [
    "MOTION_COMMAND_INTENTS", "MOTION_KINDS", "MOTION_VERBS",
    "MOTION_MENU_KINDS", "MOTION_THEMES",
    "catalog_entries", "control_entries", "parity_cells",
    "motion_wiring_bundle", "parse_motion_args",
    "poster_spec", "packet_from_storyboard",
    "build_motion_card_packet", "build_festival_card_packet",
    "build_arena_moment_card_packet",
    "whatsapp_leg_label", "telegram_live_edit_frames",
    "deliver_motion_card_photo", "motion_card_media_head",
    "deliver_whatsapp_motion_card",
    "deliver_telegram_live_edit",
    "deliver_telegram_live_edit_adapter",
    "festival_card_actions", "arena_moment_card_actions",
    "motion_card_result", "motion_card_reply_note",
    "photo_lane_note",
]

MOTION_THEMES = ("neon", "royal", "lagos_pop")
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

#: The two motion primaries wave 53 declared.  ``kind`` is the
#: storyboard composition; ``name`` is the control/catalog kind
#: the integrator registers (exactly these two, nothing else).
MOTION_COMMAND_INTENTS: tuple[dict[str, Any], ...] = (
    {"name": "festival_card", "verb": "festival_card",
     "aliases": ["festivalcard", "motion_festival"],
     "args": "[neon|royal|lagos_pop] [reduced]",
     "phase": "24/7", "menu": "festival_card",
     "blurb": "Festival card: generated motion storyboard "
              "(opening, lineup, detail, finale) with poster "
              "photo and buttons",
     "department": "designux-motion-cards", "kind": "festival"},
    {"name": "arena_moment_card", "verb": "arena_moment_card",
     "aliases": ["moment_card", "arena_moment"],
     "args": "[versus|champion|comeback|streak|result] "
             "[neon|royal|lagos_pop] [reduced]",
     "phase": "24/7", "menu": "arena_moment_card",
     "blurb": "Arena moment card: generated motion storyboard "
              "(opening, tale of the tape, verdict, finale) "
              "with poster photo and buttons",
     "department": "designux-motion-cards", "kind": "arena"},
)
MOTION_KINDS: tuple[str, ...] = tuple(
    e["name"] for e in MOTION_COMMAND_INTENTS)
MOTION_VERBS: tuple[str, ...] = tuple(
    e["verb"] for e in MOTION_COMMAND_INTENTS)
MOTION_MENU_KINDS: frozenset[str] = frozenset(MOTION_KINDS)
_COMMAND_BY_KIND = {e["kind"]: e["name"]
                    for e in MOTION_COMMAND_INTENTS}
assert len(MOTION_KINDS) == len(set(MOTION_KINDS)) == 2


def catalog_entries() -> list[dict[str, Any]]:
    """The two primaries as integrator catalog data, same shape
    as ``card_delivery.catalog_entries``."""
    return [{
        **e, "aliases": list(e["aliases"]),
        "usage": f"/{e['name']} {e['args']}".strip(),
        "verb_usage": f"/arena {e['verb']} {e['args']}".strip(),
        "example": f"/arena {e['verb']}",
        "handler": "nomorals.arena.departments."
                   "DepartmentHub.dispatch",
        "scope": "group", "admin_only": False,
        "mutating": False, "menu_opening": True,
    } for e in MOTION_COMMAND_INTENTS]


def control_entries() -> list[dict[str, Any]]:
    return [{
        "kind": e["name"], "control_arity": (0, None),
        "public": True, "admin": False,
        "help": {
            "what": e["blurb"] + ". Motion Cards department, "
                    "per-tenant (your group's own world); "
                    "Telegram live-edit storyboard, WhatsApp "
                    "poster photo + caption (animated sticker "
                    "is spec-only, no sticker bytes; no live "
                    "edit on WhatsApp), numbered text always "
                    "rides, reduced-motion static twin.",
            "usage": f"/{e['name']} {e['args']} · "
                     f"/arena {e['verb']} {e['args']}",
            "example": f"/arena {e['verb']}",
            "related": "/festival_card · /arena_moment_card"},
        "short": f"{e['blurb']} — /{e['name']}"}
        for e in MOTION_COMMAND_INTENTS]


def parity_cells() -> list[dict[str, Any]]:
    """Kind x surface, no live-proof claims: wave 54 wired the
    poster photo lane + TG live-edit lane code-side (fake legs
    in tests), but the cells stay ``degraded`` until a real
    storyboard/photo/tap is probed with Stephanie; numbered
    text works.  The WA note names the sticker spec honestly."""
    cells = []
    for e in MOTION_COMMAND_INTENTS:
        for surface in ("whatsapp", "telegram", "numbered"):
            if surface == "numbered":
                note = "numbered storyboard + picks"
            elif surface == "whatsapp":
                note = ("poster PNG photo lane wired code-side "
                        "(exactly-once media head, caption + "
                        "buttons/list, SVG/text fallback); "
                        "animated sticker spec only — no "
                        "sticker bytes rendered; no live edit "
                        "on WhatsApp; live photo/tap not yet "
                        "probed")
            else:
                note = ("live-edit storyboard lane wired "
                        "code-side (cumulative frames, complete "
                        "final + inline buttons, poster photo "
                        "lane beside it); live edit/photo/tap "
                        "not yet probed")
            cells.append({
                "kind": e["name"], "surface": surface,
                "status": "works" if surface == "numbered"
                          else "degraded",
                "note": note})
    return cells


def motion_wiring_bundle() -> dict[str, Any]:
    """Declared surface + wired seams (data only; the shared
    registries are the integrator's edit, kinds listed exactly)."""
    from ..designux.motion_cards import motion_integrator_bundle
    return {
        "catalog": catalog_entries(),
        "control": control_entries(),
        "control_kinds_needed": list(MOTION_KINDS),
        "parity": parity_cells(),
        "motion_cards": motion_integrator_bundle(),
        "fake_legs": True,
        "photo_lane": "card_photo_lane wired (wave 54): poster "
                      "PNG via wave-50 atelier render -> media "
                      "head/gateway send_media, exactly-once "
                      "claim, caption + buttons, SVG/text "
                      "fallback named",
        "telegram_lane": "live_edit LiveEditSession wired "
                         "(wave 54): cumulative storyboard "
                         "frames, complete final + inline "
                         "buttons; reduced motion = one static "
                         "send, no edits",
        "whatsapp_lane": "poster photo + caption/buttons; "
                         "animated sticker spec only — no "
                         "sticker bytes rendered; no live edit "
                         "on WhatsApp, labelled on every leg",
        "live_proof": "owed: storyboard taps + poster photo on "
                      "WA/TG and reduced-motion rendering on a "
                      "real phone, with Stephanie",
    }


# ── argument parsing ─────────────────────────────────────────────

def parse_motion_args(argv: Sequence[str], *,
                      allow_moment: bool = False
                      ) -> dict[str, Any]:
    """Split motion-card argv into theme / moment / reduced /
    accessible.  Anything else is named in ``unknown`` so the
    caller answers usage in words — never a silent drop."""
    theme = None
    moment = ""
    reduced = False
    accessible = False
    unknown: list[str] = []
    for raw in argv or []:
        word = str(raw).strip()
        low = word.lower()
        if not word:
            continue
        if low in MOTION_THEMES:
            theme = low
        elif low in ("rotate", "rotation"):
            theme = None
        elif low in ("reduced", "reduced-motion",
                     "reduced_motion", "static"):
            reduced = True
        elif low in ("accessible", "a11y"):
            accessible = True
        elif allow_moment and low in ARENA_MOMENTS:
            moment = low
        else:
            unknown.append(word)
    return {"theme": theme, "moment": moment,
            "reduced_motion": reduced, "accessible": accessible,
            "unknown": unknown}


# ── poster spec (storyboard finale -> atelier scene) ────────────

_STACKS = {
    "serif": "Georgia,'Times New Roman',serif",
    "sans": "'Segoe UI',Helvetica,Arial,sans-serif",
    "script": "'Segoe Script','Brush Script MT',cursive",
    "fraktur": "'Old English Text MT',Georgia,serif",
    "monospace": "'Consolas','DejaVu Sans Mono',monospace",
}


def _stack(font: str) -> str:
    for prefix, stack in _STACKS.items():
        if str(font).startswith(prefix):
            return stack
    return _STACKS["sans"]


def _text(x, y, s, size, fill, bg, role="body", anchor="start"):
    return {"kind": "text", "x": round(x, 1), "y": round(y, 1),
            "text": str(s), "size": size, "fill": fill, "bg": bg,
            "role": role, "anchor": anchor, "spacing": 0.0}


def _rect(x, y, w, h, fill, rx=0, opacity=1.0, stroke=None, sw=0):
    return {"kind": "rect", "x": x, "y": y, "w": w, "h": h,
            "fill": fill, "rx": rx, "opacity": opacity,
            "stroke": stroke, "sw": sw}


def poster_spec(sb: Storyboard) -> CardArtSpec:
    """The storyboard finale as a wave-50 atelier scene, so the
    poster PNG/SVG render through the same primitives, contrast
    repair and audit as land/rich-list/tournament cards.  Every
    fact on the poster comes from the storyboard; the decor
    line is labelled decoration in the packet, not a fact."""
    pal = sb.palette
    bg, surface = pal["background"], pal["surface"]
    ink = repair_contrast(pal["ink"], bg)
    muted = repair_contrast(pal["muted"], bg)
    accent = repair_contrast(pal["accent"], bg, 3.0)
    finale = sb.scenes[-1]
    width = height = 1080
    margin = 72
    prims: list[dict[str, Any]] = [
        {"kind": "gradient", "from": bg, "to": surface,
         "w": width, "h": height},
        _rect(0, 0, width, 18, pal["accent"]),
    ]
    if not sb.reduced_motion:
        # The generated particle field, frozen on the poster.
        for p in sb.choreography.get("particles", [])[:18]:
            prims.append({
                "kind": "circle",
                "cx": round(p["x_pct"] / 100 * width, 1),
                "cy": round(40 + p["y_pct"] / 100 * height * 0.6, 1),
                "r": max(3, int(p["size_px"]) // 2),
                "fill": accent, "opacity": 0.35,
                "stroke": None, "sw": 0})
    kicker = (f"{sb.display} · {sb.season} · "
              f"{'festival card' if sb.kind == 'festival' else 'arena moment card'}")
    prims.append(_text(margin, 96, kicker.upper(), 27, accent, bg,
                       "accent"))
    y = 96
    for line in wrap_display(sb.title, 20)[:3]:
        y += 76
        prims.append(_text(margin, y, line, 64, ink, bg, "header"))
    y += 30
    prims.append(_rect(margin, y, 180, 8, pal["accent"], rx=4))
    for line in wrap_display(finale.headline, 24)[:2]:
        y += 68
        prims.append(_text(margin, y, line, 54, ink, bg, "header"))
    for line in wrap_display(finale.body, 42)[:2]:
        y += 44
        prims.append(_text(margin, y, line, 30, muted, bg, "body"))
    rows = [(str(k), str(v)) for k, v in finale.rows[:5]]
    panel_y = y + 36
    panel_h = 44 + len(rows) * 58
    prims.append(_rect(margin, panel_y, width - 2 * margin,
                       panel_h, surface, rx=24, opacity=0.92,
                       stroke=pal["accent"], sw=2))
    row_ink = repair_contrast(pal["ink"], surface)
    ry = panel_y + 62
    for label, value in rows:
        prims.append(_text(margin + 36, ry, label[:28], 30,
                           row_ink, surface, "body"))
        prims.append(_text(width - margin - 36, ry, value[:34],
                           32, row_ink, surface, "numeric",
                           anchor="end"))
        ry += 58
    strip = " → ".join(s.name for s in sb.scenes)
    motion_note = ("static poster — reduced motion, same facts, "
                   "same order" if sb.reduced_motion else
                   f"{len(sb.scenes)} scenes over "
                   f"{sb.total_duration_ms / 1000:.1f}s · "
                   f"{sb.choreography['entrance']} entrance · "
                   f"{sb.choreography['stagger']} stagger")
    prims.append(_text(margin, height - 108, strip, 26, muted, bg,
                       "accent"))
    prims.append(_text(margin, height - 64, motion_note, 26,
                       muted, bg, "body"))
    prims.append(_rect(0, height - 18, width, 18, pal["accent"]))
    prims.append(_text(width - margin, height - 64,
                       sb.display, 24,
                       repair_contrast(pal["accent"], bg), bg,
                       "accent", anchor="end"))
    typography = {
        **sb.typography, "numeric": "monospace",
        "stacks": {role: _stack(sb.typography.get(role, "sans"))
                   for role in ("header", "body", "accent")},
    }
    typography["stacks"]["numeric"] = _STACKS["monospace"]
    alt = sb.alt_text + " Poster rows: " + "; ".join(
        f"{k}: {v}" for k, v in rows) + "."
    plain_caption = "\n".join(
        [sb.title, finale.headline, finale.body]
        + [f"{k}: {v}" for k, v in rows] + [motion_note])
    caption = (f"{sb.scenes[0].kinetic['headline_styled']}\n"
               f"(plain: {sb.title})\n{sb.decor_line}")
    spec = CardArtSpec(
        kind=sb.kind, title=sb.title,
        subtitle=finale.headline, theme=sb.theme,
        display=sb.display, tenant=sb.tenant, season=sb.season,
        dark=True, width=width, height=height,
        palette=dict(pal), typography=typography,
        primitives=tuple(prims), rows=tuple(rows),
        alt_text=alt, caption=caption,
        plain_caption=plain_caption, buttons=tuple(sb.buttons))
    canon = json.dumps(spec.to_dict(include_primitives=True),
                       sort_keys=True, ensure_ascii=False)
    object.__setattr__(
        spec, "fingerprint",
        hashlib.sha256(canon.encode()).hexdigest())
    return spec


# ── packet: preview packet + photo-lane shape ───────────────────

def whatsapp_leg_label(packet: dict[str, Any]) -> str:
    """The one honest WA sentence every leg/reply carries: what
    actually rides, what is spec-only, what does not exist."""
    leg = (packet.get("legs") or {}).get("whatsapp") or {}
    if packet.get("reduced_motion"):
        return ("WhatsApp: reduced motion — static poster "
                "photo + caption + buttons, no animated "
                "sticker, no live edit on WhatsApp; numbered "
                "storyboard always works.")
    if leg.get("sticker"):
        return ("WhatsApp: poster photo + caption + "
                "buttons/list ride the photo lane; the animated sticker is "
                "spec only — no sticker bytes rendered, not "
                "faked; no live edit on WhatsApp; numbered "
                "storyboard always works.")
    return ("WhatsApp: poster photo + caption + buttons/list "
            "ride the photo lane (storyboard over the house "
            "sticker cap, so no sticker spec); no live edit "
            "on WhatsApp; numbered storyboard always works.")


def _cumulative_frames(sb: Storyboard
                       ) -> tuple[list[dict[str, Any]], str]:
    """TG live-edit frames as cumulative storyboard text: each
    frame extends the previous (``LiveEditSession`` monotonic
    law), spaced by the scene schedule, final frame complete
    with numbered picks.  Scene text is kept beside it."""
    frames = []
    lines = [f"{sb.title} — {sb.display} · {sb.season}",
             sb.decor_line, ""]
    for scene in sb.scenes:
        scene_lines = [
            f"[{scene.start_ms / 1000:.1f}s {scene.name}] "
            f"{scene.kinetic['headline_styled']}",
            f"  (plain: {scene.headline})"]
        if scene.body:
            scene_lines.append("  " + scene.body)
        scene_lines += [f"  {k}: {v}" for k, v in scene.rows]
        lines += scene_lines
        frames.append({
            "at_ms": scene.start_ms, "scene": scene.name,
            "scene_text": "\n".join(scene_lines),
            "text": "\n".join(lines)})
    final_lines = list(lines) + [""]
    final_lines += [f"{i}. {label}" for i, (_, label)
                    in enumerate(sb.buttons, 1)]
    if sb.buttons:
        final_lines.append("Reply with a number, or tap a button.")
    return frames, "\n".join(final_lines)


def packet_from_storyboard(
        sb: Storyboard, *,
        png_renderer: Callable[[CardArtSpec], bytes | None] | None
        = None) -> dict[str, Any]:
    """One motion packet in both shapes at once: the wave-53
    preview packet (storyboard, contact sheet, legs, audit)
    plus the wave-52 card-photo-lane shape (``image`` /
    ``raster_status`` / ``svg`` / ``plain_caption``) so the
    existing photo lane and runtime media-head seam carry it
    unchanged.  ``png_renderer`` is the injected raster seam
    (default: atelier ``render_png``); tests inject fake legs,
    production gets Pillow or an honest absence."""
    packet = build_preview_packet(sb)
    spec = poster_spec(sb)
    svg = render_svg(spec)
    renderer = png_renderer or render_png
    try:
        png = renderer(spec)
    except Exception as exc:  # noqa: BLE001 - named, not raised
        png = None
        raster = (f"raster_unavailable: poster renderer failed "
                  f"({type(exc).__name__}); SVG + text only")
    else:
        if png and not bytes(png).startswith(_PNG_MAGIC):
            raster = ("raster_invalid: poster renderer returned "
                      "non-PNG bytes; SVG + text only, corrupt "
                      "bytes never handed to a surface")
            png = None
        elif png:
            raster = "png_ready"
        elif png_renderer is None and not pillow_status()["available"]:
            raster = ("raster_unavailable: Pillow missing, "
                      "SVG + text only")
        else:
            raster = ("raster_unavailable: poster PNG renderer "
                      "returned no bytes; SVG + text only")
    image = {"format": "png" if png else "svg",
             "width": spec.width, "height": spec.height,
             "alt_text": spec.alt_text,
             "sha256": hashlib.sha256(
                 png if png else svg.encode()).hexdigest(),
             "bytes": len(png) if png else len(svg.encode()),
             "b64": base64.b64encode(
                 png if png else svg.encode()).decode()}
    frames, final_text = _cumulative_frames(sb)
    legs = packet["legs"]
    tg = legs.get("telegram") or {}
    tg.update({
        "frames": frames,
        "final_text": final_text,
        "final_frame_is_complete": True,
        "photo": image, "image": image,
        "poster_png_status": raster,
        "reduced_motion": sb.reduced_motion,
        "lane": ("static final send (reduced motion — no "
                 "live edits)" if sb.reduced_motion else
                 "live-edit storyboard via LiveEditSession; "
                 "poster photo rides the card photo lane"),
    })
    legs["telegram"] = tg
    wa = legs.get("whatsapp") or {}
    wa.update({
        "image": image, "poster_png_status": raster,
        "reduced_motion": sb.reduced_motion,
        "live_edit": False,
    })
    legs["whatsapp"] = wa
    packet.update({
        "command": _COMMAND_BY_KIND[sb.kind],
        "reduced_motion": sb.reduced_motion,
        "accessible": sb.accessible,
        "total_duration_ms": sb.total_duration_ms,
        "spec": spec.to_dict(),
        "svg": svg, "image": image, "raster_status": raster,
        "plain_caption": spec.plain_caption,
        "poster_audit": audit_card_art(spec, png=png),
        "final_text": final_text,
        "live_proof": "owed — fake legs only here; storyboard "
                      "taps/poster photo/reduced-motion on a "
                      "real phone with Stephanie",
    })
    packet["legs"]["whatsapp"]["wa_leg_label"] = \
        whatsapp_leg_label(packet)
    packet["wa_leg_label"] = packet["legs"]["whatsapp"][
        "wa_leg_label"]
    json.dumps(packet)          # serialisable or it is a bug
    return packet


def build_motion_card_packet(
        kind: str, data: dict, *, tenant: str = "default",
        day: date | None = None, theme: str | None = None,
        magnitude: float = 0.7, reduced_motion: bool = False,
        accessible: bool = False,
        png_renderer: Callable[[CardArtSpec], bytes | None] | None
        = None) -> dict[str, Any]:
    """``kind`` is ``festival``/``arena`` or the command kind
    ``festival_card``/``arena_moment_card``.  Facts come only
    from ``data`` (wave-53 law); absence says so on the card."""
    key = str(kind or "").strip().lower()
    key = {"festival_card": "festival",
           "arena_moment_card": "arena"}.get(key, key)
    if key == "festival":
        sb = festival_card(
            data, tenant=tenant, day=day, theme=theme,
            magnitude=magnitude, reduced_motion=reduced_motion,
            accessible=accessible)
    elif key == "arena":
        sb = arena_card(
            data, tenant=tenant, day=day, theme=theme,
            magnitude=magnitude, reduced_motion=reduced_motion,
            accessible=accessible)
    else:
        from ..designux.motion_cards import MotionCardError
        raise MotionCardError(
            f"unknown motion card kind {kind!r}; have "
            f"festival_card/arena_moment_card")
    return packet_from_storyboard(sb, png_renderer=png_renderer)


def build_festival_card_packet(data: dict, **kw) -> dict[str, Any]:
    return build_motion_card_packet("festival_card", data, **kw)


def build_arena_moment_card_packet(data: dict,
                                   **kw) -> dict[str, Any]:
    return build_motion_card_packet("arena_moment_card", data, **kw)


# ── photo lane legs (fake gateway/adapter in tests) ─────────────

def deliver_motion_card_photo(
        packet: dict[str, Any], *, surface: str, chat: Any,
        gateway: Any = None, adapter: Any = None,
        platform: str = "", caption: str | None = None,
        buttons: Sequence[Sequence[tuple[str, str]]] | None = None,
        op_id: str = "", lane: CardPhotoLane | None = None,
        spool_dir: str | None = None) -> dict[str, Any]:
    """Poster PNG through the wave-52 card photo lane exactly
    as land/rich-list/tournament ride it: exactly-once claim,
    caption + packet buttons attached, SVG/text fallback named.
    The leg additionally carries the motion truth (command,
    reduced-motion, and on WhatsApp the honest WA label)."""
    leg = deliver_card_photo(
        packet, surface=surface, chat=chat, gateway=gateway,
        adapter=adapter, platform=platform, caption=caption,
        buttons=buttons, op_id=op_id, lane=lane,
        spool_dir=spool_dir)
    leg = {**leg, "command": packet.get("command"),
           "motion_kind": packet.get("kind"),
           "reduced_motion": bool(packet.get("reduced_motion"))}
    if leg.get("surface") == "whatsapp":
        leg["wa_leg_label"] = whatsapp_leg_label(packet)
        leg["live_edit"] = False
        leg["sticker_bytes_rendered"] = False
    return leg


def motion_card_media_head(
        packet: dict[str, Any] | None, *, surface: str,
        chat: str, op_id: str = "",
        lane: CardPhotoLane | None = None,
        spool_dir: str | None = None
        ) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Runtime reply-lane seam: the ``ActionableMessage`` media
    head for one motion-card reply (same contract as
    ``card_photo_media_head``), leg labelled with the motion
    truth.  ``packet`` rides the result as ``card_art``."""
    media, leg = card_photo_media_head(
        packet, surface=surface, chat=chat, op_id=op_id,
        lane=lane, spool_dir=spool_dir)
    if isinstance(packet, dict) and packet:
        leg = {**leg, "command": packet.get("command"),
               "motion_kind": packet.get("kind"),
               "reduced_motion": bool(
                   packet.get("reduced_motion"))}
        if leg.get("surface") == "whatsapp":
            leg["wa_leg_label"] = whatsapp_leg_label(packet)
            leg["live_edit"] = False
            leg["sticker_bytes_rendered"] = False
    return media, leg


def deliver_whatsapp_motion_card(
        packet: dict[str, Any], *, chat: Any,
        gateway: Any = None, adapter: Any = None,
        platform: str = "whatsapp", op_id: str = "",
        lane: CardPhotoLane | None = None,
        spool_dir: str | None = None) -> dict[str, Any]:
    """The whole WhatsApp leg in one call: poster photo lane +
    caption + buttons/list, sticker spec labelled spec-only,
    no live edit claimed.  No route = ``pending`` labelled."""
    leg = deliver_motion_card_photo(
        packet, surface="whatsapp", chat=chat, gateway=gateway,
        adapter=adapter, platform=platform, op_id=op_id,
        lane=lane, spool_dir=spool_dir)
    wa = (packet.get("legs") or {}).get("whatsapp") or {}
    return {**leg, "wa_kind": wa.get("kind"),
            "sticker": wa.get("sticker"),
            "gaps": list(wa.get("gaps") or [])}


# ── Telegram live-edit lane ─────────────────────────────────────

def telegram_live_edit_frames(
        packet: dict[str, Any]) -> list[dict[str, Any]]:
    """Cumulative frames for the TG lane (see
    ``_cumulative_frames``); reduced-motion packets carry the
    frames as data but the delivery leg never edits them."""
    tg = (packet.get("legs") or {}).get("telegram") or {}
    return [dict(f) for f in tg.get("frames") or []]


def _tg_button_rows(
        packet: dict[str, Any]
        ) -> list[list[tuple[str, str]]]:
    tg = (packet.get("legs") or {}).get("telegram") or {}
    rows = []
    for row in (tg.get("reply_markup") or {}).get(
            "inline_keyboard") or []:
        rows.append([(str(b.get("text") or ""),
                      str(b.get("callback_data") or ""))
                     for b in row or []])
    return [[pair for pair in row if pair[0] and pair[1]]
            for row in rows]


def deliver_telegram_live_edit(
        packet: dict[str, Any], transport: Any = None, *,
        route: str = "telegram-bot", chat_kind: str = "group",
        clock: Callable[[], float] | None = None,
        sleeper: Callable[[float], None] | None = None,
        pace_sleeper: Callable[[float], None] | None = None,
        buttons: Sequence[Sequence[tuple[str, str]]] | None = None
        ) -> dict[str, Any]:
    """Storyboard through the TG live-edit lane seam
    (``social.chat.live_edit.LiveEditSession``) against an
    injected transport only (fake legs in tests).

    No transport = ``pending`` labelled, nothing claimed sent.
    Reduced motion = exactly one complete static send, zero
    edits.  Otherwise frames are offered cumulative; with
    ``pace_sleeper`` they are paced by the scene schedule (the
    integrator runs that on a background lane — never the
    owner-interactive lane), without it the session coalesces
    to the route edit budget and the leg says so.  The
    terminal final is the complete storyboard + buttons,
    landed by final edit or the session's one fallback send.
    """
    frames = telegram_live_edit_frames(packet)
    final_text = str(packet.get("final_text")
                     or packet.get("text") or "")
    rows = ([list(row) for row in buttons] if buttons is not None
            else _tg_button_rows(packet))
    base = {"channel": "telegram", "surface": "telegram",
            "command": packet.get("command"),
            "motion_kind": packet.get("kind"),
            "fingerprint": packet.get("fingerprint"),
            "frames_offered": len(frames),
            "reduced_motion": bool(packet.get("reduced_motion")),
            "final_frame_is_complete": True,
            "buttons": rows}
    if transport is None:
        return {**base, "status": "pending",
                "kind": "live_edit_storyboard",
                "reason": "no live-edit transport injected; "
                          "storyboard packet ready, numbered "
                          "text works now, live proof owed"}
    if packet.get("reduced_motion"):
        try:
            message_id = transport.send(final_text, rows)
        except Exception as exc:  # noqa: BLE001 - labelled leg
            return {**base, "status": "failed",
                    "kind": "static_final_send",
                    "edits_attempted": 0,
                    "reason": f"{type(exc).__name__}: {exc}"}
        ok = bool(message_id)
        return {**base,
                "status": "sent" if ok else "failed",
                "kind": "static_final_send",
                "mode_used": "new_message",
                "edits_attempted": 0,
                "message_id": (str(message_id)
                               if message_id is not True else ""),
                "reason": ("reduced motion: one complete static "
                           "send, no live edits"
                           if ok else
                           "reduced-motion static send refused")}
    from ..social.chat.live_edit import LiveEditSession, capability_for
    session_kw: dict[str, Any] = {"chat_kind": chat_kind}
    if clock is not None:
        session_kw["clock"] = clock
    if sleeper is not None:
        session_kw["sleeper"] = sleeper
    session = LiveEditSession(
        transport, capability_for(route), **session_kw)
    session.start(frames[0]["text"] if frames else final_text)
    previous_ms = frames[0]["at_ms"] if frames else 0
    for frame in frames[1:]:
        if pace_sleeper is not None:
            wait_s = max(0, frame["at_ms"] - previous_ms) / 1000
            if wait_s:
                pace_sleeper(wait_s)
        previous_ms = frame["at_ms"]
        session.update(frame["text"])
    result = session.finish(final_text, buttons=rows)
    return {**base,
            "status": "sent" if result.ok else "failed",
            "kind": "live_edit_storyboard",
            "mode_used": result.mode_used,
            "message_id": result.message_id,
            "fallback_used": result.fallback_used,
            "edits_attempted": result.edits_attempted,
            "updates_coalesced": result.updates_coalesced,
            "updates_dropped_nonmonotonic":
                result.updates_dropped_nonmonotonic,
            "paced": pace_sleeper is not None,
            "error": result.error,
            "reason": ("live-edit storyboard landed; complete "
                       "final + inline buttons"
                       + ("" if pace_sleeper is not None else
                          "; frames offered unpaced, route "
                          "coalesced to its edit budget")
                       + "; live TG proof still owed"
                       if result.ok else
                       f"live-edit lane failed: {result.error}")}


def deliver_telegram_live_edit_adapter(
        packet: dict[str, Any], adapter: Any, chat: Any, *,
        route: str = "", chat_kind: str = "group",
        clock: Callable[[], float] | None = None,
        sleeper: Callable[[float], None] | None = None,
        pace_sleeper: Callable[[float], None] | None = None
        ) -> dict[str, Any]:
    """Same leg bound to a real adapter+chat through
    ``live_edit.adapter_transport`` (interim edits ride the
    adapter's ``queue_live_edit``, the final is the synchronous
    ``edit_message``).  Fake adapter in tests; no network here."""
    from ..social.chat.live_edit import adapter_transport
    transport = adapter_transport(adapter, chat)
    return deliver_telegram_live_edit(
        packet, transport,
        route=route or getattr(adapter, "name", "")
        or "telegram-bot",
        chat_kind=chat_kind, clock=clock, sleeper=sleeper,
        pace_sleeper=pace_sleeper)


# ── hub menu actions + result shape ─────────────────────────────

def festival_card_actions() -> list[dict[str, Any]]:
    """Hub menu actions under a festival card: refresh, the
    reduced-motion twin, and the arena moment sibling — every
    tap lands on a declared motion primary."""
    return [
        {"id": "motion_festival_refresh",
         "label": "↻ Refresh card", "command": "festival_card",
         "args": "", "handler": "command"},
        {"id": "motion_festival_static",
         "label": "🧘 Static version",
         "command": "festival_card", "args": "reduced",
         "handler": "command"},
        {"id": "motion_arena_moment",
         "label": "🏟 Arena moment",
         "command": "arena_moment_card", "args": "",
         "handler": "command"},
    ]


def arena_moment_card_actions() -> list[dict[str, Any]]:
    return [
        {"id": "motion_arena_refresh",
         "label": "↻ Refresh card",
         "command": "arena_moment_card", "args": "",
         "handler": "command"},
        {"id": "motion_arena_static",
         "label": "🧘 Static version",
         "command": "arena_moment_card", "args": "reduced",
         "handler": "command"},
        {"id": "motion_festival",
         "label": "🎪 Festival card",
         "command": "festival_card", "args": "",
         "handler": "command"},
    ]


def motion_card_reply_note(packet: dict[str, Any]) -> str:
    """The pre-send photo note in the exact shape the runtime
    ``_arena_card_photo`` seam rewrites with the lane's honest
    line once the media head is claimed (wave-52 pattern)."""
    return ("🖼 Card photo packet ready "
            f"({packet.get('raster_status')}); live photo send "
            "not yet probed — caption + buttons below work now.")


def motion_card_result(packet: dict[str, Any]) -> dict[str, Any]:
    """Department result shape for the integrator's hub route:
    packet rides as ``card_art`` so the runtime photo lane
    claims it exactly once per inbound message, caption/body
    and numbered storyboard ride the reply, WA truth labelled.
    Delivery legs are pending/fake-labelled — no transport is
    injected at the hub, nothing is claimed sent."""
    return {
        "ok": True, "kind": packet.get("kind"),
        "command": packet.get("command"),
        "moment": packet.get("moment"),
        "title": packet.get("title"),
        "theme": packet.get("theme"),
        "theme_display": packet.get("display"),
        "reduced_motion": bool(packet.get("reduced_motion")),
        "caption": packet.get("caption"),
        "plain_text": packet.get("plain_text"),
        "alt_text": packet.get("alt_text"),
        "image": packet.get("image"),
        "raster_status": packet.get("raster_status"),
        "card_art": packet,
        "wa_leg_label": whatsapp_leg_label(packet),
        "reply_note": motion_card_reply_note(packet),
        "delivery": [
            {"channel": channel, "status": "pending",
             "reason": "no transport injected at the hub; "
                       "surface send lane carries the packet, "
                       "live proof owed"}
            for channel in ("whatsapp", "telegram", "numbered")],
        "live_proof": packet.get("live_proof"),
    }
