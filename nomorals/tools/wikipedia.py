"""Wikipedia query composition (wave 92).

One organ over the scattered rungs that already existed — the
endpoint's inline search+summary, the connector's summary, the
research search — composed the way waves 83-91 composed news /
radio / weather / streaming / sports / lyrics: validated paging
over the full hit list (``srlimit``/``sroffset`` server-side, so
pages never repeat/skip), a no-network ``status``/``home``, honest
``bad_input``/``not_found``, provenance named (edition + rung),
snippets stripped of markup, extracts never invented. ``fetch_fn``
injectable: provable on fixtures, no network.
"""
from __future__ import annotations

import html
import json
import re
import urllib.parse
import urllib.request

WIKIPEDIA_QUERY_ACTIONS = ("search", "summary", "status", "home")
_LANG_RE = re.compile(r"[a-z]{2,8}(?:-[a-z0-9]{2,8})*")
_TAG_RE = re.compile(r"<[^>]+>")


def _err(kind, message, **extra):
    return {"ok": False, "error": message, "error_kind": kind, **extra}


def _fetch_json(url):
    req = urllib.request.Request(
        url, headers={"User-Agent": "devon-wikipedia/1.0"})
    with urllib.request.urlopen(req, timeout=20.0) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _clean(snippet):
    return html.unescape(_TAG_RE.sub("", snippet or "")).strip()


def _summary(fetch, lang, title):
    data = fetch("https://" + lang
                 + ".wikipedia.org/api/rest_v1/page/summary/"
                 + urllib.parse.quote(title.replace(" ", "_")))
    if not isinstance(data, dict) or not data.get("title"):
        return None
    return {"title": data.get("title"),
            "description": data.get("description"),
            "extract": data.get("extract"),
            "url": (data.get("content_urls", {}).get("desktop", {})
                    .get("page"))}


def wikipedia_query(action="search", *, query="", lang="en", limit=5,
                    offset=0, fetch_fn=None):
    """Search/summary/status/home over a Wikipedia edition.

    ``search`` pages the edition's own hit list and, on the first
    page, carries the top hit's summary (the shape the endpoint
    always served). ``summary`` fetches one article by title.
    Empty search is an honest empty page, never a fabricated hit;
    a missing article is ``not_found``.
    """
    act = (action or "search").strip().lower()
    act = {"find": "search", "article": "summary",
           "page": "summary"}.get(act, act)
    if act not in WIKIPEDIA_QUERY_ACTIONS:
        return _err("bad_input", f"unknown action {action!r}; actions are "
                    + ", ".join(WIKIPEDIA_QUERY_ACTIONS))
    for name, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool):
            return _err("bad_input",
                        f"{name} must be an integer, got {value!r}")
    try:
        limit, offset = int(limit), int(offset)
    except (TypeError, ValueError):
        return _err("bad_input", "limit/offset must be integers")
    if limit < 1 or offset < 0:
        return _err("bad_input", "limit >= 1, offset >= 0")
    limit = min(limit, 50)
    lang = (lang or "en").strip().lower() or "en"
    # Real editions: en, simple, zh-min-nan, es-419, be-tarask.
    # Alphanumeric subtags only, so the value stays one hostname
    # label and cannot escape the wikipedia.org host.
    if len(lang) > 20 or not _LANG_RE.fullmatch(lang):
        return _err("bad_input",
                    f"lang must be a language code, got {lang!r}")
    if act in ("status", "home"):
        return {"ok": True, "action": act, "lang": lang,
                "actions": list(WIKIPEDIA_QUERY_ACTIONS),
                "rungs": ["search", "summary"],
                "text": ("📚 Wikipedia: live search + article summary "
                         f"from the {lang} edition, extracts quoted, "
                         "never invented. Try: 'wikipedia Lagos' · "
                         "page with limit/offset · lang=simple for "
                         "Simple English")}
    query = (query or "").strip()
    if not query:
        return _err("bad_input", "query is required")
    fetch = fetch_fn or _fetch_json
    base = {"action": act, "query": query, "lang": lang,
            "source": f"{lang}.wikipedia.org"}
    if act == "summary":
        summary = _summary(fetch, lang, query)
        if summary is None:
            return _err("not_found",
                        f"no {lang} Wikipedia article for {query!r}",
                        **base)
        return {"ok": True, **base, "summary": summary,
                "text": (f"📚 {summary['title']}"
                         + (f" — {summary['description']}"
                            if summary.get("description") else ""))}
    data = fetch("https://" + lang + ".wikipedia.org/w/api.php?"
                 + urllib.parse.urlencode({
                     "action": "query", "list": "search",
                     "srsearch": query, "srlimit": limit,
                     "sroffset": offset, "format": "json"}))
    block = (data or {}).get("query", {}) if isinstance(data, dict) else {}
    hits = block.get("search", []) or []
    total = int(block.get("searchinfo", {}).get("totalhits")
                or len(hits))
    results = [{"title": h.get("title"),
                "snippet": _clean(h.get("snippet", "")),
                "url": ("https://" + lang + ".wikipedia.org/wiki/"
                        + urllib.parse.quote(
                            str(h.get("title", "")).replace(" ", "_")))}
               for h in hits]
    out = {"ok": True, **base, "results": results,
           "count": len(results), "total": total, "limit": limit,
           "offset": offset, "has_more": offset + len(results) < total}
    if results and offset == 0:
        out["summary"] = _summary(fetch, lang, results[0]["title"])
    out["text"] = (f"📚 {total} {lang} Wikipedia hits for {query!r}"
                   if results else
                   f"📚 No {lang} Wikipedia hits for {query!r}")
    return out


def format_wikipedia_query(report):
    """Plain-words rendering for every chat surface."""
    if not report.get("ok"):
        return f"📚 {report.get('error') or 'wikipedia failed'}"
    summary = report.get("summary") or {}
    lines = []
    if summary.get("extract"):
        lines.append(f"📚 {summary['title']}: {summary['extract']}")
    for hit in report.get("results") or []:
        if hit.get("title") == summary.get("title"):
            continue
        lines.append(f"• {hit['title']}"
                     + (f" — {hit['snippet']}" if hit.get("snippet")
                        else ""))
    if not lines:
        lines.append(str(report.get("text") or "").strip())
    if report.get("has_more"):
        lines.append("…more hits available — ask with a higher offset.")
    return "\n".join(x for x in lines if x) \
        or "📚 Nothing came back for that."
