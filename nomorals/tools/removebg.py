"""Removebg query composition (wave 104).

One organ over the background-removal ladder
(media.imggen.bgremove: rembg model rung where
provisioned, then sam/grabcut/flood/box classical
rungs) composed the way waves 83-103 composed the
other parity departments: ``remove`` (photo ->
transparent PNG bytes, tier/margin/feather validated,
rung + coverage provenance preserved), paged
``tiers`` catalogue, no-network ``status``/``home``
naming the ladder, honest ``bad_input`` (no photo,
unknown tier, bad margin/feather/paging — before any
work) vs ``unavailable`` (Pillow/rembg rung absent,
named, never a fake cutout), plain-words rendering
for TG/WA parity.
"""
from __future__ import annotations

REMOVEBG_QUERY_ACTIONS = ("remove", "tiers",
                          "status", "home")
_TIERS = ("auto", "rembg", "sam", "grabcut",
          "flood", "box")
_SOURCE = ("bgremove ladder rembg>sam>grabcut>flood>box "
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


def _tier_rows():
    notes = {
        "auto": "best rung this machine can run",
        "rembg": "rembg model where provisioned",
        "sam": "segment-anything rung",
        "grabcut": "classical GrabCut mask",
        "flood": "border flood-fill mask",
        "box": "inset-box mask, always available",
    }
    return [{"tier": t, "note": notes[t]} for t in _TIERS]


def removebg_query(action="remove", *, image=None,
                   tier="auto", margin=0.06, feather=2,
                   limit=20, offset=0, remove_fn=None):
    """Compose the removebg ladder. ``remove_fn``
    injectable for tests (callable(bytes, tier=...,
    margin=..., feather=...) -> (png, rung, detail,
    coverage) or png bytes)."""
    action = str(action or "").strip().lower()
    if action not in REMOVEBG_QUERY_ACTIONS:
        return _err(f"unknown action {action!r} — one of "
                    f"{', '.join(REMOVEBG_QUERY_ACTIONS)}")
    try:
        limit = _int("limit", limit)
        offset = _int("offset", offset)
        feather = _int("feather", feather)
    except ValueError as exc:
        return _err(str(exc))
    if limit < 1 or offset < 0:
        return _err("limit must be >= 1 and offset >= 0")
    if not 0 <= feather <= 16:
        return _err("feather must be 0..16")
    if isinstance(margin, bool):
        return _err("margin must be a number 0..0.4")
    try:
        margin = float(margin)
    except (TypeError, ValueError):
        return _err("margin must be a number 0..0.4")
    if not 0.0 <= margin <= 0.4:
        return _err("margin must be 0..0.4")
    tier = str(tier or "auto").strip().lower()
    if tier not in _TIERS:
        return _err(f"unknown tier {tier!r} — one of "
                    f"{', '.join(_TIERS)}")

    if action in ("status", "home"):
        return {"ok": True, "action": action,
                "actions": list(REMOVEBG_QUERY_ACTIONS),
                "tiers": list(_TIERS), "source": _SOURCE}
    if action == "tiers":
        page, meta = _page(_tier_rows(), limit, offset)
        return {"ok": True, "action": action,
                "tiers": page, **meta, "source": _SOURCE}

    if not image:
        return _err("send a photo: the image whose "
                    "background comes off")
    if remove_fn is None:
        remove_fn = _render
    try:
        result = remove_fn(bytes(image), tier=tier,
                           margin=margin, feather=feather)
    except Exception as exc:  # noqa: BLE001 - rung failure is data
        msg = str(exc)
        low = msg.lower()
        if "pillow" in low or "rembg" in low or "pil" in low:
            return _err(msg, kind="unavailable")
        return _err(msg or "couldn't remove that background")
    if isinstance(result, (bytes, bytearray)):
        png, rung, detail, coverage = bytes(result), tier, "", None
    else:
        png, rung, detail, coverage = result
        png = bytes(png)
    return {"ok": True, "action": action, "tier": tier,
            "rung": rung, "detail": detail,
            "coverage": coverage, "png": png,
            "bytes": len(png), "source": _SOURCE}


def _render(data, *, tier, margin, feather):
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError(
            "background removal needs Pillow "
            "(pip install Pillow) — local, no key") from exc
    import io
    try:
        img = Image.open(io.BytesIO(data)).convert("RGBA")
    except Exception as exc:  # noqa: BLE001
        raise ValueError(
            "I couldn't read that file as an image") from exc
    from nomorals.media.imggen.bgremove import remove_background
    res = remove_background(img, tier=tier, margin=margin,
                            feather=feather)
    buf = io.BytesIO()
    res.image.save(buf, "PNG")
    return (buf.getvalue(), res.rung, res.detail,
            round(res.coverage, 4))


def format_removebg_query(out):
    """Plain-words rendering, same on TG and WA."""
    if not out.get("ok"):
        return str(out.get("error") or "couldn't cut that out")
    action = out.get("action")
    if action == "tiers":
        lines = [f"{r['tier']}: {r['note']}"
                 for r in out.get("tiers", [])]
        if out.get("has_more"):
            lines.append(f"… {out['total'] - out['count']} "
                         f"more tiers")
        return "\n".join(lines)
    if action == "remove":
        return (f"Cutout via {out.get('rung')} "
                f"({out.get('source')})")
    return (f"Removebg: {', '.join(out.get('actions', []))} — "
            f"{out.get('source', '')}")
