"""Links query composition (wave 100).

One organ over the maker rungs (``MakerService.shorten`` /
``unshorten`` in social.chat.makers — is.gd -> v.gd -> tinyurl
keyless chain, redirect-chain walker that never downloads the
landing body) — composed the way waves 83-99 composed the
other parity departments: ``shorten`` / ``unshorten``,
no-network ``inspect`` (scheme/host/path/query params parsed
locally, params paged), paged ``providers`` catalogue,
no-network ``status``/``home``, honest ``bad_input`` (not an
http(s) link, unknown action, bad paging — all before any
network) vs ``upstream`` (every shortener down / link
unreachable, reason named), provenance preserved (which
shortener answered; hops + final landing for unshorten), and
plain-words rendering for TG/WA parity.
"""
from __future__ import annotations

import urllib.parse

LINKS_QUERY_ACTIONS = ("shorten", "unshorten", "inspect",
                       "providers", "status", "home")
_PROVIDERS = (
    ("is.gd", "keyless shortener, first rung"),
    ("v.gd", "keyless shortener, second rung"),
    ("tinyurl", "keyless shortener, third rung"),
)
_SOURCE = "is.gd -> v.gd -> tinyurl (keyless); unshorten walks " \
          "redirects without downloading the landing body"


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


def _valid_url(raw):
    url = str(raw or "").strip()
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    return url


def links_query(action="shorten", *, url="", limit=10, offset=0,
                service=None):
    """Compose the link rungs. ``service`` injectable for tests
    (anything with shorten/unshorten returning maker dicts)."""
    action = str(action or "").strip().lower()
    if action not in LINKS_QUERY_ACTIONS:
        return _err(f"unknown action {action!r} — one of "
                    f"{', '.join(LINKS_QUERY_ACTIONS)}")
    try:
        limit = _int("limit", limit)
        offset = _int("offset", offset)
    except ValueError as exc:
        return _err(str(exc))
    if limit < 1 or offset < 0:
        return _err("limit must be >= 1 and offset >= 0")

    if action in ("status", "home"):
        return {"ok": True, "action": action,
                "actions": list(LINKS_QUERY_ACTIONS),
                "providers": [name for name, _ in _PROVIDERS],
                "source": _SOURCE}
    if action == "providers":
        rows = [{"name": name, "note": note}
                for name, note in _PROVIDERS]
        page, meta = _page(rows, limit, offset)
        return {"ok": True, "action": action,
                "providers": page, **meta, "source": _SOURCE}

    clean = _valid_url(url)
    if clean is None:
        return _err(f"{str(url or '(nothing)')!r} isn't a web "
                    f"link I can work with — give me a full "
                    f"http(s) URL")
    if action == "inspect":
        parts = urllib.parse.urlsplit(clean)
        params = [{"name": k, "value": v} for k, v in
                  urllib.parse.parse_qsl(parts.query,
                                         keep_blank_values=True)]
        page, meta = _page(params, limit, offset)
        return {"ok": True, "action": action, "url": clean,
                "scheme": parts.scheme, "host": parts.hostname,
                "port": parts.port, "path": parts.path or "/",
                "fragment": parts.fragment,
                "params": page, **meta,
                "source": "parsed locally — no network"}
    if service is None:
        from nomorals.social.chat.makers import MakerService
        service = MakerService()
    out = (service.shorten(clean) if action == "shorten"
           else service.unshorten(clean))
    if not out.get("ok"):
        return _err(str(out.get("reason")
                        or "the link rung failed"),
                    kind="upstream")
    result = {k: v for k, v in out.items() if k != "ok"}
    return {"ok": True, "action": action, "url": clean,
            **result, "source": result.get("source", _SOURCE)}


def format_links_query(out):
    """Plain-words rendering, same on TG and WA."""
    if not out.get("ok"):
        return str(out.get("error") or "that link didn't work")
    action = out.get("action")
    if action == "shorten":
        return (f"{out['short']}\n"
                f"(shortened from {out['url']} via "
                f"{out.get('source', 'shortener')})")
    if action == "unshorten":
        return (f"{out['url']} lands at {out.get('final')} "
                f"after {out.get('hops', 0)} redirect(s), "
                f"status {out.get('status')}")
    if action == "inspect":
        lines = [f"{out['scheme']}://{out['host']}{out['path']}"]
        lines += [f"  {p['name']} = {p['value']}"
                  for p in out.get("params", [])]
        if out.get("has_more"):
            lines.append(f"  … {out['total'] - out['count']} "
                         f"more param(s)")
        return "\n".join(lines)
    if action == "providers":
        return "\n".join(f"{p['name']} — {p['note']}"
                         for p in out.get("providers", []))
    return (f"Links: {', '.join(out.get('actions', []))} — "
            f"{out.get('source', '')}")
