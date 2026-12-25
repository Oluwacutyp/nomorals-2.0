"""Meme query composition (wave 102).

One organ over the media-edit rung (``op_meme`` in
media_edit.images — Pillow, local, no key, no network) —
composed the way waves 83-101 composed the other parity
departments: ``make`` (photo + top/bottom captions ->
PNG bytes), ``caption`` (plain-words ``top | bottom``
parsed and validated before any work), paged ``styles``
catalogue of caption presets the rung can really render
(placement + colour), no-network ``status``/``home``,
honest ``bad_input`` (no photo, both captions empty,
unknown style/colour, bad paging — all named before any
work) vs ``unavailable`` (Pillow absent, named, never a
fake image), provenance preserved (rendered locally,
style/placement/colour named), and plain-words rendering
for TG/WA parity.
"""
from __future__ import annotations

MEME_QUERY_ACTIONS = ("make", "caption", "styles",
                      "status", "home")
_STYLES = (
    ("classic", "top-bottom", "white"),
    ("classic-yellow", "top-bottom", "yellow"),
    ("top-only", "top", "white"),
    ("bottom-only", "bottom", "white"),
    ("bottom-yellow", "bottom", "yellow"),
    ("alert", "top-bottom", "red"),
    ("alert-bottom", "bottom", "red"),
    ("mono", "top-bottom", "black"),
)
_COLORS = ("white", "yellow", "red", "black", "cyan",
           "magenta", "orange", "lime")
_SOURCE = "Pillow op_meme via media_edit.images " \
          "(local, no key, no network)"


def _err(message, kind="bad_input"):
    return {"ok": False, "error": message,
            "error_kind": kind}


def _int(name, value):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be an integer, "
                         f"got {value!r}")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be an integer") from None


def _page(rows, limit, offset):
    total = len(rows)
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": total,
                  "has_more": offset + len(page) < total,
                  "limit": limit, "offset": offset}


def _style_rows():
    return [{"style": name, "placement": placement,
             "color": color}
            for name, placement, color in _STYLES]


def meme_query(action="make", *, image=None, top="",
               bottom="", caption="", style="classic",
               color="", limit=20, offset=0, make_fn=None):
    """Compose the meme rung. ``make_fn`` injectable for
    tests (callable(bytes, top=..., bottom=...,
    color=...) -> PNG bytes)."""
    action = str(action or "").strip().lower()
    if action not in MEME_QUERY_ACTIONS:
        return _err(f"unknown action {action!r} — one of "
                    f"{', '.join(MEME_QUERY_ACTIONS)}")
    try:
        limit = _int("limit", limit)
        offset = _int("offset", offset)
    except ValueError as exc:
        return _err(str(exc))
    if limit < 1 or offset < 0:
        return _err("limit must be >= 1 and offset >= 0")

    if action in ("status", "home"):
        return {"ok": True, "action": action,
                "actions": list(MEME_QUERY_ACTIONS),
                "styles": [r["style"] for r in _style_rows()],
                "colors": list(_COLORS), "source": _SOURCE}
    if action == "styles":
        page, meta = _page(_style_rows(), limit, offset)
        return {"ok": True, "action": action,
                "styles": page, **meta, "source": _SOURCE}

    top = str(top or "").strip()
    bottom = str(bottom or "").strip()
    if caption and not (top or bottom):
        text = str(caption).strip()
        if "|" in text:
            top, _, bottom = (part.strip() for part in
                              text.partition("|"))
        else:
            bottom = text
    style = str(style or "classic").strip().lower()
    preset = next((r for r in _style_rows()
                   if r["style"] == style), None)
    if preset is None:
        return _err(f"unknown style {style!r} — one of "
                    f"{', '.join(r['style'] for r in _style_rows())}")
    color = str(color or "").strip().lower() or preset["color"]
    if color not in _COLORS:
        return _err(f"unknown colour {color!r} — one of "
                    f"{', '.join(_COLORS)}")
    placement = preset["placement"]
    if placement == "top":
        bottom = ""
    elif placement == "bottom":
        top, bottom = "", top or bottom
    if not (top or bottom):
        return _err("give me caption words: top | bottom "
                    "(either side can be empty, not both)")
    parsed = {"ok": True, "action": action, "top": top,
              "bottom": bottom, "style": style,
              "placement": placement, "color": color,
              "source": _SOURCE}
    if action == "caption":
        return parsed

    if not image:
        return _err("send a photo: the image the caption "
                    "goes on")
    if make_fn is None:
        make_fn = _render
    try:
        png = make_fn(bytes(image), top=top, bottom=bottom,
                      color=color)
    except Exception as exc:  # noqa: BLE001 - rung failure is data
        msg = str(exc)
        if "Pillow" in msg or "PIL" in msg:
            return _err(msg, kind="unavailable")
        return _err(msg or "couldn't make that meme")
    return {**parsed, "png": bytes(png),
            "bytes": len(png)}


def _render(data, *, top, bottom, color):
    try:
        from nomorals.media_edit.images import (load_image,
                                               op_meme)
    except ImportError as exc:
        raise RuntimeError(
            "meme rendering needs Pillow "
            "(pip install Pillow) — local, no key") from exc
    import io
    img = op_meme(load_image(data), top=top, bottom=bottom,
                  color=color)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG")
    return buf.getvalue()


def format_meme_query(out):
    """Plain-words rendering, same on TG and WA."""
    if not out.get("ok"):
        return str(out.get("error") or "couldn't make that")
    action = out.get("action")
    if action == "styles":
        lines = [f"{r['style']} — {r['placement']}, "
                 f"{r['color']}" for r in out.get("styles", [])]
        if out.get("has_more"):
            lines.append(f"… {out['total'] - out['count']} "
                         f"more styles")
        return "\n".join(lines)
    if action in ("make", "caption"):
        words = " | ".join(w for w in (out.get("top"),
                                       out.get("bottom")) if w)
        return (f"{words}\n({out.get('style')}, "
                f"{out.get('color')}, {out.get('source')})")
    return (f"Meme: {', '.join(out.get('actions', []))} — "
            f"{out.get('source', '')}")
