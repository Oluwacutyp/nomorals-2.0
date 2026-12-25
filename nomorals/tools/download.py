"""Download query composition (wave 105).

One organ over the media download chain
(media.downloader.MediaDownloader: direct HTTP, kit,
connector, proxy, rendered/browser rungs) composed
the way waves 83-104 composed the other parity
departments: no-network ``inspect`` (platform/host/
media-file/short-link detection, query params paged),
``plan`` (want/quality validated, rung order named
before any fetch), paged ``platforms``/``rungs``
catalogues, no-network ``status``/``home``, honest
``bad_input`` before any work, provenance named,
plain-words rendering for TG/WA parity. The actual
fetch stays the async job on the existing route.
"""
from __future__ import annotations

import urllib.parse

DOWNLOAD_QUERY_ACTIONS = ("inspect", "plan", "platforms",
                          "rungs", "status", "home")
_WANTS = ("video", "audio")
_QUALITIES = ("best", "1080", "720", "480", "360",
              "audio")
_RUNGS = (
    ("direct", "direct HTTP file fetch"),
    ("kit", "segmented kit fetch, swarm for large files"),
    ("connector", "site connector rungs"),
    ("proxy", "proxy pool retry"),
    ("rendered", "rendered-tab capture"),
    ("browser", "browser session capture"),
)
_SOURCE = ("MediaDownloader fallback chain "
           "direct>kit>connector>proxy>rendered>browser")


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


def _platform_rows():
    from nomorals.media.platforms import (
        SUPPORTED_PLATFORMS, platform_label)
    return [{"platform": p, "label": platform_label(p)}
            for p in SUPPORTED_PLATFORMS]


def _inspect(url, limit, offset):
    from nomorals.media.downloader import is_short_link
    from nomorals.media.platforms import (
        detect_platform, is_media_file_url, platform_label)
    parsed = urllib.parse.urlparse(url)
    platform = detect_platform(url)
    params = [{"name": k, "value": v} for k, v in
              urllib.parse.parse_qsl(parsed.query,
                                     keep_blank_values=True)]
    page, meta = _page(params, limit, offset)
    return {"platform": platform,
            "label": platform_label(platform) if platform
            else "that site",
            "host": (parsed.hostname or "").lower(),
            "path": parsed.path,
            "media_file": is_media_file_url(url),
            "short_link": is_short_link(url),
            "params": page, **meta}


def download_query(action="inspect", *, url="",
                   want="video", quality="best",
                   limit=20, offset=0):
    """Compose the download chain, no network."""
    action = str(action or "").strip().lower()
    if action not in DOWNLOAD_QUERY_ACTIONS:
        return _err(f"unknown action {action!r} — one of "
                    f"{', '.join(DOWNLOAD_QUERY_ACTIONS)}")
    try:
        limit = _int("limit", limit)
        offset = _int("offset", offset)
    except ValueError as exc:
        return _err(str(exc))
    if limit < 1 or offset < 0:
        return _err("limit must be >= 1 and offset >= 0")
    want = str(want or "video").strip().lower()
    if want not in _WANTS:
        return _err(f"unknown want {want!r} — one of "
                    f"{', '.join(_WANTS)}")
    quality = str(quality or "best").strip().lower()
    if quality not in _QUALITIES:
        return _err(f"unknown quality {quality!r} — one of "
                    f"{', '.join(_QUALITIES)}")

    if action in ("status", "home"):
        return {"ok": True, "action": action,
                "actions": list(DOWNLOAD_QUERY_ACTIONS),
                "wants": list(_WANTS),
                "qualities": list(_QUALITIES),
                "rungs": [r for r, _ in _RUNGS],
                "source": _SOURCE}
    if action == "platforms":
        page, meta = _page(_platform_rows(), limit, offset)
        return {"ok": True, "action": action,
                "platforms": page, **meta, "source": _SOURCE}
    if action == "rungs":
        rows = [{"rung": r, "note": n} for r, n in _RUNGS]
        page, meta = _page(rows, limit, offset)
        return {"ok": True, "action": action,
                "rungs": page, **meta, "source": _SOURCE}

    url = str(url or "").strip()
    if not url.startswith(("http://", "https://")):
        return _err("send url: an http(s) link")
    info = _inspect(url, limit, offset)
    out = {"ok": True, "action": action, "url": url,
           **info, "source": _SOURCE}
    if action == "plan":
        out.update({
            "want": want, "quality": quality,
            "audio_only": want == "audio"
            or quality == "audio",
            "stages": [r for r, _ in _RUNGS],
            "note": "fetch runs as an async job; poll "
                    "the job for the landed file"})
    return out


def format_download_query(out):
    """Plain-words rendering, same on TG and WA."""
    if not out.get("ok"):
        return str(out.get("error")
                   or "couldn't plan that download")
    action = out.get("action")
    if action == "platforms":
        lines = [r["label"] for r in out.get("platforms", [])]
        if out.get("has_more"):
            lines.append(f"… {out['total'] - out['count']} "
                         f"more platforms")
        return "\n".join(lines)
    if action == "rungs":
        return "\n".join(f"{r['rung']}: {r['note']}"
                         for r in out.get("rungs", []))
    if action in ("inspect", "plan"):
        bits = [f"{out.get('label')} link on "
                f"{out.get('host')}"]
        if out.get("media_file"):
            bits.append("direct media file")
        if out.get("short_link"):
            bits.append("short link, expanded by the chain")
        if action == "plan":
            bits.append(f"plan: {out.get('want')} "
                        f"{out.get('quality')} via "
                        f"{'>'.join(out.get('stages', []))}")
        return " — ".join(bits)
    return (f"Download: {', '.join(out.get('actions', []))} "
            f"— {out.get('source', '')}")
