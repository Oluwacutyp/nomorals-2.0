"""QR query composition (wave 98).

One organ over the maker rungs (``make_qr_png`` /
``read_qr_codes`` in social.chat.makers) — composed the way
waves 83-97 composed the other parity departments: ``make``
(text/link -> PNG bytes), ``decode`` (image bytes -> codes,
paged), ``payload`` builders for the structured kinds phones
actually scan (wifi/vcard/email/sms/tel/geo/url/text, with
the escaping each format demands), a paged ``types``
catalogue, no-network ``status``/``home``, honest
``bad_input`` (empty text, unknown kind, missing fields, bad
paging — all before any work) vs ``unavailable`` (the
qrcode/pyzbar rung absent on this box, named, never a fake
PNG or a guessed decode), provenance named (generated /
decoded locally), and plain-words rendering for TG/WA
parity.
"""
from __future__ import annotations

QR_QUERY_ACTIONS = ("make", "decode", "payload", "types",
                    "status", "home")
_SOURCE = "generated/decoded locally — no network, no key"

#: kind -> (required fields, one-line description)
_KINDS = {
    "text": (("text",), "plain text"),
    "url": (("url",), "web link"),
    "wifi": (("ssid",), "Wi-Fi join (ssid, password, "
             "security WPA/WEP/nopass, hidden)"),
    "vcard": (("name",), "contact card (name, phone, email, "
              "org, url)"),
    "email": (("to",), "email draft (to, subject, body)"),
    "sms": (("number",), "text message (number, body)"),
    "tel": (("number",), "phone call"),
    "geo": (("lat", "lon"), "map point (lat, lon, label)"),
}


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


def _esc(value, chars="\\;,:\""):
    out = str(value or "")
    for ch in chars:
        out = out.replace(ch, "\\" + ch)
    return out


def build_payload(kind, fields):
    """Structured QR payload string; ValueError on bad input."""
    kind = str(kind or "text").strip().lower()
    if kind not in _KINDS:
        raise ValueError(f"unknown kind {kind!r}; kinds are "
                         + ", ".join(sorted(_KINDS)))
    f = {k: str(v).strip() for k, v in (fields or {}).items()
         if v is not None and str(v).strip()}
    for req in _KINDS[kind][0]:
        if not f.get(req):
            raise ValueError(f"{kind} payload needs {req}")
    if kind == "text":
        return f["text"]
    if kind == "url":
        url = f["url"]
        if "://" not in url:
            url = "https://" + url
        return url
    if kind == "wifi":
        sec = f.get("security", "WPA").upper()
        if sec not in ("WPA", "WEP", "NOPASS"):
            raise ValueError("security must be WPA, WEP or "
                             "nopass")
        parts = [f"T:{sec}", f"S:{_esc(f['ssid'])}"]
        if sec != "NOPASS":
            if not f.get("password"):
                raise ValueError("wifi payload needs password "
                                 "(or security=nopass)")
            parts.append(f"P:{_esc(f['password'])}")
        if f.get("hidden", "").lower() in ("1", "true", "yes"):
            parts.append("H:true")
        return "WIFI:" + ";".join(parts) + ";;"
    if kind == "vcard":
        lines = ["BEGIN:VCARD", "VERSION:3.0",
                 f"FN:{_esc(f['name'], chr(92) + ';,' )}"]
        if f.get("phone"):
            lines.append(f"TEL:{f['phone']}")
        if f.get("email"):
            lines.append(f"EMAIL:{f['email']}")
        if f.get("org"):
            lines.append(f"ORG:{_esc(f['org'], chr(92) + ';,')}")
        if f.get("url"):
            lines.append(f"URL:{f['url']}")
        lines.append("END:VCARD")
        return "\n".join(lines)
    if kind == "email":
        from urllib.parse import quote
        qs = "&".join(f"{k}={quote(f[k])}"
                      for k in ("subject", "body") if f.get(k))
        return f"mailto:{f['to']}" + (f"?{qs}" if qs else "")
    if kind == "sms":
        return f"SMSTO:{f['number']}:{f.get('body', '')}"
    if kind == "tel":
        return f"tel:{f['number']}"
    lat, lon = float(f["lat"]), float(f["lon"])
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("lat -90..90, lon -180..180")
    out = f"geo:{lat},{lon}"
    if f.get("label"):
        from urllib.parse import quote
        out += f"?q={quote(f['label'])}"
    return out


def qr_query(action="make", *, text="", kind="text",
             fields=None, image=None, limit=20, offset=0,
             make_fn=None, read_fn=None):
    """QR composition; see module docstring.

    ``make`` returns PNG ``bytes`` in ``png`` (the endpoint
    serves them; plain-words callers get the payload text);
    ``decode`` pages the codes found in ``image`` bytes.
    ``make_fn``/``read_fn`` are the maker seams for tests.
    """
    act = (action or "make").strip().lower()
    act = {"create": "make", "scan": "decode",
           "read": "decode", "list": "types"}.get(act, act)
    if act not in QR_QUERY_ACTIONS:
        return _err(f"unknown action {action!r}; actions are "
                    + ", ".join(QR_QUERY_ACTIONS))
    try:
        limit, offset = _int("limit", limit), _int("offset", offset)
    except ValueError as exc:
        return _err(str(exc))
    if limit < 1 or offset < 0:
        return _err("limit >= 1, offset >= 0")
    limit = min(limit, 100)
    if act in ("status", "home"):
        return {"ok": True, "action": act,
                "actions": list(QR_QUERY_ACTIONS),
                "kinds": sorted(_KINDS), "source": _SOURCE,
                "text": ("▦ QR make/decode/payload/types — "
                         + _SOURCE + ". Kinds: "
                         + ", ".join(sorted(_KINDS)))}
    if act == "types":
        rows = [{"kind": k, "required": list(v[0]),
                 "about": v[1]}
                for k, v in sorted(_KINDS.items())]
        page = rows[offset:offset + limit]
        return {"ok": True, "action": act, "types": page,
                "count": len(page), "total": len(rows),
                "has_more": offset + limit < len(rows),
                "source": _SOURCE,
                "text": format_qr_query(
                    {"action": act, "types": page,
                     "total": len(rows),
                     "has_more": offset + limit < len(rows)})}
    if act == "decode":
        if not image:
            return _err("decode needs image bytes")
        fn = read_fn
        if fn is None:
            from nomorals.social.chat.makers import \
                read_qr_codes as fn
        try:
            codes = fn(bytes(image))
        except Exception as exc:  # noqa: BLE001 - rung absent
            return _err(str(exc)[:400], "unavailable")
        page = codes[offset:offset + limit]
        return {"ok": True, "action": act, "codes": page,
                "count": len(page), "total": len(codes),
                "has_more": offset + limit < len(codes),
                "source": _SOURCE,
                "text": format_qr_query(
                    {"action": act, "codes": page,
                     "total": len(codes),
                     "has_more": offset + limit < len(codes)})}
    # make / payload share payload construction
    merged = dict(fields or {})
    if text and "text" not in merged and "url" not in merged:
        merged["text" if kind == "text" else "url"] = text
    try:
        payload = build_payload(kind, merged)
    except (ValueError, TypeError) as exc:
        return _err(str(exc))
    if act == "payload":
        return {"ok": True, "action": act, "kind": kind,
                "payload": payload, "source": _SOURCE,
                "text": f"▦ {kind} payload: {payload}"}
    fn = make_fn
    if fn is None:
        from nomorals.social.chat.makers import make_qr_png as fn
    try:
        png = fn(payload)
    except Exception as exc:  # noqa: BLE001 - rung absent
        return _err(str(exc)[:400], "unavailable")
    return {"ok": True, "action": act, "kind": kind,
            "payload": payload, "png": png,
            "bytes": len(png), "source": _SOURCE,
            "text": f"▦ QR ready ({len(png)} bytes) for: "
                    f"{payload[:120]}"}


def format_qr_query(out):
    """Plain-words rendering (TG/WA parity, no markup)."""
    if not out.get("ok", True):
        return out.get("error", "")
    act = out.get("action")
    if act == "types":
        lines = [f"▦ QR kinds ({out['total']})"]
        lines += [f"• {r['kind']} — {r['about']}"
                  for r in out["types"]]
        if out.get("has_more"):
            lines.append("… more kinds — ask for the next page")
        return "\n".join(lines)
    if act == "decode":
        if not out["codes"]:
            return "▦ No QR code found in that image."
        lines = [f"▦ {out['total']} code(s) found"]
        lines += [f"• [{c['type']}] {c['data']}"
                  for c in out["codes"]]
        if out.get("has_more"):
            lines.append("… more codes — ask for the next page")
        return "\n".join(lines)
    return out.get("text", "")
