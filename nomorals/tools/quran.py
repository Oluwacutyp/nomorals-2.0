"""Quran query composition (wave 93).

One organ over the faith rungs that already existed — ayah/range,
surah opening stretch, keyword search — composed the way waves
83-92 composed news/radio/weather/streaming/sports/lyrics/
wikipedia: validated paging over the full match/ayah list (pages
never repeat/skip), a no-network ``status``/``home`` naming the
editions, honest ``bad_input`` vs ``upstream``, provenance named
(edition + alquran.cloud rung), text quoted exactly, never
invented. ``fetch_fn`` injectable: provable on fixtures.
"""
from __future__ import annotations

from . import faith

QURAN_QUERY_ACTIONS = ("ayah", "surah", "search", "status", "home")


def _err(kind, message, **extra):
    return {"ok": False, "error": message, "error_kind": kind, **extra}


def quran_query(action="ayah", *, ref="", query="", edition="asad",
                limit=10, offset=0, fetch_fn=None):
    """Ayah/surah/search/status/home over a named edition.

    ``search`` pages the edition's full match list; ``surah``
    pages its ayahs from any offset (the opening-stretch cap is
    gone — paging replaces it). Empty search is an honest empty
    page; a bad ref/edition is ``bad_input`` before any fetch; a
    rung payload that doesn't match what was asked is
    ``upstream``, never misattributed.
    """
    act = (action or "ayah").strip().lower()
    act = {"verse": "ayah", "ref": "ayah", "find": "search"}.get(act, act)
    if act not in QURAN_QUERY_ACTIONS:
        return _err("bad_input", f"unknown action {action!r}; actions are "
                    + ", ".join(QURAN_QUERY_ACTIONS))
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
    try:
        ed = faith._edition(edition or "asad")
    except ValueError as exc:
        return _err("bad_input", str(exc))
    if act in ("status", "home"):
        return {"ok": True, "action": act, "edition": ed,
                "actions": list(QURAN_QUERY_ACTIONS),
                "editions": sorted(faith.EDITIONS),
                "surahs": len(faith.SURAHS),
                "ayahs": faith.TOTAL_AYAHS,
                "source": "alquran.cloud (keyless), quoted exactly",
                "text": ("📖 Quran: ayah/range ('2:255', '36:1-5', "
                         "'Al-Kahf 10'), whole surah paged, keyword "
                         f"search — edition {ed}, quoted exactly, "
                         "never invented. Editions: "
                         + ", ".join(sorted(faith.EDITIONS)))}
    base = {"action": act, "edition": ed,
            "source": "alquran.cloud (keyless), quoted exactly"}
    try:
        if act == "ayah":
            ref = (ref or query or "").strip()
            if not ref:
                return _err("bad_input", "ref is required (e.g. 2:255)")
            try:
                _s, first, last = faith.parse_quran_ref(ref)
            except ValueError as exc:
                return _err("bad_input", str(exc))
            if last - first + 1 > 20:
                return _err("bad_input", "range capped at 20 ayahs "
                            "per reply; ask for a shorter stretch")
            out = faith.quran_ayah(ref, ed, fetcher=fetch_fn)
            return {**out, **base, "ref": ref}
        if act == "surah":
            raw = str(ref or query or "").strip()
            number = int(raw) if raw.isdigit() else faith.surah_by_name(raw)
            if number is None or not 1 <= number <= 114:
                return _err("bad_input",
                            f"unknown surah {raw!r} (want 1-114 or a name)")
            # Fetch from the start so ayah identity verification in
            # the rung stays exact, then page the verified list.
            out = faith.quran_surah(number, ed, fetcher=fetch_fn,
                                    limit=offset + limit)
            ayahs = out["ayahs"][offset:offset + limit]
            total = out["ayah_count"]
            lines = [f"📖 Surah {number} {out['surah_name']} "
                     f"({out['meaning']}) — {total} ayahs, edition {ed}"]
            lines += [f"{a['ayah']}. {a['text']}" for a in ayahs]
            return {**out, **base, "ayahs": ayahs,
                    "count": len(ayahs), "total": total,
                    "limit": limit, "offset": offset,
                    "has_more": offset + len(ayahs) < total,
                    "text": "\n".join(lines)}
        word = (query or ref or "").strip()
        if not word:
            return _err("bad_input", "search needs a keyword")
        out = faith.quran_search(word, ed, fetcher=fetch_fn,
                                 limit=10 ** 9)
        matches = out["matches"][offset:offset + limit]
        total = out["count"]
        lines = [f"🔎 {total} match(es) for {word!r} in edition {ed}"]
        lines += [f"{m['reference']} ({m['surah_name']}): {m['text']}"
                  for m in matches]
        return {**out, **base, "matches": matches,
                "count": len(matches), "total": total,
                "limit": limit, "offset": offset,
                "has_more": offset + len(matches) < total,
                "text": "\n".join(lines)}
    except ValueError as exc:
        # Ref/edition/range were pre-validated above; what remains
        # is the rung answering wrong — upstream, not the caller.
        return _err("upstream", str(exc), **base)


def format_quran_query(report):
    """Plain-words rendering for every chat surface."""
    if not report.get("ok"):
        return f"📖 {report.get('error') or 'quran failed'}"
    text = str(report.get("text") or "").strip()
    if report.get("has_more"):
        text += "\n…more available — ask with a higher offset."
    return text or "📖 Nothing came back for that."
