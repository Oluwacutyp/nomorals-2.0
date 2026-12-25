"""Bible query composition (wave 94).

One organ over the maker rungs that already existed — passage
(bible-api.com → bolls.life) and full-text search (bolls.life) —
composed the way waves 83-93 composed news/radio/weather/
streaming/sports/lyrics/wikipedia/quran: validated paging over
the full verse/hit list (pages never repeat/skip; a whole
chapter is reachable past any opening stretch), a no-network
``status``/``home`` naming versions and sources, honest
``bad_input`` vs ``not_found`` vs ``upstream``, provenance named
(translation + source rung), text quoted exactly, never
invented. ``service_fn`` injectable: provable on fixtures.
"""
from __future__ import annotations

BIBLE_QUERY_ACTIONS = ("passage", "search", "status", "home")
#: Must match makers.BIBLE_VERSIONS (asserted in tests) — kept
#: here so bad input is refused before the heavy maker import.
BIBLE_QUERY_VERSIONS = ("kjv", "asv", "web", "darby", "ylt", "bbe")


def _err(kind, message, **extra):
    return {"ok": False, "error": message, "error_kind": kind, **extra}


def _default_service(tail):
    from nomorals.social.chat.makers import MakerService

    return MakerService().bible(tail)


def bible_query(action="passage", *, ref="", query="", version="kjv",
                limit=10, offset=0, service_fn=None):
    """Passage/search/status/home over a named translation.

    ``passage`` pages the chapter's verses from any offset;
    ``search`` pages the full hit list. A bad version/action or
    missing ref/query is ``bad_input`` before any fetch; an
    unreadable reference stays ``bad_input``, a reference the
    text doesn't carry is ``not_found``, and every source down
    is ``upstream`` — never misattributed.
    """
    act = (action or "passage").strip().lower()
    act = {"verse": "passage", "ref": "passage",
           "find": "search"}.get(act, act)
    if act not in BIBLE_QUERY_ACTIONS:
        return _err("bad_input", f"unknown action {action!r}; actions are "
                    + ", ".join(BIBLE_QUERY_ACTIONS))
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
    ver = (version or "kjv").strip().lower()
    if ver not in BIBLE_QUERY_VERSIONS:
        return _err("bad_input", f"unknown version {version!r}; versions are "
                    + ", ".join(BIBLE_QUERY_VERSIONS))
    if act in ("status", "home"):
        return {"ok": True, "action": act, "version": ver,
                "actions": list(BIBLE_QUERY_ACTIONS),
                "versions": list(BIBLE_QUERY_VERSIONS),
                "source": "bible-api.com → bolls.life (keyless), "
                          "quoted exactly",
                "text": ("📖 Bible: passage ('John 3:16', 'Psalms 23', "
                         "'1 Samuel 1:1-5') paged verse by verse, "
                         "keyword search — translation "
                         f"{ver.upper()}, quoted exactly, never "
                         "invented. Versions: "
                         + ", ".join(v.upper()
                                     for v in BIBLE_QUERY_VERSIONS))}
    if act == "passage":
        ref = (ref or query or "").strip()
        if not ref:
            return _err("bad_input",
                        "ref is required (e.g. John 3:16)")
        tail = ref if ver == "kjv" else f"{ref} {ver}"
    else:
        word = (query or ref or "").strip()
        if word.lower().startswith("search "):
            word = word[len("search "):].strip()
        if not word:
            return _err("bad_input", "search needs words")
        tail = f"search {word}" + ("" if ver == "kjv" else f" {ver}")
    out = (service_fn or _default_service)(tail)
    base = {"action": act, "version": ver}
    if not isinstance(out, dict) or not out.get("ok"):
        reason = str((out or {}).get("reason")
                     or "bible lookup failed")
        low = reason.lower()
        if "no such passage" in low:
            kind = "not_found"
        elif ("usage:" in low or "can't read" in low
              or "isn't a book" in low):
            kind = "bad_input"
        else:
            kind = "upstream"
        return _err(kind, reason, **base)
    if act == "passage":
        verses = list(out.get("verses") or [])
        page = verses[offset:offset + limit]
        total = len(verses)
        lines = [f"📖 {out.get('reference') or ref} — "
                 f"{out.get('translation') or ver.upper()} "
                 f"via {out.get('source') or 'bible source'}"]
        lines += [f"{v.get('verse')}. {v.get('text')}" for v in page]
        return {**out, **base, "verses": page,
                "count": len(page), "total": total,
                "limit": limit, "offset": offset,
                "has_more": offset + len(page) < total,
                "text": "\n".join(lines)}
    hits = list(out.get("hits") or [])
    page = hits[offset:offset + limit]
    total = len(hits)
    lines = [f"🔎 {total} hit(s) for {word!r} — "
             f"{out.get('translation') or ver.upper()} "
             f"via {out.get('source') or 'bolls.life'}"]
    lines += [f"{h.get('reference')}: {h.get('text')}" for h in page]
    return {**out, **base, "hits": page, "query": word,
            "count": len(page), "total": total,
            "limit": limit, "offset": offset,
            "has_more": offset + len(page) < total,
            "text": "\n".join(lines)}


def format_bible_query(report):
    """Plain-words rendering for every chat surface."""
    if not report.get("ok"):
        return f"📖 {report.get('error') or 'bible failed'}"
    text = str(report.get("text") or "").strip()
    if report.get("has_more"):
        text += "\n…more available — ask with a higher offset."
    return text or "📖 Nothing came back for that."
