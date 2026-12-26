"""Paper-reader tool: ``paper_reader`` — read a paper, explain it.

Devon hands over a paper (DOI, title, pasted text, or a local file)
and gets a plain-language explanation: what it asks, what it did,
what it found — every finding quoted verbatim from the paper — why
it matters, and the hard parts (equations, tables) unpacked into
named symbols and compared columns. She can ask questions against
the paper's own sentences, cite it in APA / MLA / Chicago / BibTeX,
and paraphrase a span more simply without losing a number or a
name. The tool is a thin surface over
:mod:`nomorals.research.paper_reader`, the SciSpace extension
beside the evidence, consensus, paper-graph and paper-record
organs — one research family, no second corpus. An unknown paper,
or a question the paper does not cover, is refused honestly —
nothing here is ever invented.

Wave 198 composes the organ into one validated query surface —
``paper_reader_query`` + ``format_paper_reader_query`` — for
endpoint / brain / plain-words parity. No second corpus or
store: status/home/actions/styles page the catalogues,
list/show/findings/questions page and read the stored readings
exactly, cite formats the stored record, and read/explain/ask/
paraphrase/explain_span run the organ's own paths (read and
explain-by-query ingest and store; ask logs the question).
Content actions are POST-only (pasted text, a question or a span
never rides a query string); cite needs only a reading_id and a
style, so it stays a GET read. Reads create nothing. All
validation runs before the store, the network or a file is
touched; an unknown reading is not_found, a question the paper
does not cover is refused, an unwritable store is unavailable,
and a dead paper source is upstream — never an invented finding,
quote or answer.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.paths import nm_home
from ..core.policy import Capability
from ..research.paper_reader import (
    CITATION_STYLES,
    READING_FILENAME,
    Explanation,
    PaperExplanation,
    PaperText,
    ask_paper,
    explain_span,
    format_citation,
    format_reading_reply,
    open_reading_store,
    paraphrase_span,
    read_paper,
)

__all__ = ["register", "PAPER_READER_QUERY_ACTIONS",
           "paper_reader_is_write", "paper_reader_query",
           "format_paper_reader_query"]


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    if settings is None:
        return None
    home = getattr(settings, "home_path", None) or getattr(
        settings, "home", None)
    return str(home) if home else None


def _llm_from_context(context: Any):
    """An LLM callable from the context router, or None.

    The extractive reading never needs a model; when the context
    carries a router, its complete() backs the plain-language
    rewording rung (still guarded by the number/name invariance
    check in the organ).
    """
    router = getattr(context, "router", None) if context else None
    if router is None:
        return None

    def _call(prompt: str) -> str:
        resp = router.complete(prompt)
        return getattr(resp, "text", "") or str(resp)

    return _call


# ── paper_reader_query: parity composition (Wave 198) ────────────
# Composes the paper-reader organ exactly — the same store,
# acquisition, explanation, ask, citation and paraphrase paths
# the brain tool and the plain-words hook drive. Validation
# (unknown action/style, bool/non-int paging, garbage-typed or
# irrelevant fields, a missing query/reading_id/question/text)
# runs before the store is opened, a file is stat-ed or any
# source is called.

PAPER_READER_QUERY_ACTIONS = (
    "status", "home", "actions", "styles", "list", "show",
    "findings", "questions", "cite", "explain", "ask",
    "paraphrase", "explain_span", "read")
_PR_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "readings": "list", "get": "show",
               "citation": "cite", "span": "explain_span"}
_PR_WRITE_ACTIONS = frozenset(
    ("read", "explain", "ask", "paraphrase", "explain_span"))
_PR_SOURCE = (
    "Devon paper-reader organ (nomorals.research.paper_reader — "
    "the SciSpace core beside the evidence, consensus, "
    "paper-graph and paper-record organs; a paper is read from "
    "its open-access or arXiv PDF, its abstract when no full text "
    "is open, pasted text or a local file, never a paywalled "
    "copy; every finding is quoted verbatim from the paper)")
_STYLE_NOTES = {
    "apa": "American Psychological Association — Author, A. "
           "(year). Title. Venue. DOI",
    "mla": "Modern Language Association — Author. \"Title.\" "
           "Venue, year, doi:…",
    "chicago": "Chicago author-date/bibliography — Author. "
               "\"Title.\" Venue (year). DOI",
    "bibtex": "BibTeX @article entry — author, title, journal, "
              "year, doi, url",
}
_CATALOGUE_ACTIONS = ("status", "home", "actions", "styles")


def paper_reader_is_write(action: Any) -> bool:
    """True when the action writes or carries content (POST-only):
    read/explain ingest a paper (pasted text never rides a query
    string) and store the reading, ask carries a question and
    logs it, paraphrase/explain_span carry the span text."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _PR_ALIASES.get(act, act) in _PR_WRITE_ACTIONS


def _pr_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "source": _PR_SOURCE,
            "reply": f"Paper reader: {message}", **extra}


def _pr_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _style_rows() -> list[dict[str, Any]]:
    return [{"name": name, "note": _STYLE_NOTES[name]}
            for name in CITATION_STYLES]


def _read_error_kind(message: str) -> str:
    lowered = message.lower()
    if "unavailable" in lowered or "could not read" in lowered:
        return "upstream"
    if "no readable text" in lowered or "has no readable" in lowered:
        return "refused"
    return "not_found"


def paper_reader_query(action: str = "status", *, query: str = "",
                       reading_id: str = "", question: str = "",
                       text: str = "", style: Any = None,
                       limit: Any = 20, offset: Any = 0,
                       home: Any = None, context: Any = None,
                       fetch_record: Any = None,
                       fetch_text: Any = None,
                       llm_fn: Any = None) -> dict[str, Any]:
    """Compose the paper reader exactly. ``limit``/``offset`` page
    every list with count/total/has_more and no repeat or skip.
    ``style`` (cite only) is apa, mla, chicago or bibtex, case
    aside; anything else is refused before the store is touched."""
    if action is not None and not isinstance(action, str):
        return _pr_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _PR_ALIASES.get(raw, raw)
    if action not in PAPER_READER_QUERY_ACTIONS:
        return _pr_err(
            f"unknown action {action!r} — one of "
            f"{', '.join(PAPER_READER_QUERY_ACTIONS)}",
            action=action)
    for name, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _pr_err(f"{name} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _pr_err("limit must be >= 1 and offset >= 0",
                       action=action)
    for name, value in (("query", query),
                        ("reading_id", reading_id),
                        ("question", question), ("text", text)):
        if value is not None and not isinstance(value, str):
            return _pr_err(f"{name} must be a string", action=action)
    query = (query or "").strip()
    reading_id = (reading_id or "").strip()
    question = (question or "").strip()
    text = (text or "").strip()
    if home is not None and not isinstance(home, (str, Path)):
        return _pr_err("home must be a string", action=action)
    for name, value in (("fetch_record", fetch_record),
                        ("fetch_text", fetch_text),
                        ("llm_fn", llm_fn)):
        if value is not None and not callable(value):
            return _pr_err(f"{name} must be callable", action=action)
    if style is None:
        style_word = "apa"
    elif isinstance(style, str) \
            and style.strip().lower() in CITATION_STYLES:
        style_word = style.strip().lower()
    else:
        return _pr_err(
            "unknown citation style — apa | mla | chicago | bibtex",
            action=action)

    # Field relevance: a field the action cannot use is refused by
    # name, never silently dropped.
    relevance = {
        "query": ("actions", "styles", "list", "findings",
                  "read", "explain"),
        "reading_id": ("show", "findings", "questions", "cite",
                       "explain", "ask", "explain_span"),
        "question": ("ask",),
        "text": ("paraphrase", "explain_span"),
    }
    given = {"query": query, "reading_id": reading_id,
             "question": question, "text": text}
    for name, actions in relevance.items():
        if given[name] and action not in actions:
            return _pr_err(
                f"{name} belongs to {'/'.join(actions)}; "
                f"{action} does not take it", action=action)
    if style is not None and action != "cite":
        return _pr_err(
            f"style belongs to cite; {action} does not take it",
            action=action)
    for name, value, actions in (
            ("fetch_record", fetch_record, ("read", "explain")),
            ("fetch_text", fetch_text, ("read", "explain")),
            ("llm_fn", llm_fn, ("read", "explain", "ask",
                                "paraphrase", "explain_span"))):
        if value is not None and action not in actions:
            return _pr_err(
                f"{name} belongs to {'/'.join(actions)}; "
                f"{action} does not take it", action=action)
    if action == "read" and not query:
        return _pr_err(
            "read needs query= a DOI, title, pasted text, or "
            "file path", action=action)
    if action == "explain" and bool(reading_id) == bool(query):
        return _pr_err(
            "explain needs exactly one of reading_id= a stored "
            "reading or query= a DOI or title", action=action)
    if action in ("show", "findings", "cite", "ask",
                  "explain_span") and not reading_id:
        return _pr_err(
            f"{action} needs reading_id= a stored reading id",
            action=action)
    if action == "ask" and not question:
        return _pr_err("ask needs question= a question about the "
                       "paper", action=action)
    if action == "paraphrase" and not text:
        return _pr_err("paraphrase needs text= the span to "
                       "simplify", action=action)
    if action == "explain_span" and not text:
        return _pr_err(
            "explain_span needs text= a span ref like "
            "'equation 1' or 'table 1'", action=action)

    home_path = (Path(home).expanduser() if home
                 else Path(_home_from_context(context)).expanduser()
                 if _home_from_context(context) else nm_home())
    store_file = home_path / "data" / READING_FILENAME
    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(PAPER_READER_QUERY_ACTIONS),
        "post_only": [a for a in PAPER_READER_QUERY_ACTIONS
                      if paper_reader_is_write(a)],
        "home": str(home_path), "source": _PR_SOURCE}

    def _catalogue(readings: int, questions: int,
                   fresh: bool = False):
        if action == "styles":
            rows = [r for r in _style_rows()
                    if not query or query.lower() in r["name"]]
        else:
            rows = [{"name": a, "write": paper_reader_is_write(a)}
                    for a in PAPER_READER_QUERY_ACTIONS
                    if not query or query.lower() in a]
        page, meta = _pr_page(rows, limit, offset)
        out = {**base, "catalogue": page, **meta,
               "readings": readings, "questions": questions,
               "styles": _style_rows(), "store": str(store_file)}
        if fresh:
            out["note"] = ("reads create nothing; nothing is "
                           "stored yet")
        out["reply"] = format_paper_reader_query(out)
        return out

    # Paraphrase is stateless: the store is never opened for it.
    if action == "paraphrase":
        result = paraphrase_span(text, llm_fn=llm_fn)
        if not result.get("ok"):
            return _pr_err(str(result.get("error")
                               or "nothing to paraphrase"),
                           action=action)
        out = {**base, "paraphrase": result["paraphrase"],
               "method": result["method"],
               "preserved": result["preserved"],
               "span": result["source"]}
        out["reply"] = format_paper_reader_query(out)
        return out

    needs_row = action in ("show", "findings", "cite", "ask",
                           "explain_span") or (
                               action == "explain" and reading_id)
    if not store_file.exists():
        # Reads on a fresh home create nothing.
        if action in _CATALOGUE_ACTIONS:
            return _catalogue(0, 0, fresh=True)
        if action == "list":
            out = {**base, "readings": [], "count": 0, "total": 0,
                   "has_more": False}
            out["reply"] = format_paper_reader_query(out)
            return out
        if action == "questions" and not reading_id:
            out = {**base, "questions": [], "count": 0, "total": 0,
                   "has_more": False}
            out["reply"] = format_paper_reader_query(out)
            return out
        if needs_row or action == "questions":
            return _pr_err(f"no stored reading {reading_id!r} — "
                           "read the paper first",
                           kind="not_found", action=action,
                           reading_id=reading_id)
        # read / explain-by-query fall through to the organ.

    corrupt_before = (len(list(store_file.parent.glob(
        f"{READING_FILENAME}.corrupt-*")))
        if store_file.parent.is_dir() else 0)
    try:
        store = open_reading_store(home_path)
    except (OSError, ValueError) as exc:
        return _pr_err(f"paper-reader store unavailable: {exc}",
                       kind="unavailable", action=action)
    quarantined = bool(getattr(store, "quarantined", "")) or (
        len(list(store_file.parent.glob(
            f"{READING_FILENAME}.corrupt-*"))) > corrupt_before
        if store_file.parent.is_dir() else False)
    if quarantined:
        base["store_quarantined"] = True
        base["note"] = ("the stored paper readings were corrupt; "
                        "the organ quarantined them aside and "
                        "re-seeded empty — nothing was silently "
                        "emptied")

    try:
        if action in _CATALOGUE_ACTIONS:
            out = _catalogue(len(store.list()),
                             len(store.questions()))
            if quarantined:
                out["store_quarantined"] = True
                out["note"] = base["note"]
                out["reply"] = format_paper_reader_query(out)
            return out
        if action == "list":
            rows = store.list()
            if query:
                needle = query.lower()
                rows = [r for r in rows
                        if needle in r["title"].lower()
                        or needle in r["reading_id"].lower()]
            page, meta = _pr_page(rows, limit, offset)
            out = {**base, "readings": page, **meta}
            out["reply"] = format_paper_reader_query(out)
            return out
        if action == "questions":
            if reading_id and store.get(reading_id) is None:
                return _pr_err(
                    f"no stored reading {reading_id!r} — read "
                    "the paper first", kind="not_found",
                    action=action, reading_id=reading_id)
            page, meta = _pr_page(store.questions(reading_id),
                                  limit, offset)
            out = {**base, "reading_id": reading_id,
                   "questions": page, **meta}
            out["reply"] = format_paper_reader_query(out)
            return out
        if action in ("read", "explain") and query:
            answer = read_paper(query, home=home_path,
                                fetch_record=fetch_record,
                                fetch_text=fetch_text,
                                llm_fn=llm_fn)
            if not answer.get("ok"):
                reason = str(answer.get("error")
                             or "paper read failed")
                return _pr_err(reason,
                               kind=_read_error_kind(reason),
                               action=action, query=query)
            stored = False
            try:
                stored = open_reading_store(home_path).get(
                    answer["reading_id"]) is not None
            except (OSError, ValueError):
                stored = False
            out = {**base, "reading_id": answer["reading_id"],
                   "paper": answer["paper"],
                   "explanation": answer["explanation"],
                   "note": answer.get("note") or "",
                   "stored": stored,
                   "reply": answer.get("reply")
                   or format_reading_reply(answer)}
            if not stored:
                out["note"] = (
                    f"{out['note']} — the reading could not be "
                    "stored, so ask/cite by id will not find it"
                ).strip(" —")
            out["reply"] = format_paper_reader_query(out)
            return out

        row = store.get(reading_id)
        if row is None:
            return _pr_err(
                f"no stored reading {reading_id!r} — read the "
                "paper first", kind="not_found", action=action,
                reading_id=reading_id)
        paper = PaperText.from_dict(row["paper"])
        explanation = PaperExplanation.from_dict(row["explanation"])
        rid = paper.paper_id or reading_id
        if action == "show":
            out = {**base, "reading_id": rid, "reading": row,
                   "paper": paper.to_dict(),
                   "explanation": explanation.to_dict(),
                   "saved_at": row.get("saved_at")
                   if isinstance(row.get("saved_at"), str) else "",
                   "reply": format_reading_reply(
                       {"ok": True, "reading_id": rid,
                        "paper": paper.to_dict(),
                        "explanation": explanation.to_dict()})}
            out["reply"] = format_paper_reader_query(out)
            return out
        if action == "explain":
            out = {**base, "reading_id": rid,
                   "paper": paper.to_dict(),
                   "explanation": explanation.to_dict(),
                   "reply": format_reading_reply(
                       {"ok": True, "reading_id": rid,
                        "paper": paper.to_dict(),
                        "explanation": explanation.to_dict()})}
            out["reply"] = format_paper_reader_query(out)
            return out
        if action == "findings":
            rows = [f.to_dict() for f in explanation.findings]
            if query:
                needle = query.lower()
                rows = [r for r in rows
                        if needle in r["statement"].lower()
                        or needle in r["quote"].lower()
                        or needle in r["section"].lower()]
            page, meta = _pr_page(rows, limit, offset)
            out = {**base, "reading_id": rid, "title": paper.title,
                   "findings": page, **meta}
            out["reply"] = format_paper_reader_query(out)
            return out
        if action == "cite":
            from ..research.paper_records import PaperRecord

            try:
                citation = format_citation(
                    PaperRecord.from_dict(row["paper"]), style_word)
            except ValueError as exc:
                return _pr_err(str(exc), kind="refused",
                               action=action, reading_id=rid)
            out = {**base, "reading_id": rid, "style": style_word,
                   "citation": citation}
            out["reply"] = format_paper_reader_query(out)
            return out
        if action == "ask":
            result = ask_paper(paper, question, llm_fn=llm_fn)
            if not result.get("ok"):
                return _pr_err(
                    str(result.get("error")
                        or "the paper does not cover that"),
                    kind="refused", action=action,
                    reading_id=rid, question=question,
                    quotes=result.get("quotes") or [])
            out = {**base, "reading_id": rid, "question": question,
                   "answer": result["answer"],
                   "quotes": result.get("quotes") or []}
            for key in ("sections", "confidence"):
                if key in result:
                    out[key] = result[key]
            try:
                store.log_question(rid, question, result["answer"])
            except OSError as exc:
                out["note"] = (f"the answer stands, but the "
                               f"question could not be logged: "
                               f"{exc}")
            out["reply"] = format_paper_reader_query(out)
            return out
        # explain_span
        result = explain_span(paper, text, llm_fn=llm_fn)
        if not result.get("ok"):
            return _pr_err(str(result.get("error")
                               or "no such span in this paper"),
                           kind="not_found", action=action,
                           reading_id=rid)
        part = result["explanation"]
        out = {**base, "reading_id": rid,
               "explanation": part.to_dict()
               if isinstance(part, Explanation) else part}
        out["reply"] = format_paper_reader_query(out)
        return out
    except OSError as exc:
        return _pr_err(f"paper-reader store unavailable: {exc}",
                       kind="unavailable", action=action)
    except ValueError as exc:
        return _pr_err(str(exc), action=action)
    except Exception as exc:  # noqa: BLE001 — named, never invented
        return _pr_err(f"paper reader failed: {exc}",
                       kind="upstream", action=action)


def format_paper_reader_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not isinstance(out, dict) or not out.get("ok"):
        error = out.get("error") if isinstance(out, dict) else None
        return f"Paper reader: {error or 'failed'}"
    action = out.get("action")
    lines: list[str] = []
    if action in _CATALOGUE_ACTIONS:
        lines.append(
            f"Paper reader: {out.get('readings')} reading(s) "
            f"stored, {out.get('questions')} question(s) asked.")
        lines.append("Styles:" if action == "styles"
                     else "Actions:")
        lines += [f"• {r['name']}"
                  + (" (write)" if r.get("write") else "")
                  + (f" — {r['note']}" if r.get("note") else "")
                  for r in out.get("catalogue") or []]
        lines.append(
            "Hand me a paper — a DOI, a title, pasted text or a "
            "file — and I explain it in plain words, every "
            "finding quoted verbatim; ask against it, cite it "
            "APA/MLA/Chicago/BibTeX, or paraphrase a span.")
    elif action == "list":
        lines.append(f"Paper readings ({out.get('total')}):")
        lines += [f"• {r['title'] or r['reading_id']}"
                  + (f" ({r['year']})" if r.get("year") else "")
                  + f" [{r['reading_id']}]"
                  for r in out.get("readings") or []]
        if not out.get("readings"):
            lines.append("None yet — read a paper first.")
    elif action in ("show", "explain", "read"):
        reply = str(out.get("reply") or "")
        if reply and "Provenance:" not in reply:
            lines.append(reply)
        elif reply:
            lines.append(reply.split("\nProvenance:")[0])
        if out.get("note"):
            lines.append(str(out["note"]))
    elif action == "findings":
        lines.append(
            f"Key findings of “{out.get('title')}” "
            f"({out.get('total')}), each quoted verbatim:")
        lines += [f"• “{r['quote']}” ({r['section']})"
                  for r in out.get("findings") or []]
        if not out.get("findings"):
            lines.append("No findings were extracted — nothing "
                         "was invented to fill the gap.")
    elif action == "questions":
        lines.append(f"Questions asked ({out.get('total')}):")
        lines += [f"• {r['question']} [{r['reading_id']}]"
                  for r in out.get("questions") or []]
        if not out.get("questions"):
            lines.append("None yet.")
    elif action == "cite":
        lines.append(f"Citation ({out.get('style')}):")
        lines.append(str(out.get("citation") or ""))
    elif action == "ask":
        lines.append(str(out.get("answer") or ""))
        lines += [f"  “{q}”" for q in out.get("quotes") or []]
        if out.get("note"):
            lines.append(str(out["note"]))
    elif action == "paraphrase":
        lines.append(str(out.get("paraphrase") or ""))
        if out.get("method") == "quoted":
            lines.append("(kept verbatim — a simpler version "
                         "would lose a number or a name)")
    elif action == "explain_span":
        part = out.get("explanation") or {}
        lines.append(
            f"{part.get('span_ref')} ({part.get('kind')}): "
            f"{part.get('plain_text')}")
        lines += [f"  “{q}”"
                  for q in part.get("grounded_quotes") or []]
    if out.get("has_more"):
        lines.append("…more — ask for the next page.")
    if out.get("note") and action in _CATALOGUE_ACTIONS:
        lines.append(str(out["note"]))
    lines.append(f"Provenance: {out.get('source')}")
    return "\n".join(line for line in lines if line)


def register(registry: Any) -> None:
    """Attach the ``paper_reader`` tool to a registry."""
    context = registry.context

    @registry.register(
        "paper_reader",
        description=(
            "Paper reader — read a paper and explain it in plain "
            "language (SciSpace core). Give it a paper (DOI, title, "
            "pasted text, or a local file path) and get what it asks, "
            "what it did, what it found — every finding quoted "
            "verbatim from the paper — why it matters, and the hard "
            "parts (equations, tables) unpacked. action=<read|explain|"
            "ask|cite|paraphrase|explain_span|list|show>; read takes "
            "query=<DOI, title, pasted text, or file path>; explain "
            "takes reading_id=<id from a previous read> or "
            "query=<paper>; ask takes reading_id=<id> and "
            "question=<question>; cite takes reading_id=<id> and "
            "style=<apa|mla|chicago|bibtex>; paraphrase takes "
            "text=<span to simplify>; explain_span takes "
            "reading_id=<id> and text=<equation 1|table 1>; show "
            "takes reading_id=<id>. An unknown paper, or a question "
            "the paper does not cover, is refused honestly — no "
            "finding, quote, or answer is ever invented. Returns ok, "
            "reading_id, explanation, reply, or error."
        ),
        capability=Capability.NET_OUT,
    )
    def paper_reader_tool(
        query: str = "",
        action: str = "read",
        reading_id: str = "",
        question: str = "",
        style: str = "apa",
        text: str = "",
    ) -> dict[str, Any]:
        # The brain tool drives the same composed query as the
        # endpoint and plain words — one surface, no second path.
        # Its historical shapes and messages are preserved below.
        if action is not None and not isinstance(action, str):
            return {"ok": False, "error": "action must be a string"}
        for name, value in (("query", query),
                            ("reading_id", reading_id),
                            ("question", question),
                            ("style", style), ("text", text)):
            if value is not None and not isinstance(value, str):
                return {"ok": False,
                        "error": f"{name} must be a string"}
        act = str(action or "read").strip().lower()
        home = _home_from_context(context)
        llm_fn = _llm_from_context(context)
        query = (query or "").strip()
        reading_id = (reading_id or "").strip()
        question = (question or "").strip()
        text = (text or "").strip()

        def _subset(out: dict[str, Any], keys: tuple) -> dict[str, Any]:
            return {k: out[k] for k in keys if k in out}

        if act == "list":
            out = paper_reader_query("list", home=home,
                                     limit=1000000)
            if not out.get("ok"):
                return {"ok": False, "error": out.get("error"),
                        "error_kind": out.get("error_kind")}
            return {"ok": True, "readings": out["readings"]}
        if act == "show":
            candidate = reading_id or query
            out = paper_reader_query(
                "show", reading_id=candidate, home=home) \
                if candidate else {"ok": False}
            if not out.get("ok"):
                return {"ok": False,
                        "error": f"no stored reading '{candidate}'"}
            shown = dict(out["reading"])
            shown["ok"] = True
            shown["reply"] = out["reply"]
            return shown
        if act == "paraphrase":
            span = text or query
            if not span:
                return {"ok": False,
                        "error": "nothing to paraphrase"}
            out = paper_reader_query("paraphrase", text=span,
                                     home=home, llm_fn=llm_fn)
            if not out.get("ok"):
                return {"ok": False, "error": out.get("error")}
            return {"ok": True, "paraphrase": out["paraphrase"],
                    "method": out["method"],
                    "preserved": out["preserved"],
                    "source": out["span"]}
        if act == "cite":
            candidate = reading_id or query
            out = paper_reader_query(
                "cite", reading_id=candidate, style=style,
                home=home) if candidate else {"ok": False,
                                              "error_kind":
                                              "not_found"}
            if not out.get("ok"):
                if out.get("error_kind") == "not_found":
                    return {"ok": False,
                            "error": f"no stored reading "
                                     f"'{candidate}' — read the "
                                     "paper first"}
                return {"ok": False, "error": out.get("error")}
            return {"ok": True, "citation": out["citation"]}
        if act == "explain":
            candidate = reading_id or query
            if candidate:
                out = paper_reader_query(
                    "explain", reading_id=candidate, home=home,
                    llm_fn=llm_fn)
                if out.get("ok"):
                    return _subset(
                        out, ("ok", "reading_id", "paper",
                              "explanation", "reply"))
            if not query:
                return {"ok": False,
                        "error": "explain needs reading_id=<id> or "
                                 "query=<DOI or title>"}
            out = paper_reader_query("explain", query=query,
                                     home=home, llm_fn=llm_fn)
            if not out.get("ok"):
                return {"ok": False, "error": out.get("error")}
            return _subset(out, ("ok", "reading_id", "paper",
                                 "explanation", "note", "reply"))
        if act == "ask":
            if not question:
                shown = paper_reader_query(
                    "show", reading_id=reading_id, home=home) \
                    if reading_id else {"ok": False}
                if not shown.get("ok"):
                    return {"ok": False,
                            "error": f"no stored reading "
                                     f"'{reading_id}' — read the "
                                     "paper first"}
                return {"ok": False,
                        "error": "ask needs a question",
                        "quotes": []}
            out = paper_reader_query(
                "ask", reading_id=reading_id, question=question,
                home=home, llm_fn=llm_fn)
            if not out.get("ok"):
                if out.get("error_kind") == "not_found":
                    return {"ok": False,
                            "error": f"no stored reading "
                                     f"'{reading_id}' — read the "
                                     "paper first"}
                return {"ok": False, "error": out.get("error"),
                        "quotes": out.get("quotes") or []}
            return _subset(out, ("ok", "answer", "quotes",
                                 "sections", "confidence"))
        if act == "explain_span":
            span = text or query
            if not span:
                shown = paper_reader_query(
                    "show", reading_id=reading_id, home=home) \
                    if reading_id else {"ok": False}
                if not shown.get("ok"):
                    return {"ok": False,
                            "error": f"no stored reading "
                                     f"'{reading_id}' — read the "
                                     "paper first"}
                return {"ok": False,
                        "error": "explain_span needs a span ref "
                                 "like 'equation 1' or 'table 1'"}
            out = paper_reader_query(
                "explain_span", reading_id=reading_id, text=span,
                home=home, llm_fn=llm_fn)
            if not out.get("ok"):
                if out.get("error_kind") == "not_found" \
                        and "no stored reading" in str(
                            out.get("error")):
                    return {"ok": False,
                            "error": f"no stored reading "
                                     f"'{reading_id}' — read the "
                                     "paper first"}
                return {"ok": False, "error": out.get("error")}
            return {"ok": True,
                    "explanation": Explanation.from_dict(
                        out["explanation"])}
        if act != "read":
            raise ValueError(
                f"unknown paper_reader action “{act}” — "
                "read|explain|ask|cite|paraphrase|explain_span|"
                "list|show")
        if not query:
            return {"ok": False,
                    "error": "read needs a paper DOI, title, pasted "
                             "text, or file path"}
        out = paper_reader_query("read", query=query, home=home,
                                 llm_fn=llm_fn)
        if not out.get("ok"):
            return {"ok": False, "error": out.get("error")}
        return _subset(out, ("ok", "reading_id", "paper",
                             "explanation", "note", "reply"))
