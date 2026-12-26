"""Paper-record tool: ``paper_record`` — the full Semantic Scholar record.

Devon hands over a paper and gets its full record: authors, venue,
year, citation counts, the influential citations named, a one-line
TLDR, fields of study, and the open-access PDF when one exists. The
tool is a thin surface over :mod:`nomorals.research.paper_records`,
the Semantic Scholar extension beside the evidence, consensus and
paper-graph organs — one retrieval path, no second corpus. The TLDR
is Semantic Scholar's own when the API carries one, otherwise one
generated locally from the abstract and stored — generated once,
reused. Topic feeds watch a subject and surface new papers. A paper
with no record is refused honestly, never invented.

Wave 199 composes the organ into one validated query surface —
``paper_record_query`` + ``format_paper_record_query`` — for
endpoint / brain / plain-words parity. No second corpus or store:
status/home/actions/intents page the catalogues, list/show/
influential/feeds page and read the stored records and watched
topics exactly, and record/search/watch/unwatch/check_feeds run
the organ's own paths (record fetches, stores and names the
influential citations; check_feeds reports only never-seen
papers). Content actions are POST-only (a title, DOI or topic
never rides a query string). Reads create nothing. All validation
runs before the store or any paper source is touched; an unknown
record or feed is not_found, a stored row with no title is
refused, an unwritable store is unavailable, and a dead paper
source is upstream — never an invented paper, author, citation
or TLDR.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.paths import nm_home
from ..core.policy import Capability
from ..research.paper_records import (
    RECORD_FILENAME,
    check_feeds,
    ensure_tldr,
    fetch_influential_citations,
    fetch_paper_record,
    format_record_reply,
    open_record_store,
    search_records,
)

__all__ = ["register", "PAPER_RECORD_QUERY_ACTIONS",
           "paper_record_is_write", "paper_record_query",
           "format_paper_record_query"]


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    if settings is None:
        return None
    home = getattr(settings, "home_path", None) or getattr(
        settings, "home", None)
    return str(home) if home else None


# ── paper_record_query: parity composition (Wave 199) ─────────────
# Composes the paper-record organ exactly — the same store,
# fetch, TLDR, influential-citation and topic-feed paths the
# brain tool, the CLI and the plain-words hook drive. Validation
# (unknown action, bool/non-int paging, garbage-typed or
# irrelevant fields, a missing query/record_id/topic) runs
# before the store is opened or any source is called.

PAPER_RECORD_QUERY_ACTIONS = (
    "status", "home", "actions", "intents", "list", "show",
    "influential", "feeds", "record", "search", "watch",
    "unwatch", "check_feeds")
_PR_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "records": "list", "get": "show",
               "citations": "influential", "check": "check_feeds"}
_PR_WRITE_ACTIONS = frozenset(
    ("record", "search", "watch", "unwatch", "check_feeds"))
_PR_SOURCE = (
    "Devon paper-record organ (nomorals.research.paper_records — "
    "the Semantic Scholar full record beside the evidence, "
    "consensus, paper-graph and paper-reader organs; authors, "
    "venue, year, citation counts, influential citations with "
    "their intents, a TLDR that is Semantic Scholar's own or "
    "generated locally from the abstract and stored, fields of "
    "study, and the open-access PDF when one exists)")
_INTENT_NOTES = {
    "background": "the citing paper leans on this paper as "
                  "background / origin",
    "methodology": "the citing paper builds on this paper's "
                   "method",
    "result": "the citing paper leans on this paper's result",
    "other": "no intent evidence — never a confident label "
             "from no evidence",
}
_CATALOGUE_ACTIONS = ("status", "home", "actions", "intents")


def paper_record_is_write(action: Any) -> bool:
    """True when the action writes or carries content (POST-only):
    record/search carry a title, DOI or topic (never a query
    string) and record stores, watch/unwatch change the feeds,
    check_feeds marks papers seen."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _PR_ALIASES.get(act, act) in _PR_WRITE_ACTIONS


def _pr_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "source": _PR_SOURCE,
            "reply": f"Paper record: {message}", **extra}


def _pr_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _intent_rows() -> list[dict[str, Any]]:
    return [{"name": name, "note": note}
            for name, note in _INTENT_NOTES.items()]


def _fetch_error_kind(message: str) -> str:
    return "upstream" if "unavailable" in message.lower() \
        else "not_found"


def paper_record_query(action: str = "status", *, query: str = "",
                       record_id: str = "", topic: str = "",
                       limit: Any = 20, offset: Any = 0,
                       home: Any = None, context: Any = None,
                       fetch_json: Any = None) -> dict[str, Any]:
    """Compose the paper record exactly. ``limit``/``offset`` page
    every list with count/total/has_more and no repeat or skip;
    search pages with a probe row (total is the rows fetched,
    a floor while has_more)."""
    if action is not None and not isinstance(action, str):
        return _pr_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _PR_ALIASES.get(raw, raw)
    if action not in PAPER_RECORD_QUERY_ACTIONS:
        return _pr_err(
            f"unknown action {action!r} — one of "
            f"{', '.join(PAPER_RECORD_QUERY_ACTIONS)}",
            action=action)
    for name, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _pr_err(f"{name} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _pr_err("limit must be >= 1 and offset >= 0",
                       action=action)
    for name, value in (("query", query),
                        ("record_id", record_id),
                        ("topic", topic)):
        if value is not None and not isinstance(value, str):
            return _pr_err(f"{name} must be a string", action=action)
    query = (query or "").strip()
    record_id = (record_id or "").strip()
    topic = (topic or "").strip()
    if home is not None and not isinstance(home, (str, Path)):
        return _pr_err("home must be a string", action=action)
    if fetch_json is not None and not callable(fetch_json):
        return _pr_err("fetch_json must be callable", action=action)

    # Field relevance: a field the action cannot use is refused by
    # name, never silently dropped.
    relevance = {
        "query": ("actions", "intents", "list", "influential",
                  "feeds", "record", "search"),
        "record_id": ("show", "influential"),
        "topic": ("watch", "unwatch"),
    }
    given = {"query": query, "record_id": record_id,
             "topic": topic}
    for name, actions in relevance.items():
        if given[name] and action not in actions:
            return _pr_err(
                f"{name} belongs to {'/'.join(actions)}; "
                f"{action} does not take it", action=action)
    if fetch_json is not None and action not in (
            "record", "search", "check_feeds"):
        return _pr_err(
            "fetch_json belongs to record/search/check_feeds; "
            f"{action} does not take it", action=action)
    if action == "record" and not query:
        return _pr_err("record needs query= a paper title or DOI",
                       action=action)
    if action == "search" and not query:
        return _pr_err("search needs query= a topic",
                       action=action)
    if action in ("show", "influential") and not record_id:
        return _pr_err(
            f"{action} needs record_id= a stored record id",
            action=action)
    if action in ("watch", "unwatch") and not topic:
        return _pr_err(f"{action} needs topic= a subject",
                       action=action)

    home_path = (Path(home).expanduser() if home
                 else Path(_home_from_context(context)).expanduser()
                 if _home_from_context(context) else nm_home())
    store_file = home_path / "data" / RECORD_FILENAME
    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(PAPER_RECORD_QUERY_ACTIONS),
        "post_only": [a for a in PAPER_RECORD_QUERY_ACTIONS
                      if paper_record_is_write(a)],
        "home": str(home_path), "source": _PR_SOURCE}

    def _catalogue(records: int, feeds: int,
                   fresh: bool = False):
        if action == "intents":
            rows = [r for r in _intent_rows()
                    if not query or query.lower() in r["name"]]
        else:
            rows = [{"name": a, "write": paper_record_is_write(a)}
                    for a in PAPER_RECORD_QUERY_ACTIONS
                    if not query or query.lower() in a]
        page, meta = _pr_page(rows, limit, offset)
        out = {**base, "catalogue": page, **meta,
               "records": records, "feeds": feeds,
               "intents": _intent_rows(), "store": str(store_file)}
        if fresh:
            out["note"] = ("reads create nothing; nothing is "
                           "stored yet")
        out["reply"] = format_paper_record_query(out)
        return out

    if store_file.exists() and not store_file.is_file():
        return _pr_err(
            "paper-record store unavailable: the store path is "
            "not a file", kind="unavailable", action=action)
    if not store_file.exists():
        # Reads on a fresh home create nothing.
        if action in _CATALOGUE_ACTIONS:
            return _catalogue(0, 0, fresh=True)
        if action == "list":
            out = {**base, "records": [], "count": 0, "total": 0,
                   "has_more": False}
            out["reply"] = format_paper_record_query(out)
            return out
        if action == "feeds":
            out = {**base, "feeds": [], "count": 0, "total": 0,
                   "has_more": False}
            out["reply"] = format_paper_record_query(out)
            return out
        if action in ("show", "influential"):
            return _pr_err(f"no stored record {record_id!r} — "
                           "fetch the paper first",
                           kind="not_found", action=action,
                           record_id=record_id)
        if action == "unwatch":
            return _pr_err(f"no feed watched for '{topic}'",
                           kind="not_found", action=action,
                           topic=topic)
        if action == "check_feeds":
            out = {**base, "new": [], "count": 0, "total": 0,
                   "total_new": 0, "has_more": False,
                   "note": "no topic feeds watched yet"}
            out["reply"] = format_paper_record_query(out)
            return out
        # record / search / watch fall through to the organ.

    corrupt_before = (len(list(store_file.parent.glob(
        f"{RECORD_FILENAME}.corrupt-*")))
        if store_file.parent.is_dir() else 0)
    try:
        store = open_record_store(home_path)
    except (OSError, ValueError) as exc:
        return _pr_err(f"paper-record store unavailable: {exc}",
                       kind="unavailable", action=action)
    quarantined = bool(getattr(store, "quarantined", "")) or (
        len(list(store_file.parent.glob(
            f"{RECORD_FILENAME}.corrupt-*"))) > corrupt_before
        if store_file.parent.is_dir() else False)
    if quarantined:
        base["store_quarantined"] = True
        base["note"] = ("the stored paper records were corrupt; "
                        "the organ quarantined them aside and "
                        "re-seeded empty — nothing was silently "
                        "emptied")

    try:
        if action in _CATALOGUE_ACTIONS:
            out = _catalogue(len(store.list()), len(store.feeds()))
            if quarantined:
                out["store_quarantined"] = True
                out["note"] = base["note"]
                out["reply"] = format_paper_record_query(out)
            return out
        if action == "list":
            rows = store.list()
            if query:
                needle = query.lower()
                rows = [r for r in rows
                        if needle in r["title"].lower()
                        or needle in r["paper_id"].lower()]
            page, meta = _pr_page(rows, limit, offset)
            out = {**base, "records": page, **meta}
            out["reply"] = format_paper_record_query(out)
            return out
        if action == "feeds":
            rows = []
            for name in store.feeds():
                state = store.feed_state(name) or {}
                rows.append({
                    "topic": name,
                    "last_checked": state.get("last_checked") or "",
                    "seen": len(state.get("seen_ids") or [])})
            if query:
                needle = query.lower()
                rows = [r for r in rows
                        if needle in r["topic"].lower()]
            page, meta = _pr_page(rows, limit, offset)
            out = {**base, "feeds": page, **meta}
            out["reply"] = format_paper_record_query(out)
            return out
        if action in ("show", "influential"):
            record = store.get(record_id)
            if record is None:
                return _pr_err(
                    f"no stored record {record_id!r} — fetch "
                    "the paper first", kind="not_found",
                    action=action, record_id=record_id)
            if not record.title:
                return _pr_err(
                    f"stored record {record_id!r} carries no "
                    "title — refused, nothing invented from it",
                    kind="refused", action=action,
                    record_id=record_id)
            if action == "show":
                out = {**base, "record_id": record.paper_id
                       or record_id, "record": record.to_dict(),
                       "reply": format_record_reply(
                           {"ok": True, "record": record})}
                out["reply"] = format_paper_record_query(out)
                return out
            rows = [e.to_dict() for e in record.influential]
            if query:
                needle = query.lower()
                rows = [r for r in rows
                        if needle in r["citing_title"].lower()]
            page, meta = _pr_page(rows, limit, offset)
            out = {**base, "record_id": record.paper_id
                   or record_id, "title": record.title,
                   "influential": page, **meta}
            out["reply"] = format_paper_record_query(out)
            return out
        if action == "watch":
            store.watch(topic)
            out = {**base, "watched": topic,
                   "feeds": store.feeds()}
            out["reply"] = format_paper_record_query(out)
            return out
        if action == "unwatch":
            if not store.unwatch(topic):
                return _pr_err(f"no feed watched for '{topic}'",
                               kind="not_found", action=action,
                               topic=topic)
            out = {**base, "unwatched": topic,
                   "feeds": store.feeds()}
            out["reply"] = format_paper_record_query(out)
            return out
        if action == "search":
            rows, note = search_records(
                query, limit=offset + limit + 1,
                fetch_json=fetch_json)
            if not rows:
                return _pr_err(note or "no papers found",
                               kind=_fetch_error_kind(note),
                               action=action, query=query)
            page, meta = _pr_page(rows, limit, offset)
            out = {**base, "query": query, "rows": page, **meta,
                   "note": note}
            out["reply"] = format_paper_record_query(out)
            return out
        if action == "check_feeds":
            found = check_feeds(store, fetch_json=fetch_json)
            rows = [{"topic": name, "new": new,
                     "count": len(new)} for name, new in found]
            page, meta = _pr_page(rows, limit, offset)
            out = {**base, "new": page, **meta,
                   "total_new": sum(r["count"] for r in rows),
                   "feeds": store.feeds()}
            out["reply"] = format_paper_record_query(out)
            return out
        # record: fetch, reuse a stored TLDR, name the
        # influential citations, store — the organ's own path.
        record, note = fetch_paper_record(query,
                                          fetch_json=fetch_json)
        if record is None:
            return _pr_err(note or "paper record failed",
                           kind=_fetch_error_kind(note),
                           action=action, query=query)
        stored_record = store.get(record.paper_id) \
            if record.paper_id else None
        if stored_record is not None and stored_record.tldr:
            # The stored record already carries its TLDR — reuse
            # it, never regenerate per read.
            record = stored_record
        else:
            record = ensure_tldr(record)
        if record.paper_id:
            record.influential = fetch_influential_citations(
                record.paper_id, fetch_json=fetch_json)
        stored = False
        store_note = ""
        if record.paper_id:
            try:
                store.save(record)
                stored = True
            except OSError as exc:
                store_note = (f"the record stands, but it could "
                              f"not be stored: {exc}")
        else:
            store_note = ("Semantic Scholar carries no paper id "
                          "for it, so it was not stored")
        out = {**base, "record_id": record.paper_id,
               "record": record.to_dict(), "note": note,
               "stored": stored,
               "reply": format_record_reply(
                   {"ok": True, "record": record})}
        if store_note:
            out["note"] = f"{note} — {store_note}".strip(" —")
        out["reply"] = format_paper_record_query(out)
        return out
    except OSError as exc:
        return _pr_err(f"paper-record store unavailable: {exc}",
                       kind="unavailable", action=action)
    except ValueError as exc:
        return _pr_err(str(exc), action=action)
    except Exception as exc:  # noqa: BLE001 — named, never invented
        return _pr_err(f"paper record failed: {exc}",
                       kind="upstream", action=action)


def format_paper_record_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not isinstance(out, dict) or not out.get("ok"):
        error = out.get("error") if isinstance(out, dict) else None
        return f"Paper record: {error or 'failed'}"
    action = out.get("action")
    lines: list[str] = []
    if action in _CATALOGUE_ACTIONS:
        lines.append(
            f"Paper record: {out.get('records')} record(s) "
            f"stored, {out.get('feeds')} topic feed(s) watched.")
        lines.append("Citation intents:" if action == "intents"
                     else "Actions:")
        lines += [f"• {r['name']}"
                  + (" (write)" if r.get("write") else "")
                  + (f" — {r['note']}" if r.get("note") else "")
                  for r in out.get("catalogue") or []]
        lines.append(
            "Hand me a paper — a title or a DOI — and I give its "
            "full record: authors, venue, citations, the "
            "influential citations named, a one-line TLDR and "
            "the open-access PDF when one exists; or watch a "
            "topic and new papers surface on the feed.")
    elif action == "list":
        lines.append(f"Paper records ({out.get('total')}):")
        lines += [f"• {r['title'] or r['paper_id']}"
                  + (f" ({r['year']})" if r.get("year") else "")
                  + f" [{r['paper_id']}]"
                  for r in out.get("records") or []]
        if not out.get("records"):
            lines.append("None yet — fetch a paper first.")
    elif action in ("show", "record"):
        reply = str(out.get("reply") or "")
        if reply and "Provenance:" not in reply:
            lines.append(reply)
        elif reply:
            lines.append(reply.split("\nProvenance:")[0])
        if out.get("note") and action == "record":
            lines.append(str(out["note"]))
    elif action == "influential":
        lines.append(
            f"Influential citations of “{out.get('title')}” "
            f"({out.get('total')}), named:")
        lines += [f"• {r['citing_title']}"
                  + (f" ({r['citing_year']})"
                     if r.get("citing_year") else "")
                  + (f" [{', '.join(r['intents'])}]"
                     if r.get("intents") else "")
                  for r in out.get("influential") or []]
        if not out.get("influential"):
            lines.append("None named — nothing was invented to "
                         "fill the gap.")
    elif action == "feeds":
        lines.append(f"Watched topics ({out.get('total')}):")
        lines += [f"• {r['topic']}"
                  + (f" — checked {r['last_checked'][:10]}"
                     if r.get("last_checked") else
                     " — not checked yet")
                  for r in out.get("feeds") or []]
        if not out.get("feeds"):
            lines.append("None yet — watch a topic first.")
    elif action == "search":
        lines.append(f"Papers for “{out.get('query')}” "
                     f"({out.get('total')}):")
        lines += [f"• {r['title']}"
                  + (f" ({r['year']})" if r.get("year") else "")
                  + f" [{r['paper_id']}]"
                  for r in out.get("rows") or []]
    elif action == "watch":
        lines.append(f"Watching '{out.get('watched')}' — new "
                     "papers surface on the daily tick.")
    elif action == "unwatch":
        lines.append(f"Stopped watching '{out.get('unwatched')}'.")
    elif action == "check_feeds":
        lines.append(
            f"New papers on watched topics "
            f"({out.get('total_new')}):")
        for row in out.get("new") or []:
            lines.append(f"{row['topic']}:")
            lines += [f"• {r['title']}"
                      + (f" ({r['year']})" if r.get("year") else "")
                      for r in row["new"]]
        if not out.get("new"):
            lines.append(out.get("note")
                         or "Nothing new since the last check.")
    if out.get("has_more"):
        lines.append("…more — ask for the next page.")
    if out.get("note") and action in _CATALOGUE_ACTIONS:
        lines.append(str(out["note"]))
    lines.append(f"Provenance: {out.get('source')}")
    return "\n".join(line for line in lines if line)


def register(registry: Any) -> None:
    """Attach the ``paper_record`` tool to a registry."""
    context = registry.context

    @registry.register(
        "paper_record",
        description=(
            "Paper record — the full Semantic Scholar record of a paper. "
            "Give it a paper (title or DOI) and get authors, venue, year, "
            "citation counts, the influential citations named with their "
            "intents, a one-line TLDR (Semantic Scholar's own, or one "
            "generated locally from the abstract when the API carries "
            "none), fields of study, and the open-access PDF when one "
            "exists — or an honest 'no open-access PDF' when it does not. "
            "action=<record|search|list|show|watch|feeds|unwatch>; record "
            "takes query=<title or DOI>; search takes query=<topic>; show "
            "takes record_id=<id from a previous record>; watch/unwatch "
            "take topic=<subject>. A paper with no record is refused "
            "honestly — no paper, author, citation or TLDR is ever "
            "invented. Returns ok, record, reply, or error."
        ),
        capability=Capability.NET_OUT,
    )
    def paper_record_tool(
        query: str = "",
        action: str = "record",
        record_id: str = "",
        topic: str = "",
    ) -> dict[str, Any]:
        # The brain tool drives the same composed query as the
        # endpoint and plain words — one surface, no second path.
        # Its historical shapes and messages are preserved below.
        if action is not None and not isinstance(action, str):
            return {"ok": False, "error": "action must be a string"}
        for name, value in (("query", query),
                            ("record_id", record_id),
                            ("topic", topic)):
            if value is not None and not isinstance(value, str):
                return {"ok": False,
                        "error": f"{name} must be a string"}
        act = str(action or "record").strip().lower()
        home = _home_from_context(context)
        query = (query or "").strip()
        record_id = (record_id or "").strip()
        topic = (topic or "").strip()

        def _fail(out: dict[str, Any]) -> dict[str, Any]:
            return {"ok": False, "error": out.get("error"),
                    "error_kind": out.get("error_kind")}

        if act == "list":
            out = paper_record_query("list", home=home,
                                     limit=1000000)
            if not out.get("ok"):
                return _fail(out)
            return {"ok": True, "records": out["records"]}
        if act == "feeds":
            out = paper_record_query("feeds", home=home,
                                     limit=1000000)
            if not out.get("ok"):
                return _fail(out)
            return {"ok": True,
                    "feeds": [r["topic"] for r in out["feeds"]]}
        if act in ("watch", "unwatch"):
            wanted = topic or query
            if act == "watch" and not wanted:
                return {"ok": False, "error": "watch needs a topic"}
            out = paper_record_query(act, topic=wanted, home=home)
            if not out.get("ok"):
                if act == "unwatch" and out.get(
                        "error_kind") == "not_found":
                    return {"ok": False,
                            "error": f"no feed watched for "
                                     f"'{wanted}'"}
                return _fail(out)
            return {"ok": True,
                    "watched" if act == "watch" else "unwatched":
                    wanted}
        if act == "check_feeds":
            out = paper_record_query("check_feeds", home=home,
                                     limit=1000000)
            if not out.get("ok"):
                return _fail(out)
            return {"ok": True,
                    "new": [(r["topic"], r["new"])
                            for r in out["new"]]}
        if act == "show":
            candidate = record_id or query
            out = paper_record_query(
                "show", record_id=candidate, home=home) \
                if candidate else {"ok": False}
            if not out.get("ok"):
                return {"ok": False,
                        "error": f"no stored record '{candidate}'"}
            return {"ok": True, "record": out["record"],
                    "reply": out["reply"]}
        if act == "search":
            out = paper_record_query("search", query=query,
                                     home=home, limit=5)
            if not out.get("ok"):
                if out.get("error_kind") == "bad_input":
                    return {"ok": False, "rows": [],
                            "note": "no topic given"}
                return {"ok": False, "rows": [],
                        "note": out.get("error")}
            return {"ok": True, "rows": out["rows"],
                    "note": out["note"]}
        # Historical fall-through: any other action word is a
        # record fetch of the query, exactly as before.
        if not query:
            return {"ok": False,
                    "error": "record needs a paper title or DOI"}
        out = paper_record_query("record", query=query, home=home)
        if not out.get("ok"):
            return {"ok": False, "error": out.get("error")}
        return {"ok": True, "record": out["record"],
                "reply": out["reply"], "note": out["note"]}
