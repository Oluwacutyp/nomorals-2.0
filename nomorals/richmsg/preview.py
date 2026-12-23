"""Preview renderer: text + HTML-ish preview strings. Pure, escaped."""
from __future__ import annotations

from .creative import escape


def _headline_amount_note(spec):
    meta, fields = spec.get("meta") or {}, spec["fields"]
    design = meta.get("design") or {}
    amount = meta.get("amount_display", "")
    note = (fields.get("noteMessage") or {}).get("conversation") or fields.get("message") or ""
    if not note and isinstance(fields.get("body"), dict):
        note = fields["body"].get("text", "")
    return design.get("headline", ""), amount, note or "", design


def render_text_preview(spec: dict, width: int = 44) -> str:
    headline, amount, note, design = _headline_amount_note(spec)
    guard = (spec.get("meta") or {}).get("guard") or {}
    lines = []
    if guard.get("label"):
        lines.append(f"!! {guard['label']} !!")
    if headline:
        lines.append(headline)
    lines.append(f"[{spec['kind']}] {amount}".strip())
    if note:
        lines.append(note)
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
    return (
        f'<section class="richmsg-card" data-kind="{escape(spec["kind"])}" '
        f'style="background:{pal["bg"]};color:{pal["text"]};font-family:{escape(typo["family"])};'
        f'text-align:{layout["align"]};border-radius:{layout["radius_px"]}px;'
        f'padding:{layout["padding_px"]}px;position:relative;overflow:hidden">'
        f"{label_html}{watermark}"
        f'<h2>{escape(headline)}</h2>'
        f'<div class="amount" style="color:{pal["accent"]};font-weight:{typo["amount_weight"]};'
        f'font-size:{typo["amount_scale"]}rem">{escape(amount)}</div>'
        f'<p>{escape(note)}</p></section>')
