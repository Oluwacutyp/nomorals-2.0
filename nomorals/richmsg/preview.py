"""Preview renderer: text + HTML-ish preview strings. Pure, escaped."""
from __future__ import annotations

from .core import RichMsgError
from .creative import escape


def _check_spec(spec):
    if not isinstance(spec, dict) or not isinstance(spec.get("kind"), str) \
            or not isinstance(spec.get("fields"), dict):
        raise RichMsgError("spec must be a richmsg spec object")
    if spec.get("meta") is not None and not isinstance(spec["meta"], dict):
        raise RichMsgError("spec.meta must be an object")


def _headline_amount_note(spec):
    meta, fields = spec.get("meta") or {}, spec["fields"]
    design = meta.get("design") or {}
    amount = meta.get("amount_display", "")
    note = (fields.get("noteMessage") or {}).get("conversation") or fields.get("message") or ""
    if not note and isinstance(fields.get("body"), dict):
        note = fields["body"].get("text", "")
    if meta.get("occasion") and meta.get("body"):
        note = meta["body"]  # occasion body, not the raw builder body (no headline dup)
    return design.get("headline", ""), amount, note or "", design


def render_text_preview(spec: dict, width: int = 44) -> str:
    _check_spec(spec)
    if isinstance(width, bool) or not isinstance(width, int) or width < 20:
        raise RichMsgError("width must be an int >= 20")
    headline, amount, note, design = _headline_amount_note(spec)
    guard = (spec.get("meta") or {}).get("guard") or {}
    lines = []
    if guard.get("label"):
        lines.append(f"!! {guard['label']} !!")
    if headline:
        lines.append(headline)
    meta = spec.get("meta") or {}
    if meta.get("occasion_label"):
        lines.append(f"({meta['occasion_label']})")
    lines.append(f"[{spec['kind']}] {amount}".strip())
    if note:
        lines.extend(note.splitlines())
    lines.extend(meta.get("display_lines") or [])
    cta = meta.get("cta") or []
    if cta:
        lines.append(" | ".join(f"[{c['text']}]" for c in cta))
    if design:
        lines.append(f"theme={design['palette_name']}/{design['typography_name']}/{design['layout_name']} "
                     f"motif={design['motif']} anim={design['animation']['kind']}")
    if guard.get("watermark"):
        lines.append(f"~ watermark: {guard['watermark']} ~")
    inner = max(len(l) for l in lines) if lines else width
    w = min(max(inner, 20), width)
    bar = "+" + "-" * (w + 2) + "+"
    body = [f"| {l[:w]:<{w}} |" for l in lines]
    return "\n".join([bar, *body, bar])


def render_html_preview(spec: dict) -> str:
    _check_spec(spec)
    headline, amount, note, design = _headline_amount_note(spec)
    guard = (spec.get("meta") or {}).get("guard") or {}
    pal = design.get("palette") or {"bg": "#111", "surface": "#222", "accent": "#E8B84B",
                                    "text": "#FFF", "muted": "#AAA"}
    typo = design.get("typography") or {"family": "system-ui", "amount_weight": 800, "amount_scale": 2.4}
    layout = design.get("layout") or {"align": "center", "radius_px": 24, "padding_px": 28}
    label_html = (f'<div class="label" role="note">{escape(guard["label"])}</div>'
                  if guard.get("label") else "")
    watermark = (f'<div class="watermark" aria-hidden="true">{escape(guard["watermark"])}</div>'
                 if guard.get("watermark") else "")
    meta = spec.get("meta") or {}
    angle = design.get("gradient_angle_deg", 135)
    items_html = ""
    if meta.get("display_lines"):
        items_html = ('<ul class="items">' + "".join(
            f"<li>{escape(line)}</li>" for line in meta["display_lines"]) + "</ul>")
    cta_html = ""
    if meta.get("cta"):
        cta_html = ('<div class="cta">' + "".join(
            f'<button type="button" data-id="{escape(c["id"])}">{escape(c["text"])}</button>'
            for c in meta["cta"]) + "</div>")
    motif = design.get("motif", "none")
    anim = (design.get("animation") or {}).get("kind", "none")
    return (
        f'<section class="richmsg-card" data-kind="{escape(spec["kind"])}" '
        f'data-occasion="{escape(meta.get("occasion", ""))}" data-motif="{escape(motif)}" '
        f'data-animation="{escape(anim)}" '
        f'style="background:linear-gradient({angle}deg,{pal["bg"]},{pal["surface"]});'
        f'color:{pal["text"]};font-family:{escape(typo["family"])};'
        f'text-align:{layout["align"]};border-radius:{layout["radius_px"]}px;'
        f'padding:{layout["padding_px"]}px;position:relative;overflow:hidden">'
        f"{label_html}{watermark}"
        f'<h2>{escape(headline)}</h2>'
        f'<div class="amount" style="color:{pal["accent"]};font-weight:{typo["amount_weight"]};'
        f'font-size:{typo["amount_scale"]}rem">{escape(amount)}</div>'
        f'<p>{escape(note)}</p>{items_html}{cta_html}</section>')
