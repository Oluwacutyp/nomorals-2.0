"""OCR query composition (wave 101).

One organ over the maker rung (``ocr_image`` in
social.chat.makers — tesseract via vision.native, local, no
key, no network) — composed the way waves 83-100 composed
the other parity departments: ``read`` (full transcription),
paged ``lines`` / ``words`` over the transcription so long
documents page without repeat/skip, paged ``languages``
catalogue of common tesseract codes, no-network
``status``/``home``, honest ``bad_input`` (empty image,
malformed language code, bad paging, undecodable image —
all named before/without guessing) vs ``unavailable``
(tesseract binary absent, install hint named, never a fake
transcription or a fake 'no text found'), provenance
preserved (method + language + mean confidence), and
plain-words rendering for TG/WA parity.  Empty text from a
readable image is an honest named outcome (``empty``), not
an error.
"""
from __future__ import annotations

import re

OCR_QUERY_ACTIONS = ("read", "lines", "words", "languages",
                     "status", "home")
_LANGUAGES = (
    ("eng", "English"), ("yor", "Yoruba"), ("hau", "Hausa"),
    ("ibo", "Igbo"), ("ara", "Arabic"), ("fra", "French"),
    ("spa", "Spanish"), ("por", "Portuguese"),
    ("deu", "German"), ("ita", "Italian"), ("nld", "Dutch"),
    ("rus", "Russian"), ("hin", "Hindi"), ("urd", "Urdu"),
    ("chi_sim", "Chinese (simplified)"),
    ("chi_tra", "Chinese (traditional)"), ("jpn", "Japanese"),
    ("kor", "Korean"), ("swa", "Swahili"), ("amh", "Amharic"),
)
_LANG_RE = re.compile(r"^[a-z]{3}(_[a-z]+)?(\+[a-z]{3}(_[a-z]+)?)*$")
_SOURCE = "tesseract via vision.native (local, no key, " \
          "no network); language data files gate extra codes"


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


def ocr_query(action="read", *, image=None, language="eng",
              limit=20, offset=0, ocr_fn=None):
    """Compose the OCR rung. ``ocr_fn`` injectable for tests
    (callable(bytes, language=...) -> maker dict, raising
    MakerError-shaped failures)."""
    action = str(action or "").strip().lower()
    if action not in OCR_QUERY_ACTIONS:
        return _err(f"unknown action {action!r} — one of "
                    f"{', '.join(OCR_QUERY_ACTIONS)}")
    try:
        limit = _int("limit", limit)
        offset = _int("offset", offset)
    except ValueError as exc:
        return _err(str(exc))
    if limit < 1 or offset < 0:
        return _err("limit must be >= 1 and offset >= 0")
    lang = str(language or "eng").strip().lower() or "eng"
    if not _LANG_RE.match(lang):
        return _err(f"{language!r} isn't a tesseract language "
                    f"code — e.g. eng, yor, fra, eng+yor")

    if action in ("status", "home"):
        return {"ok": True, "action": action,
                "actions": list(OCR_QUERY_ACTIONS),
                "languages": [code for code, _ in _LANGUAGES],
                "source": _SOURCE}
    if action == "languages":
        rows = [{"code": code, "name": name}
                for code, name in _LANGUAGES]
        page, meta = _page(rows, limit, offset)
        return {"ok": True, "action": action,
                "languages": page, **meta, "source": _SOURCE}

    if not image:
        return _err("send an image: the photo whose text "
                    "I should read")
    if ocr_fn is None:
        from nomorals.social.chat.makers import ocr_image
        ocr_fn = ocr_image
    try:
        out = ocr_fn(bytes(image), language=lang)
    except Exception as exc:  # noqa: BLE001 - rung failure is data
        msg = str(exc)
        if "tesseract binary" in msg or "install" in msg:
            return _err(msg, kind="unavailable")
        return _err(msg or "couldn't read that image")
    text = str(out.get("text") or "")
    base = {"ok": True, "action": action,
            "language": str(out.get("language") or lang),
            "method": str(out.get("method") or "tesseract"),
            "mean_conf": out.get("mean_conf"),
            "empty": not text.strip(), "source": _SOURCE}
    if action == "read":
        return {**base, "text": text,
                "words": out.get("words", len(text.split()))}
    rows = ([{"line": n + 1, "text": line} for n, line in
             enumerate(text.splitlines())]
            if action == "lines" else
            [{"word": n + 1, "text": w} for n, w in
             enumerate(text.split())])
    page, meta = _page(rows, limit, offset)
    return {**base, action: page, **meta}


def format_ocr_query(out):
    """Plain-words rendering, same on TG and WA."""
    if not out.get("ok"):
        return str(out.get("error") or "couldn't read that")
    action = out.get("action")
    if action == "read":
        if out.get("empty"):
            return ("I read the image but found no text in it "
                    f"({out.get('method')}, "
                    f"{out.get('language')})")
        conf = out.get("mean_conf")
        tail = (f"\n({out.get('method')}, "
                f"{out.get('language')}"
                + (f", mean confidence {conf}" if conf
                   is not None else "") + ")")
        return str(out.get("text") or "") + tail
    if action in ("lines", "words"):
        rows = out.get(action, [])
        lines = [r["text"] for r in rows]
        if out.get("has_more"):
            lines.append(f"… {out['total'] - out['count']} "
                         f"more {action}")
        return "\n".join(lines) or "no text found"
    if action == "languages":
        return "\n".join(f"{r['code']} — {r['name']}"
                         for r in out.get("languages", []))
    return (f"OCR: {', '.join(out.get('actions', []))} — "
            f"{out.get('source', '')}")
