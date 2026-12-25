"""Sticker query composition (wave 103).

One organ over the sticker rungs — photo -> 512x512 WebP
(``image_to_sticker`` shape in social.chat.media_convert,
Pillow local) and words -> deterministic SVG spec
(community.media_tools.make_sticker) — composed the way
waves 83-102 composed the other parity departments:
``make`` (photo -> WebP bytes, fit contain/cover, size),
``text`` (words + optional emoji -> SVG spec, palette
deterministic from the words, bg/fg override validated),
paged ``palettes`` catalogue, no-network ``status``/
``home``, honest ``bad_input`` (no photo, empty words,
bad hex/fit/size/paging — before any work) vs
``unavailable`` (Pillow absent, named, never a fake
sticker), provenance preserved, plain-words rendering
for TG/WA parity.
"""
from __future__ import annotations

import re

STICKER_QUERY_ACTIONS = ("make", "text", "palettes",
                         "status", "home")
_FITS = ("contain", "cover")
_HEX = re.compile(r"#[0-9A-Fa-f]{6}")
_SOURCE = ("Pillow image_to_sticker + media_tools SVG spec "
           "(local, no key, no network)")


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


def _palette_rows():
    from nomorals.community.media_tools import _STICKER_PALETTE
    return [{"index": i, "bg": bg, "fg": fg}
            for i, (bg, fg) in enumerate(_STICKER_PALETTE)]


def sticker_query(action="make", *, image=None, text="",
                  emoji="", bg="", fg="", fit="contain",
                  size=512, limit=20, offset=0,
                  make_fn=None):
    """Compose the sticker rungs. ``make_fn`` injectable
    for tests (callable(bytes, fit=..., size=...) -> WebP
    bytes)."""
    action = str(action or "").strip().lower()
    if action not in STICKER_QUERY_ACTIONS:
        return _err(f"unknown action {action!r} — one of "
                    f"{', '.join(STICKER_QUERY_ACTIONS)}")
    try:
        limit = _int("limit", limit)
        offset = _int("offset", offset)
        size = _int("size", size)
    except ValueError as exc:
        return _err(str(exc))
    if limit < 1 or offset < 0:
        return _err("limit must be >= 1 and offset >= 0")
    if not 64 <= size <= 1024:
        return _err("size must be 64..1024 (512 is the "
                    "Telegram/WhatsApp sticker canvas)")

    if action in ("status", "home"):
        return {"ok": True, "action": action,
                "actions": list(STICKER_QUERY_ACTIONS),
                "fits": list(_FITS), "size": 512,
                "palettes": len(_palette_rows()),
                "source": _SOURCE}
    if action == "palettes":
        page, meta = _page(_palette_rows(), limit, offset)
        return {"ok": True, "action": action,
                "palettes": page, **meta, "source": _SOURCE}

    if action == "text":
        words = str(text or "").strip()
        if not words:
            return _err("give me the sticker words")
        if len(words) > 80:
            return _err("sticker words cap at 80 characters "
                        "— stickers are glanced at")
        bg = str(bg or "").strip()
        fg = str(fg or "").strip()
        for name, value in (("bg", bg), ("fg", fg)):
            if value and not _HEX.fullmatch(value):
                return _err(f"{name} must be #RRGGBB, "
                            f"got {value!r}")
        from nomorals.community.media_tools import (
            make_sticker, render_sticker_svg)
        spec = make_sticker(words, str(emoji or "").strip())
        use_bg, use_fg = bg or spec.bg, fg or spec.fg
        svg = render_sticker_svg(words, spec.emoji,
                                 use_bg, use_fg)
        return {"ok": True, "action": action, "id": spec.id,
                "text": words, "emoji": spec.emoji,
                "bg": use_bg, "fg": use_fg, "svg": svg,
                "size": 512, "source": _SOURCE}

    fit = str(fit or "contain").strip().lower()
    if fit not in _FITS:
        return _err(f"unknown fit {fit!r} — one of "
                    f"{', '.join(_FITS)}")
    if not image:
        return _err("send a photo: the image the sticker "
                    "is made from")
    if make_fn is None:
        make_fn = _render
    try:
        webp = make_fn(bytes(image), fit=fit, size=size)
    except Exception as exc:  # noqa: BLE001 - rung failure is data
        msg = str(exc)
        if "Pillow" in msg or "PIL" in msg:
            return _err(msg, kind="unavailable")
        return _err(msg or "couldn't make that sticker")
    return {"ok": True, "action": action, "fit": fit,
            "size": size, "webp": bytes(webp),
            "bytes": len(webp), "source": _SOURCE}


def _render(data, *, fit, size):
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError(
            "sticker making needs Pillow "
            "(pip install Pillow) — local, no key") from exc
    import io
    try:
        img = Image.open(io.BytesIO(data)).convert("RGBA")
    except Exception as exc:  # noqa: BLE001
        raise ValueError(
            "I couldn't read that file as an image") from exc
    if fit == "cover":
        scale = max(size / img.width, size / img.height)
        img = img.resize(
            (max(size, round(img.width * scale)),
             max(size, round(img.height * scale))),
            Image.LANCZOS)
        left = (img.width - size) // 2
        top = (img.height - size) // 2
        img = img.crop((left, top, left + size, top + size))
        canvas = img
    else:
        img.thumbnail((size, size), Image.LANCZOS)
        canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        canvas.paste(img, ((size - img.width) // 2,
                           (size - img.height) // 2), img)
    buf = io.BytesIO()
    canvas.save(buf, "WEBP", lossless=True)
    return buf.getvalue()


def format_sticker_query(out):
    """Plain-words rendering, same on TG and WA."""
    if not out.get("ok"):
        return str(out.get("error") or "couldn't make that")
    action = out.get("action")
    if action == "palettes":
        lines = [f"{r['index']}: {r['bg']} on {r['fg']}"
                 for r in out.get("palettes", [])]
        if out.get("has_more"):
            lines.append(f"… {out['total'] - out['count']} "
                         f"more palettes")
        return "\n".join(lines)
    if action == "text":
        return (f"{out.get('emoji', '')} {out.get('text', '')}\n"
                f"({out.get('bg')}/{out.get('fg')}, "
                f"{out.get('source')})").strip()
    if action == "make":
        return (f"Sticker {out.get('size')}x{out.get('size')} "
                f"{out.get('fit')} ({out.get('source')})")
    return (f"Sticker: {', '.join(out.get('actions', []))} — "
            f"{out.get('source', '')}")
