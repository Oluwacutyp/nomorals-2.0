"""RuntimeSearchMixin: PartnerRuntime command group (search)."""

from __future__ import annotations

import os
import re
import threading
import time
from .failures import record_failure

#: Chars of chapter text per reading-pager page (the menu session's
#: 3200-char page budget, minus headroom for the header/footer and
#: the send funnel's stamp).
READING_PAGE_CHARS = 3000


def _reading_pager_ok(chat_key: str) -> bool:
    """True when this chat's surface can hold the live reading pager:
    in-place text edit, per the platform limits — and never
    WhatsApp (its edit verb is text-only, so its keyboard cannot
    follow the page; the menu session sets the same precedent).
    Everywhere else, reading falls back to the chunked send — the
    honest buttonless/no-edit degradation, never a fake pager."""
    platform = (chat_key or "").partition(":")[0].strip().lower()
    if platform in ("whatsapp", "wa"):
        return False
    try:
        from ...social.chat.platform_limits import for_platform

        limits = for_platform(platform)
    except Exception:  # noqa: BLE001 - unknown platform: no pager
        return False
    # Native keyboards are NOT required (buttons everywhere,
    # 2026-12-12; output_router.transport_caps is the same rule):
    # a surface without them — the Telegram userbot — renders
    # authored buttons as tappable action lines, so gating on
    # supports_buttons silently dropped the pager's verbs there.
    # What the pager truly needs is in-place text edit.
    return bool(limits is not None and limits.supports_text_edit)


def _page_ref(kind: str, slug: str) -> str:
    """The story reference a pager callback can carry: the full slug
    when ``<kind> page <slug> 888 888`` fits Telegram's 47-byte
    callback budget, else a 24-char prefix — which
    :meth:`StoryReader.resolve_slug` resolves as a unique prefix,
    exactly like a typed reference."""
    if len(f"{kind} page {slug} 888 888".encode()) <= 47:
        return slug
    return slug[:24]


def _novel_engine(context):
    """The novel-continuation engine, imported lazily (patchable in
    tests as ``runtime_search._novel_engine``).  Raises ImportError
    while the engine module is absent — callers fall back to the
    legacy reader/continuer paths then."""
    from ...books.novel_engine import NovelEngine

    return NovelEngine(context)


def _literary_house(context):
    """The literary house, imported lazily (patchable in tests as
    ``runtime_search._literary_house``)."""
    from ...books.literary_house import LiteraryHouse

    return LiteraryHouse(context)


def _novel_ref(slug: str, prefix: str, suffix: str = "") -> str:
    """Slug reference that keeps ``prefix + ref + suffix`` inside
    Telegram's 47-byte callback budget: the full slug when it fits,
    else a prefix (resolved as a unique slug prefix downstream,
    exactly like :func:`_page_ref`)."""
    slug = str(slug or "")
    budget = 47 - len(prefix.encode()) - len(suffix.encode())
    if len(slug.encode()) <= budget:
        return slug
    return slug[:max(0, budget)]


def _novel_btn(label: str, data: str):
    """One button, or None when its callback exceeds 47 bytes —
    omitted, never truncated into a different command."""
    if len(data.encode()) > 47:
        return None
    return (label, data)


def _novel_rows(*rows) -> list:
    return [[b for b in row if b] for row in rows
            if any(b for b in row)]


def _copy(cmd: str) -> str:
    """One command as its own copyable code span (owner rule:
    every command in a system message individually copyable)."""
    return f"`{str(cmd).replace('`', '')}`"


def _novel_section(text: str) -> str:
    from ...social.chat.design import surface_section

    return surface_section("novel", text)


#: The six novel modes (owner taxonomy): how a continuation relates
#: to the original.  Exact chat command per mode:
#: ``/novel continue <slug> [n] <mode>``; set standing mode with
#: ``/novel mode <slug> <mode>``.
NOVEL_MODES = (
    ("continue_ongoing", "Continue ongoing",
     "keep pace with the still-running original"),
    ("sequel", "Sequel",
     "a new story after the original's end"),
    ("original_ending", "Original ending",
     "finish an original story to its ending"),
    ("original_unending", "Original unending",
     "an original story that never has to end"),
    ("continue_unending", "Continue unending",
     "continue past the end, indefinitely"),
    ("extended_ending", "Extended ending",
     "stretch the ending further than the author took it"),
)
_NOVEL_MODE_IDS = frozenset(m[0] for m in NOVEL_MODES)
_LEGACY_WRITE_MODES = frozenset({"chapter", "arc", "complete",
                                 "unending"})


def _style_text(ch: dict) -> str:
    """Style score + before/after for a delivered chapter, where
    the engine reports them (chapter dict or its QA dict)."""
    qa = ch.get("qa") if isinstance(ch.get("qa"), dict) else {}
    score = ch.get("style_score", qa.get("style_score",
                                         qa.get("style")))
    before = ch.get("style_before", qa.get("style_before"))
    after = ch.get("style_after", qa.get("style_after"))
    ba = ch.get("before_after") or qa.get("before_after")
    if isinstance(ba, dict):
        before = ba.get("before", before)
        after = ba.get("after", after)
    bits = []
    if score is not None and not isinstance(score, dict):
        bits.append(f"style {score}")

    def _metric(val, key):
        return val.get(key) if isinstance(val, dict) else val

    for key, label in (("sentence_len_mean", "sentence"),
                       ("dialogue_ratio", "dialogue")):
        b, a = _metric(before, key), _metric(after, key)
        if b is not None and a is not None and b != a:
            bits.append(f"{label} {b} → {a}")
    if not bits and before is not None and after is not None \
            and not isinstance(before, dict):
        bits.append(f"style {before} → {after}")
    human_b = qa.get("human_before")
    human_a = qa.get("human_after")
    hb = human_b.get("score") if isinstance(human_b, dict) else human_b
    ha = human_a.get("score") if isinstance(human_a, dict) else human_a
    if hb is not None and ha is not None and hb != ha:
        bits.append(f"human-likeness {hb} → {ha}")
    deviations = qa.get("style_deviations")
    if deviations:
        bits.append(f"{len(deviations)} style deviation(s)")
    return " · ".join(bits)


def _qa_text(qa) -> str:
    if not qa:
        return "not scored"
    if isinstance(qa, dict):
        verdict = qa.get("verdict") or qa.get("status") or ""
        scores = qa.get("scores") if isinstance(
            qa.get("scores"), dict) else {}
        score = qa.get("score", scores.get("overall"))
        bits = [str(verdict)] if verdict else []
        if score is not None:
            bits.append(f"score {score}")
        if qa.get("passed") is not None:
            bits.append("passed" if qa["passed"] else "needs rework")
        for key, label in (("human_likeness", "human-likeness"),
                           ("humanlikeness", "human-likeness"),
                           ("tension", "tension"),
                           ("style_score", "style"),
                           ("style", "style")):
            val = qa.get(key, scores.get(key))
            if isinstance(val, dict):
                val = val.get("score")
            if val is not None:
                bits.append(f"{label} {val}")
        return " · ".join(bits) or str(qa)[:80]
    return str(qa)[:80]


def _brief_lines(briefs, *, limit: int = 60) -> list:
    """Arc/outline briefs (list of dicts or strings) as lines."""
    lines = []
    for i, b in enumerate(list(briefs or [])[:limit], 1):
        if isinstance(b, dict):
            num = b.get("number") or b.get("chapter") or b.get("n") or i
            title = b.get("title") or b.get("name") or ""
            body = (b.get("summary") or b.get("brief") or b.get("beat")
                    or b.get("description") or "")
            head = f"  ch {num}" + (f" — {title}" if title else "")
            lines.append(head + (f": {body}" if body else ""))
        else:
            lines.append(f"  {i}. {b}")
    return lines


def _outline_lines(outline) -> list:
    """A plan_completion outline dict, rendered defensively: its
    summary, then arcs/chapters/briefs whichever shape it carries."""
    if not isinstance(outline, dict):
        return [f"  {outline}"] if outline else []
    lines = []
    for key in ("summary", "premise", "ending", "direction"):
        if outline.get(key):
            lines.append(f"  {key}: {outline[key]}")
    for key in ("arcs", "chapters", "briefs", "outline", "beats"):
        items = outline.get(key)
        if isinstance(items, list) and items:
            lines.append(_novel_section(key))
            for item in items:
                if isinstance(item, dict) and isinstance(
                        item.get("briefs") or item.get("chapters"), list):
                    name = item.get("title") or item.get("name") or "arc"
                    lines.append(f"  ▸ {name}")
                    lines.extend("  " + ln for ln in _brief_lines(
                        item.get("briefs") or item.get("chapters")))
                else:
                    lines.extend(_brief_lines([item]))
    if not lines:
        lines = [f"  {k}: {v}" for k, v in outline.items()
                 if not isinstance(v, (dict, list))]
    return lines


def _chapter_actionable(*, kind: str, slug: str, title: str,
                        chapter: int, chapter_title: str, text: str,
                        page: int, total_chapters: int,
                        has_next: bool, session: str, edit: bool):
    """One page of a chapter as a live-session render (the paging
    law: ONE message, Next/Prev buttons, edited in place — never an
    (n/m) chunk dump).  Buttons ride the control grammar of the
    owning command (``<kind> page …`` / ``<kind> read …``), so a tap
    re-enters the same handler that authored the page."""
    from ...social.chat.chunking import chunk_message
    from ...social.chat.tgbot_buttons import actionable

    pages = chunk_message(text or "", max_text=READING_PAGE_CHARS) or [""]
    page = min(max(1, int(page or 1)), len(pages))
    ref = _page_ref(kind, slug)
    head = f"📖 {title} — chapter {chapter}"
    if chapter_title and chapter_title != f"Chapter {chapter}":
        head += f" · {chapter_title}"
    foot = (f"— page {page} of {len(pages)} · chapter {chapter} "
            f"of {total_chapters or '?'} —")
    rows: list = []
    nav: list = []
    if page > 1:
        nav.append(("◀ Prev", f"{kind} page {ref} {chapter} {page - 1}"))
    if page < len(pages):
        nav.append(("Next ▶", f"{kind} page {ref} {chapter} {page + 1}"))
    if nav:
        rows.append(nav)
    chrow: list = []
    if chapter > 1:
        chrow.append((f"⏮ ch {chapter - 1}",
                      f"{kind} read {ref} {chapter - 1}"))
    if has_next:
        chrow.append((f"ch {chapter + 1} ⏭",
                      f"{kind} read {ref} {chapter + 1}"))
    if chrow:
        rows.append(chrow)
    return actionable(f"{head}\n\n{pages[page - 1]}\n\n{foot}", rows,
                      session=session, session_edit=edit)


def _read_epub_bytes(manifest, text: str) -> bytes:
    """The /read EPUB rendition of a routed text, built by the
    shipped /books export generator (``books.forge.epub_from_chapters``)
    from the routed document's own manifest: the completeness line
    plus the resolved brand line on the title page, the manifest's
    revision + completeness stamps in the OPF metadata — the same
    branding a followed story's export carries, because it is the
    same generator fed the same way.  The routed text is a single
    segment, so it rides as the book's one chapter, whole."""
    from ...books.forge import _epub_stamp_meta, epub_from_chapters
    from ...core.branding import resolve_brand_mark
    from ...core.edition import completeness_line

    line = completeness_line(manifest)
    mark = resolve_brand_mark(manifest.presentation.brand_policy)
    front_note = line if mark is None else f"{line} {mark.text}."
    title = manifest.title or "Long output"
    fingerprint = manifest.document_id.split(":", 1)[-1]
    return epub_from_chapters(
        slug=f"read-{fingerprint}", title=title,
        chapters=[(1, title, (text or "").strip(), "")],
        front_note=front_note,
        extra_meta=_epub_stamp_meta(manifest))


def _search_private_audience(message, is_operator) -> bool:
    """Private audience for federated search (claim #16 rule):
    owner identity AND a DM room. Owner-in-group, stranger DM,
    and absent message are all restricted (fail closed)."""
    if message is None:
        return False
    chat = getattr(message, "chat", None)
    return bool(is_operator
                and str(getattr(chat, "kind", "") or "") == "dm")


class RuntimeSearchMixin:
    """RuntimeSearchMixin for :class:`PartnerRuntime`."""

    @staticmethod
    def _ref_from_key(key: str):
        """ChatRef for a ``platform:chat_id`` key. Defined here as
        well as on PartnerRuntime so the mixin stands alone (its
        novel/book surfaces call it); identical construction."""
        from ...social.chat.base import ChatRef

        plat, _, cid = (key or "").partition(":")
        return ChatRef(platform=plat or "local", chat_id=cid or key)

    def _control_search(self, tail: str, mode: str, chat_key: str,
                        message=None) -> str:
        from ..features import feature_enabled
        from ..power import power_mode_for
        from ..search.engine import SearchEngine

        if not feature_enabled(self.context, "search"):
            return "search is off. turn it on: /features search on"
        refusal = self._offline_feature_refusal("web_search")
        if refusal:
            return refusal
        query = (tail or "").strip()
        if not query:
            return ("usage: /search <what to research>\n"
                    "`/search all <query>` — federated: memory, books, "
                    "wisdom, docs, code, web\n"
                    "`/search local <query>` — federated, local sources "
                    "only\n"
                    "`/search status` — which backends are configured")
        # Federated sub-verbs (queue #8): /search was web-research
        # only while the federated layer was CLI/API-only. Exact
        # single-word status/sources/backends + all/local prefixes;
        # anything else keeps the historic research behaviour.
        if mode == "quick":
            low = query.lower()
            if low in ("status", "sources", "backends"):
                from ...search.status import (
                    render_search_status, search_status)
                return render_search_status(search_status(self.context))
            for prefix, local_only in (("all ", False), ("local ", True)):
                if low.startswith(prefix) and query[len(prefix):].strip():
                    is_operator = bool(
                        message is not None
                        and self._is_operator(message))
                    return self._control_search_federated(
                        query[len(prefix):].strip(),
                        local_only=local_only,
                        private_audience=_search_private_audience(
                            message, is_operator))
        if mode == "deep" and not power_mode_for(self.context).active:
            return "deep research is a power-mode capability: /power on <key> first"
        chat = self._ref_from_key(chat_key)
        try:
            # Format sweep phase 3: the start note is sent directly,
            # so it wears the frame here.
            from ...social.chat.design import frame_command_reply as _frame_note

            self.gateway.send(chat.platform, chat,
                              _frame_note(
                                  f"⏳ {mode} research: {query[:80]}\nthis takes a moment — the report comes right here.",
                                  "search"))
        except Exception as exc:  # noqa: BLE001 - progress note is best-effort
            record_failure("runtime_search._control_search", exc)
        started = time.monotonic()
        try:
            report = SearchEngine(self.context).run(query, mode=mode,
                                                    pages=8 if mode == "deep" else 3)
        except Exception as exc:  # noqa: BLE001
            return f"search failed: {exc}"
        elapsed = time.monotonic() - started
        text = self._format_search_report(report, query, mode, elapsed)
        return self._send_long_checked(
            chat.platform, chat, text,
            title="search", frame_title="search")  # report already delivered in chunks

    def _control_search_federated(self, query: str, *,
                                  local_only: bool = False,
                                  private_audience: bool = False) -> str:
        """Federated search surface: everything Devon knows, fused,
        with skipped sources named — never silent. ``search`` is a
        public command, so the room's audience decides: restricted
        rooms get public sources only, private sources named
        skipped ``audience_restricted`` (claim #16 sibling)."""
        from ...search.federated import federated_search
        from ...search.sources import valid_source_names

        sources = None
        if local_only:
            sources = [n for n in valid_source_names()
                       if not n.startswith(("web_", "osint_"))]
        try:
            resp = federated_search(
                query, context=self.context, sources=sources, limit=10,
                audience=("private" if private_audience
                          else "restricted"))
        except Exception as exc:  # noqa: BLE001
            return f"federated search failed: {exc}"
        lines = [f"🔎 {'local' if local_only else 'federated'} "
                 f"search: {query[:90]}"]
        if resp.hits:
            for hit in resp.hits:
                lines.append(
                    f"  [{hit.source}/{hit.type} {hit.score:.2f}] "
                    f"{hit.title[:90]}")
                if hit.snippet:
                    lines.append(f"      {hit.snippet[:180]}")
        else:
            lines.append("  no matches")
        searched = ", ".join(resp.sources_searched) or "(none)"
        lines.append(f"searched: {searched}")
        if resp.sources_skipped:
            # Audience-restricted skips are always named in full;
            # other skips keep the historic six-entry cap.
            restricted = [(k, v) for k, v in
                          resp.sources_skipped.items()
                          if str(v).startswith("audience_restricted")]
            other = [(k, v) for k, v in
                     resp.sources_skipped.items()
                     if not str(v).startswith("audience_restricted")]
            skipped = "; ".join(
                f"{k} ({v})" for k, v in restricted + other[:6])
            lines.append(f"skipped: {skipped}")
        lines.append("`/search status` · `/search local <query>` · "
                     "`/search <query>` for web research")
        return "\n".join(lines)

    @staticmethod
    def _format_search_report(report: dict, query: str, mode: str, elapsed: float) -> str:
        pages_read = report.get("pages_read") or []
        n_pages = len(pages_read) if isinstance(pages_read, list) else int(pages_read or 0)
        sub_queries = report.get("sub_queries") or []
        lines = [
            f"🔎 {mode} research: {query[:90]}",
            f"({n_pages} pages read · {elapsed:.0f}s · "
            f"{'model-sourced' if report.get('model_summary') else 'extractive'} summary)",
        ]
        if len(sub_queries) > 1:
            lines.append("sub-queries: " + " | ".join(s[:48] for s in sub_queries[:5]))
        summary = str(report.get("summary") or "").strip()
        if summary:
            lines.append("")
            lines.append(summary)
        # Format sweep correction (owner, 2026-12-06 — per-surface
        # fonts): the source list wears the SEARCH surface's own
        # section header, like every other report's sections — the
        # frame above it is the command head, this is the body's
        # own section.
        from ...social.chat.design import surface_section as _section

        numbered = report.get("sources")
        if numbered:
            lines.append("")
            lines.append(_section("search", "sources"))
            for s in numbered[:8]:
                title = (s.get("title") or "").strip()
                lines.append(f"  [{s.get('n')}] {title[:70]}\n      {s.get('url')}")
        else:
            sources = report.get("results") or []
            if sources:
                lines.append("")
                lines.append(_section("search", "main sources"))
                for s in sources[:6]:
                    lines.append(f"  • {s.get('title') or s.get('url')}\n    {s.get('url')}")
        return "\n".join(lines)

    def _control_search_leads(self) -> str:
        from ..features import feature_enabled
        from ..search.engine import SearchEngine

        if not feature_enabled(self.context, "search"):
            return "search is off. turn it on: /features search on"
        refusal = self._offline_feature_refusal("web_search")
        if refusal:
            return refusal
        try:
            leads = SearchEngine(self.context).leads()
        except Exception as exc:  # noqa: BLE001
            return f"leads research failed: {exc}"
        if not leads:
            return ("no leads surfaced (endpoints may be unreachable from here).\n"
                    "try again later, or /search <platform> to check one directly.")
        lines = [f"legit paid-task platforms — {len(leads)} (research report, pick one you trust):"]
        for lead in leads[:12]:
            lines.append(f"  • {lead.get('title') or lead.get('domain')} — {lead.get('url')}")
        lines.append("")
        lines.append("to try one: /trial start <name>")
        return "\n".join(lines)

    def _control_search_hist(self, arg: str) -> str:
        from ..features import feature_enabled
        from ..search.engine import SearchEngine

        if not feature_enabled(self.context, "search"):
            return "search is off. turn it on: /features search on"
        limit = int(arg) if arg.isdigit() else 5
        rows = SearchEngine(self.context).history(limit)
        if not rows:
            return "no research runs yet."
        lines = [f"recent research ({len(rows)}):"]
        for row in rows:
            when = time.strftime("%m-%d %H:%M", time.localtime(row.get("created_at", 0)))
            lines.append(f"  {when}  {row.get('mode', 'quick')}  {str(row.get('query', ''))[:60]}")
        return "\n".join(lines)

    # ── BookForge ────────────────────────────────────────────────────────────
    def _books_status_reply(self, kind: str = "book",
                            extra_lines: list | None = None):
        """The standalone books status as a designed, buttoned reply
        — /book caps, bare /book status and /novel caps all render
        the ONE report (books.standalone), so they cannot disagree.
        Buttons correspond to the commands the render names."""
        from ...books.standalone import books_status, render_books_status
        from ...social.chat.tgbot_buttons import actionable

        text = render_books_status(books_status(self.context))
        if extra_lines:
            text += "\n" + "\n".join(extra_lines)
        rows = _novel_rows(
            [_novel_btn("📚 Books", "book list"),
             _novel_btn("📖 Following", "book following")],
            [_novel_btn("🔎 Sources", "books sources"),
             _novel_btn("🏛 Library", "books library")],
            [_novel_btn("🎛 Caps", f"{kind} caps"),
             _novel_btn("🏠 Home", "menu")])
        return actionable(text, rows)

    def _control_book(self, tail: str, chat_key: str,
                      message=None) -> str:
        """/book <topic> [chapters] — writes a real book in the background and
        sends the finished PDF to this chat when done.  Also: list / status /
        build / send for books already on disk."""
        from ...books import BookForge
        from ...books.model import BookError, slugify

        query = (tail or "").strip()
        parts = query.split()
        verb = parts[0].lower() if parts else ""

        def _one_line(slug: str) -> str:
            try:
                b = forge.load(slug)
                return (f"  {slug} — {b.status} · {b.chapters_written}/{len(b.chapters)} ch · "
                        f"{b.total_words} words")
            except Exception as exc:  # noqa: BLE001
                record_failure("runtime_search._one_line", exc)
                return f"  {slug}"

        try:
            forge = BookForge(self.context)
        except Exception as exc:  # noqa: BLE001
            return f"book system failed: {exc}"

        try:
            if verb == "list" or not verb:
                books = forge.list_books()
                unreadable = forge.last_list_unreadable
                if not books:
                    if unreadable:
                        return (f"no readable books — {unreadable} book(s) on disk are"
                                " unreadable (corrupt book.json).")
                    return "no books yet. /book <topic> [chapters] writes one and sends the pdf."
                lines = ["books:"]
                for b in books:
                    lines.append(f"  {b['slug']} — {b['status']} · {b['written']}/{b['chapters']} ch · "
                                 f"{b['words']} words")
                if unreadable:
                    lines.append(f"  ({unreadable} book(s) on disk unreadable"
                                 " — corrupt book.json)")
                lines.append("\n/book status [slug] for details · /book build <slug> for the pdf")
                return "\n".join(lines)

            if verb == "caps":
                return self._books_status_reply("book")

            if verb == "status":
                if len(parts) > 1:
                    return _one_line(parts[1])
                books = forge.list_books()
                lines = [_novel_section("authored books")]
                if not books and forge.last_list_unreadable:
                    # Corrupt-only store is not absence (395): say so
                    # in the same words the list verb uses.
                    lines.append(
                        f"no readable books — "
                        f"{forge.last_list_unreadable} book(s) on disk "
                        f"are unreadable (corrupt book.json).")
                elif not books:
                    lines.append("no authored books on disk yet:")
                    lines.append(_copy("/book <topic> [chapters]"))
                lines += [f"{b['slug']} — {b['status']} · {b['written']}/{b['chapters']} ch · "
                          f"{b['words']} words" for b in books]
                if books and forge.last_list_unreadable:
                    lines.append(f"  ({forge.last_list_unreadable} book(s) on disk"
                                 " unreadable — corrupt book.json)")
                return self._books_status_reply("book",
                                                extra_lines=lines)

            if verb == "build":
                if len(parts) < 2:
                    return "usage: /book build <slug>"
                r = forge.build(parts[1])
                l3 = r.get("l3_report") or {}
                l3_line = ""
                if isinstance(l3, dict) and "critique" in l3:
                    counts = (l3.get("coherence") or {}).get("counts", {})
                    l3_line = (f"\nL3 review: "
                               f"{l3['critique'].get('verdict', '?')} · "
                               f"{counts.get('total', 0)} coherence findings "
                               f"({counts.get('contradictions', 0)} "
                               "contradictions)")
                return (f"built {r['slug']}: {r['pages']} pages · {r['pdf_bytes']} bytes\n"
                        f"{r['pdf']}{l3_line}")

            if verb == "send":
                if len(parts) < 4:
                    return "usage: /book send <slug> <platform> <chat_id>"
                r = forge.send(parts[1], parts[2], parts[3])
                return f"sent {r['slug']} to {parts[2]}:{parts[3]}"

            if verb == "sources":
                from ...books.descriptors import list_sources
                lines = ["story sources (legal first, licence on every row):"]
                for s in list_sources():
                    mark = "✓" if s["verified"] else "?"
                    lines.append(
                        f"  {mark} {s['id']} — {s['rights_class']} — "
                        f"{s['licence']}"
                        + (" (needs API key)" if s["requires_key"] else ""))
                lines.append("\n/books read <url|slug> [n] follows + reads; "
                             "/books part <slug> turns the page where buttons can't; "
                             "/books contents <slug> lists chapters; "
                             "/books export <slug> [pdf|epub|html] exports the "
                             "held chapters as a stamped file; "
                             "/books continue <slug> [n] continues in its voice")
                return "\n".join(lines)

            if verb == "library":
                # /books library — the central library view (gapfix74):
                # the help text always advertised it, but the verb fell
                # through to the write-a-book path. Same museum_library
                # tool /library uses, so the two can never disagree.
                outcome = self._owner_tool_call(
                    "museum_library", action="shelves")
                if not outcome.ok:
                    return ("library failed: "
                            f"{getattr(outcome.error, 'message', outcome.error)}")
                return str((outcome.value or {}).get("card_text")
                           or "library is empty")

            if verb == "export":
                # /books export <slug> [pdf|epub|html] — export a
                # FOLLOWED story from its locally held chapters
                # (Doc 16 P5): the file is built through the story's
                # manifest, carries its revision + declared
                # completeness, and declares any missing chapters
                # instead of inventing them.  Authored books export
                # through /book build — this verb is stories only.
                from pathlib import Path as _Path

                from ...books.reader import ReaderError, StoryReader
                if len(parts) < 2:
                    return "usage: /books export <slug> [pdf|epub|html]"
                fmt = parts[2].lower() if len(parts) > 2 else "pdf"
                if fmt not in ("pdf", "epub", "html"):
                    return ("usage: /books export <slug> [pdf|epub|html]"
                            " — formats: pdf, epub, html")
                reader = StoryReader(self.context)
                try:
                    r = reader.export_story(parts[1], fmt)
                except ReaderError as exc:
                    return f"📕 export refused: {exc}"
                except Exception as exc:  # noqa: BLE001 - chat surface
                    record_failure("runtime_search._control_book.export",
                                   exc)
                    return f"📕 export failed: {exc}"
                chat = self._ref_from_key(chat_key)
                name = _Path(r["path"]).name
                result = self.gateway.send_file(
                    chat.platform, chat, r["path"],
                    caption=f"📕 {r['title']} — {r['completeness_line']}",
                    name=name)
                if not getattr(result, "ok", False):
                    return (f"📕 exported but the file send did not go "
                            f"through — it is saved at {r['path']}\n"
                            f"{r['completeness_line']}")
                return (f"📄 {name} sent above.\n"
                        f"{r['completeness_line']}")

            if verb == "read":
                # /books read <url|slug> [n] — follow a URL, or read a
                # followed story. Chapter 0 = resume where you left off.
                # The chapter presents through the live reading pager
                # where the surface holds it (full text, paged in one
                # message); elsewhere the plain send below.
                from ...books.reader import StoryReader
                if len(parts) < 2:
                    return "usage: /books read <url|slug> [chapter] — 0 = resume"
                target = parts[1]
                chapter = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
                reader = StoryReader(self.context)
                try:
                    if target.startswith("http"):
                        self._ensure_story_engine()
                        followed = reader.follow(target,
                                                 chat_key=chat_key)
                        slug = followed.slug
                    else:
                        slug = target
                    if _reading_pager_ok(chat_key):
                        return self._novel_chapter_reply(
                            reader, slug, chapter, chat_key,
                            kind="books", session="books")
                    result = reader.read(slug, chapter=chapter)
                except Exception as exc:  # noqa: BLE001 - chat surface
                    return f"read failed: {exc}"
                # No-pager surfaces read through the generalized
                # reader (Doc 16 P2): the chapter's FULL text, one
                # part at a time, this chat's session holding the
                # place, the continuation pointer naming the next
                # part of THIS chapter (the next chapter only once
                # this one ends).  The old render sliced read()'s
                # 12000-char preview to 3500 chars and pointed at
                # the NEXT CHAPTER as the "next part" — stranding
                # chars 3500→end of the current chapter entirely.
                slug = result["slug"]
                chapter_no = int(result.get("chapter", chapter or 1))
                view = self._record_story_position(
                    reader, slug, chapter_no, 1, chat_key)
                if view is None:
                    return self._novel_chapter_reply(
                        reader, slug, chapter_no, chat_key,
                        kind="books", session="books")
                return self._story_part_render(view, slug)

            if verb == "page":
                # Pager continuation for /books read renders:
                # books page <ref> <chapter> <page>.
                from ...books.reader import StoryReader
                if len(parts) < 4 or not parts[2].isdigit() \
                        or not parts[3].isdigit():
                    return "usage: /books page <slug> <chapter> <page>"
                reader = StoryReader(self.context)
                try:
                    return self._novel_chapter_reply(
                        reader, parts[1], int(parts[2]), chat_key,
                        page=int(parts[3]), edit=True,
                        kind="books", session="books")
                except Exception as exc:  # noqa: BLE001 - chat surface
                    return f"read failed: {exc}"

            if verb == "part":
                # /books part <slug> [back] — the plain-transport
                # continuation (Doc 16 P2): move this chat's reader
                # session one page, crossing into the next chapter
                # at a chapter's end (fetching it first — read() is
                # the fetch, as it is everywhere on this surface).
                from ...books.manifest import story_content_resolver
                from ...books.reader import StoryReader
                if len(parts) < 2:
                    return "usage: /books part <slug> [back]"
                try:
                    reader = StoryReader(self.context)
                    slug = reader.resolve_slug(parts[1])
                    svc = self._reader_service()
                    session = svc.session_for(
                        f"chat:{chat_key}", f"story:{slug}")
                    if session is None:
                        return (f"no reading in progress for {slug} "
                                f"— /books read {slug} opens it")
                    resolver = story_content_resolver(reader)
                    back = len(parts) > 2 and \
                        parts[2].lower() == "back"
                    if not back:
                        view = svc.view(session.session_id, resolver)
                        seg = session.segment_id
                        number = int(seg[3:]) if seg.startswith("ch-") \
                            and seg[3:].isdigit() else 0
                        if view.status == "ok" and \
                                not view.has_next_page and number:
                            # the next chapter may exist unheld —
                            # fetch it so it becomes a segment, then
                            # let the navigation cross into it; a
                            # source with no such chapter answers
                            # through the navigation's end note
                            try:
                                reader.read(slug, chapter=number + 1)
                                from ...books.manifest import (
                                    manifest_from_story)
                                session = svc.open(
                                    f"chat:{chat_key}",
                                    manifest_from_story(reader, slug),
                                    command_prefix="books go")
                            except Exception:  # noqa: BLE001
                                pass  # navigate answers honestly
                    view = svc.navigate(
                        session.session_id, resolver,
                        "prev" if back else "next")
                    return self._story_part_render(view, slug)
                except Exception as exc:  # noqa: BLE001 - chat surface
                    return f"read failed: {exc}"

            if verb == "contents":
                # /books contents <slug> — the story's contents from
                # its manifest: held chapters with sizes, declared
                # chapters not yet held named as not held.
                from ...books.manifest import manifest_from_story
                from ...books.reader import StoryReader
                if len(parts) < 2:
                    return "usage: /books contents <slug>"
                try:
                    reader = StoryReader(self.context)
                    slug = reader.resolve_slug(parts[1])
                    live = self._live_reader()
                    session = live.service.session_for(
                        f"chat:{chat_key}", f"story:{slug}")
                    return live.contents_for(
                        manifest_from_story(reader, slug),
                        current_segment_id=(
                            session.segment_id if session else ""),
                        open_hint=f"open one: /books read {slug} "
                                  "<chapter> (an unheld chapter is "
                                  "fetched on read)")
                except Exception as exc:  # noqa: BLE001 - chat surface
                    return f"read failed: {exc}"

            if verb == "go":
                # /books go <token> <verb> — actuate a reader-session
                # token (the generalized reader's callback grammar:
                # n/p = next/prev page, c = contents, j<row> = jump
                # to a contents row, u = switch to the newer
                # revision).  Stale tokens answer stale, in words,
                # and never move the reader.  The shared live reader
                # owns the actuation; this desk keeps only the
                # story's own page render.
                from ...books.manifest import story_content_resolver
                from ...books.reader import StoryReader
                if len(parts) < 3:
                    return "usage: /books go <token> <n|p|c|jN|u>"
                try:
                    reader = StoryReader(self.context)
                    result = self._live_reader().read(
                        parts[1], parts[2], surface="books",
                        story_resolver=story_content_resolver(reader),
                        reader_key=f"chat:{chat_key}",
                        allow_foreign=bool(
                            message is not None
                            and self._is_operator(message)))
                except Exception as exc:  # noqa: BLE001 - chat surface
                    return f"read failed: {exc}"
                if result.status != "ok":
                    # LiveReadResult carries the engine's note as
                    # text, not as .note — the stale/unknown/note
                    # words are byte-identical to the hand-rolled
                    # path's result.note.
                    return result.text
                slug = result.session.document_id[len("story:"):]
                if result.contents is not None:
                    return result.text
                return self._story_part_render(result.view, slug)

            if verb == "continue":
                # /books continue <slug> [n] — continue past the ending
                # in the story's voice, with per-chapter drift scores
                from ...books.serial import SerialManager
                if len(parts) < 2:
                    return "usage: /books continue <slug> [n] — continue past the ending"
                n = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 1
                try:
                    result = SerialManager(self.context).continue_past_ending(
                        parts[1], max(1, min(n, 5)))
                except Exception as exc:  # noqa: BLE001 - chat surface
                    return f"continue failed: {exc}"
                lines = [f"✍️ {result['title']} — continued "
                         f"{len(result['chapters'])} chapter(s) "
                         f"from chapter {result['continued_from_chapter']}"]
                for ch in result["chapters"]:
                    drift = ch.get("drift") or {}
                    lines.append(
                        f"  ch {ch.get('chapter')} — {ch.get('words', 0)} words · "
                        f"voice drift {drift.get('drift', '—')} "
                        f"({drift.get('verdict', 'no reference voice')})")
                return "\n".join(lines)

            if verb == "catchup":
                # /books catchup <slug> — the unread tail as a recap:
                # per-chapter extractive summaries of the cached
                # chapters after your current one, gaps named as not
                # held.  A recap, not a read: progress does not move.
                from ...books.reader import ReaderError, StoryReader
                from ...books.reader_continuity import catch_up_digest
                if len(parts) < 2:
                    return "usage: /books catchup <slug>"
                try:
                    reader = StoryReader(self.context)
                    slug = reader.resolve_slug(parts[1])
                    digest = catch_up_digest(reader, slug)
                except ReaderError as exc:
                    return f"📖 catch-up refused: {exc}"
                except Exception as exc:  # noqa: BLE001 - chat surface
                    record_failure("runtime_search._control_book.catchup",
                                   exc)
                    return f"📖 catch-up failed: {exc}"
                if not digest.get("ok"):
                    return f"📖 catch-up: {digest.get('reason', 'unknown')}"
                lines = [f"📖 {digest['title']} — previously on "
                         f"(you're on chapter "
                         f"{digest['current_chapter']} of "
                         f"{digest['total_chapters'] or '?'})"]
                for s in digest["summaries"]:
                    lines.append(f"  ch {s['chapter']} — {s['summary']}")
                gaps = digest["gaps_not_cached"]
                if gaps:
                    lines.append(
                        f"  (chapters {', '.join(str(g) for g in gaps)} "
                        f"not held yet — /books read {slug} fetches one)")
                if not digest["summaries"] and not gaps:
                    lines.append("  nothing unread cached — you're caught up.")
                lines.append("  (a recap, not a read — your place hasn't moved)")
                return "\n".join(lines)

            if verb == "previously":
                # /books previously <slug> — 'previously on' after a
                # break: the last cached chapters summarized, plus the
                # bible's open threads and cast when a bible exists.
                from ...books.reader import ReaderError, StoryReader
                from ...books.reader_continuity import return_after_break
                if len(parts) < 2:
                    return "usage: /books previously <slug>"
                try:
                    reader = StoryReader(self.context)
                    slug = reader.resolve_slug(parts[1])
                    title = reader._load(slug).title
                    ret = return_after_break(reader, slug)
                except ReaderError as exc:
                    return f"📖 previously refused: {exc}"
                except Exception as exc:  # noqa: BLE001 - chat surface
                    record_failure("runtime_search._control_book.previously",
                                   exc)
                    return f"📖 previously failed: {exc}"
                if not ret.get("ok"):
                    return f"📖 previously: {ret.get('reason', 'unknown')}"
                lines = [f"📖 {title} — previously on "
                         f"(chapters {', '.join(str(c) for c in ret['chapters_covered'])})"]
                for s in ret["summaries"]:
                    lines.append(f"  ch {s['chapter']} — {s['summary']}")
                if ret["open_threads"]:
                    lines.append("  open threads:")
                    for t in ret["open_threads"]:
                        lines.append(f"    · {t}")
                if ret["cast"]:
                    lines.append(f"  cast: {', '.join(ret['cast'])}")
                if not ret["bible"]:
                    lines.append("  (no story bible on file — threads/cast unknown)")
                return "\n".join(lines)

            if verb in ("search-stories", "follow", "following",
                        "bible", "next", "prev", "fiction",
                        "fiction-write", "fiction-status", "serial"):
                # The help-advertised story/fiction verbs (they used
                # to fall through to write-a-book-on-this-topic).
                # Thin delegations to the same engines the brain
                # tools and CLI use, so surfaces cannot disagree.
                from ...social.chat.tgbot_buttons import actionable

                rest = query[len(parts[0]):].strip() if parts else ""
                try:
                    if verb == "serial":
                        from ...books.serial import SerialManager

                        mgr = SerialManager(self.context)
                        sub = parts[1].lower() if len(parts) > 1 else "list"
                        if sub == "status":
                            if len(parts) < 3:
                                return ("usage: "
                                        + _copy("/book serial status <slug>"))
                            st = mgr.status(parts[2])
                            lines = [
                                _novel_section("serial"),
                                f"📖 {st.get('title', parts[2])} "
                                f"[{st.get('kind', st.get('mode', '?'))}]",
                                f"  chapters │ {st.get('chapters_written', '?')}"
                                f"/{st.get('total_planned') or '∞'}",
                                f"  arc      │ {st.get('current_arc', '?')}",
                                f"  threads  │ {len(st.get('open_threads') or [])} open",
                                _copy(f"/book serial status {parts[2]}"),
                                _copy("/book serial list"),
                            ]
                            rows = _novel_rows(
                                [_novel_btn("📚 Serials",
                                            "book serial list"),
                                 _novel_btn("🏠 Home", "menu")])
                            return actionable("\n".join(lines), rows)
                        if sub != "list":
                            return ("usage: " + _copy("/book serial list")
                                    + "\n" + _copy(
                                        "/book serial status <slug>"))
                        lister = getattr(mgr, "list_serials", None) \
                            or getattr(mgr, "list", None)
                        serials = (lister() if lister is not None
                                   else mgr.fiction.list_stories())
                        lines = [_novel_section("serials")]
                        buttons = []
                        if not serials:
                            lines.append("no serials yet — start one:")
                            lines.append(_copy(
                                "/book fiction <premise> --mode serial"))
                        for entry in serials:
                            entry = entry if isinstance(entry, dict) else {}
                            slug = str(entry.get("slug", ""))
                            lines.append(
                                f"📖 {slug} — {entry.get('title', '')} "
                                f"[{entry.get('mode', entry.get('kind', '?'))}] "
                                f"{entry.get('chapters_written', entry.get('chapters', '?'))} ch")
                            if slug:
                                lines.append(_copy(
                                    f"/book serial status {slug}"))
                                buttons.append(_novel_btn(
                                    f"📊 {slug[:24]}",
                                    f"book serial status "
                                    f"{_novel_ref(slug, 'book serial status ')}"))
                        rows = _novel_rows(
                            *[[b] for b in buttons],
                            [_novel_btn("🏠 Home", "menu")])
                        return actionable("\n".join(lines), rows)

                    if verb in ("fiction", "fiction-write",
                                "fiction-status"):
                        from ...books.fiction import FictionWriter

                        writer = FictionWriter(self.context)
                        if verb == "fiction":
                            genre, mode, premise_words = "fantasy", "novel", []
                            words = rest.split()
                            i = 0
                            while i < len(words):
                                if words[i] == "--genre" and i + 1 < len(words):
                                    genre = words[i + 1]
                                    i += 2
                                elif words[i] == "--mode" and i + 1 < len(words):
                                    mode = words[i + 1]
                                    i += 2
                                else:
                                    premise_words.append(words[i])
                                    i += 1
                            premise = " ".join(premise_words).strip()
                            if not premise:
                                return ("usage: " + _copy(
                                    "/book fiction <premise> "
                                    "--genre <g> --mode <novel|serial>"))
                            result = writer.start(premise, genre=genre,
                                                  mode=mode)
                            slug = str(result.get("slug", ""))
                            ch1 = result.get("chapter_1") or {}
                            lines = [
                                _novel_section("fiction"),
                                f"✍️ {result.get('title', slug)} "
                                f"[{result.get('genre', genre)}/"
                                f"{result.get('mode', mode)}]",
                                f"  slug │ {slug}",
                                f"  shape │ {result.get('shape', '')}",
                            ]
                            if ch1.get("text"):
                                lines.append(
                                    f"── chapter 1 ({ch1.get('words', 0)}w)")
                                lines.append(str(ch1["text"])[:3000])
                            lines += [
                                _copy(f"/book fiction-write {slug}"),
                                _copy(f"/book fiction-status {slug}"),
                            ]
                            ref = _novel_ref(slug, "book fiction-status ")
                            rows = _novel_rows(
                                [_novel_btn("✍️ Next chapter",
                                            f"book fiction-write {ref}"),
                                 _novel_btn("📊 Status",
                                            f"book fiction-status {ref}")],
                                [_novel_btn("🏠 Home", "menu")])
                            return actionable("\n".join(lines), rows)
                        if len(parts) < 2:
                            return ("usage: "
                                    + _copy(f"/book {verb} <slug>"))
                        slug = parts[1]
                        if verb == "fiction-write":
                            direction = " ".join(parts[2:]).strip()
                            result = writer.write_next(
                                slug, direction=direction)
                            lines = [
                                _novel_section("fiction"),
                                f"✍️ chapter {result.get('number')} "
                                f"[{result.get('arc', '')}] "
                                f"({result.get('words', 0)}w)",
                            ]
                            if result.get("validation_notes"):
                                lines.append(
                                    "validation: " + "; ".join(
                                        result["validation_notes"]))
                            if result.get("text"):
                                lines.append(str(result["text"])[:3000])
                            lines += [
                                _copy(f"/book fiction-write {slug}"),
                                _copy(f"/book fiction-status {slug}"),
                            ]
                        else:
                            st = writer.status(slug)
                            lines = [
                                _novel_section("fiction status"),
                                f"📖 {st.get('title', slug)} "
                                f"[{st.get('genre', '?')}/"
                                f"{st.get('mode', '?')}]",
                                f"  chapters │ {st.get('chapters_written', '?')}"
                                f"/{st.get('total_planned') or '∞'}",
                                f"  arc      │ {st.get('current_arc', '?')}",
                                f"  threads  │ {len(st.get('open_threads') or [])} open",
                                f"  cast     │ {', '.join(st.get('cast') or []) or '—'}",
                            ]
                            for arc in st.get("arcs") or []:
                                lines.append(
                                    f"  ▸ {arc.get('name', '')} "
                                    f"[{arc.get('status', '')}]")
                            lines += [
                                _copy(f"/book fiction-write {slug}"),
                                _copy(f"/book fiction-status {slug}"),
                            ]
                        ref = _novel_ref(slug, "book fiction-status ")
                        rows = _novel_rows(
                            [_novel_btn("✍️ Next chapter",
                                        f"book fiction-write {ref}"),
                             _novel_btn("📊 Status",
                                        f"book fiction-status {ref}")],
                            [_novel_btn("🏠 Home", "menu")])
                        return actionable("\n".join(lines), rows)

                    from ...books.reader import StoryReader

                    reader = StoryReader(self.context)
                    if verb == "search-stories":
                        if not rest:
                            return ("usage: " + _copy(
                                "/book search-stories <title>"))
                        hits = reader.search(rest, limit=10)
                        lines = [_novel_section("story search"),
                                 f"🔎 {len(hits)} hit(s) for “{rest}”"]
                        buttons = []
                        if not hits:
                            lines.append(
                                "no stories found on the verified "
                                "archives — try another title:")
                            lines.append(_copy(
                                f"/book search-stories {rest}"))
                        for hit in hits:
                            hit = hit if isinstance(hit, dict) else {}
                            lines.append(
                                f"📖 {hit.get('title', '?')} "
                                f"[{hit.get('source', '?')}]")
                            if hit.get("url"):
                                lines.append(f"   {hit['url']}")
                                lines.append(_copy(
                                    f"/book follow {hit['url']}"))
                                buttons.append(_novel_btn(
                                    f"➕ {str(hit.get('title', 'follow'))[:24]}",
                                    f"book follow {hit['url']}"))
                        rows = _novel_rows(
                            *[[b] for b in buttons],
                            [_novel_btn("🏠 Home", "menu")])
                        return actionable("\n".join(lines), rows)

                    if verb == "follow":
                        if not rest:
                            return ("usage: " + _copy(
                                "/book follow <url|title>"))
                        self._ensure_story_engine()
                        story = reader.follow(rest, chat_key=chat_key)
                        slug = story.slug
                        lines = [
                            _novel_section("following"),
                            f"📖 “{story.title}” [{story.source}] — "
                            f"{story.total_chapters or '?'} chapters. "
                            "She's reading it now; new chapters are "
                            "read on discovery.",
                            _copy(f"/book read {slug}"),
                            _copy(f"/book next {slug}"),
                            _copy(f"/book bible {slug}"),
                            _copy(f"/novel status {slug}"),
                        ]
                        ref = _novel_ref(slug, "novel status ")
                        rows = _novel_rows(
                            [_novel_btn("📖 Read", f"book read {ref}"),
                             _novel_btn("⏭ Next", f"book next {ref}")],
                            [_novel_btn("🧠 Bible", f"book bible {ref}"),
                             _novel_btn("📊 Status",
                                        f"novel status {ref}")],
                            [_novel_btn("🏠 Home", "menu")])
                        return actionable("\n".join(lines), rows)

                    if verb == "following":
                        stories = reader.following()
                        lines = [_novel_section("following")]
                        buttons = []
                        if not stories:
                            lines.append("no stories followed yet:")
                            lines.append(_copy(
                                "/book follow <url|title>"))
                        for entry in stories:
                            slug = str(entry.get("slug", ""))
                            lines.append(
                                f"📖 {slug} — {entry.get('title', '')} "
                                f"ch {entry.get('progress', '?')} "
                                f"[{entry.get('source', '?')}]")
                            if slug:
                                lines.append(_copy(f"/book read {slug}"))
                                buttons.append(_novel_btn(
                                    f"📖 {slug[:24]}",
                                    f"book read "
                                    f"{_novel_ref(slug, 'book read ')}"))
                        rows = _novel_rows(
                            *[[b] for b in buttons],
                            [_novel_btn("🏠 Home", "menu")])
                        return actionable("\n".join(lines), rows)

                    if verb == "bible":
                        if len(parts) < 2:
                            return "usage: " + _copy("/book bible <slug>")
                        from ...books.continuation import StoryContinuer

                        slug = parts[1]
                        bible = StoryContinuer(self.context).prepare(slug)
                        lines = [_novel_section("story bible"),
                                 bible.brief()[:3000],
                                 _copy(f"/book read {slug}"),
                                 _copy(f"/books continue {slug}"),
                                 _copy(f"/novel status {slug}")]
                        ref = _novel_ref(slug, "novel status ")
                        rows = _novel_rows(
                            [_novel_btn("📖 Read", f"book read {ref}"),
                             _novel_btn("✍️ Continue",
                                        f"books continue {ref}")],
                            [_novel_btn("📊 Status",
                                        f"novel status {ref}"),
                             _novel_btn("🏠 Home", "menu")])
                        return actionable("\n".join(lines), rows)

                    # next | prev
                    if len(parts) < 2:
                        return ("usage: "
                                + _copy(f"/book {verb} <slug>"))
                    result = (reader.next(parts[1]) if verb == "next"
                              else reader.prev(parts[1]))
                    return self._novel_chapter_reply(
                        reader, result["slug"],
                        int(result.get("chapter", 1)), chat_key,
                        kind="book", session="books")
                except Exception as exc:  # noqa: BLE001 - chat surface
                    record_failure(f"runtime_search._control_book.{verb}",
                                   exc)
                    return f"{verb} failed: {exc}"

            # ── new book ────────────────────────────────────────────────────
            # chapters: explicit number wins, otherwise the book grows
            # organically as it is written (no count decided up front)
            chapters = 0
            if parts and parts[-1].isdigit():
                # Honour the explicit count exactly — no 3–24 clamp.
                # The only cap that may bite is the owner's own
                # NM_BOOKS_ORGANIC_CHAPTERS, when they set it.
                chapters = int(parts[-1])
                try:
                    from ...books import limits as _limits

                    chapters, _clamped = _limits.clamp_count(
                        chapters, _limits.organic_chapters())
                except Exception:  # noqa: BLE001 - env fallback
                    _raw = (os.environ.get(
                        "NM_BOOKS_ORGANIC_CHAPTERS") or "").strip()
                    if _raw.isdigit() and int(_raw) > 0:
                        chapters = min(chapters, int(_raw))
                topic = " ".join(parts[:-1]).strip()
            else:
                topic = query
            if not topic:
                return ("usage: /book <topic> [chapters] — e.g. /book eBPF for system security 8\n"
                        "without a number the book grows organically: chapters emerge as it's "
                        "written until the topic is covered. /book list · /book status")
            slug = slugify(topic)
            with self._queue_guard:
                if slug in self._book_busy:
                    return f"already writing {slug!r} — check /book status {slug}"
                self._book_busy.add(slug)

            chat = self._ref_from_key(chat_key)
            chapter_note = (f"{chapters} chapters" if chapters
                            else "grows organically as it's written")
            try:
                # Format sweep phase 3: the start note is sent
                # directly, so it wears the frame here.
                from ...social.chat.design import frame_command_reply as _frame_note

                self.gateway.send(
                    chat.platform, chat,
                    _frame_note(
                        f"✍️ writing “{topic[:70]}” — {chapter_note}. "
                        "research → outline → write → pdf → straight to this chat. "
                        "check progress: /book status " + slug,
                        "book"),
                )
            except Exception as exc:  # noqa: BLE001 - start note is best-effort
                record_failure("runtime_search._control_book", exc)

            def _work() -> None:
                try:
                    try:
                        book = forge.create(topic, chapters=chapters, research=True)
                        title = book.display_title
                    except BookError as exc:
                        self._notify(chat, f"⚠️ book failed: {exc}")
                        return
                    # progress notes at milestones so a long book doesn't look
                    # dead (chapters can take real minutes; organic books
                    # keep growing, so milestones beat a fixed halfway mark)
                    written = 0
                    next_milestone = 2
                    while True:
                        r = forge.write_next(slug)
                        written += 1
                        if r.get("done") and not r.get("chapter"):
                            break
                        if written >= next_milestone:
                            self._notify(chat, (
                                f"✍️ {title[:60]} — {r.get('chapters_written', written)} "
                                f"chapters, {r.get('total_words', 0)} words so far. "
                                f"{'still growing…' if r.get('organic') and not r.get('concluded') else ''}"))
                            next_milestone += 6
                    built = forge.build(slug)
                    caption = (f"📕 {title} — {built.get('chapters_written')} chapters, "
                               f"{built.get('words')} words, {built.get('pages')} pages")
                    try:
                        self.gateway.send_file(chat.platform,
                                               f"{chat.platform}:{chat.chat_id}",
                                               built["pdf"], caption=caption)
                        self._notify(chat, f"📕 done — “{title[:70]}” is on its way. "
                                           f"/book status {slug} for the record.")
                    except Exception as send_exc:  # noqa: BLE001 - the book exists either way
                        self._notify(chat, (f"📕 “{title[:70]}” is finished but the send "
                                            f"failed ({send_exc}).\n"
                                            f"pdf: {built['pdf']}"))
                except Exception as exc:  # noqa: BLE001
                    self._notify(chat, f"⚠️ book {slug} failed: {exc}")
                finally:
                    with self._queue_guard:
                        self._book_busy.discard(slug)
                    # One-shot thread: don't leak its DB connection.
                    self._release_db_thread()

            threading.Thread(target=_work, name=f"book-{slug}", daemon=True).start()
            return ""  # the start note is already on its way
        except BookError as exc:
            return str(exc)
        except Exception as exc:  # noqa: BLE001
            return f"book failed: {exc}"

    def _story_chat_notify(self, chat_key: str, text: str) -> None:
        """The reading engine's chat delivery: a ping lands in the
        chat that triggered the read.  Best-effort, never raises."""
        try:
            chat = self._ref_from_key(chat_key)
            self._notify(chat, text)
        except Exception as exc:  # noqa: BLE001
            record_failure("runtime_search._story_chat_notify", exc)

    def _ensure_story_engine(self) -> None:
        """Stand the story reading engine up on this runtime's
        context (idempotent — boot wires it first; a handler calling
        this on an unbooted runtime still gets a live consumer)."""
        try:
            from ...books.reading_engine import ensure_reading_engine

            ensure_reading_engine(
                self.context, chat_notify=self._story_chat_notify)
        except Exception as exc:  # noqa: BLE001 - the reply still goes out
            record_failure("runtime_search._ensure_story_engine", exc)

    def _live_reader(self):
        """The shared live reader (Doc 16 residual), bound to this
        runtime's context — one reader over the output router's
        store, so a session opened by a routed send and a session
        actuated by ``/read go`` or ``/books go`` are the same
        session, not two in-memory copies of one store file."""
        from ...social.chat.live_reader import LiveReader

        return LiveReader.for_context(self.context)

    def _reader_service(self):
        """The generalized long-document reader (Doc 16 P2), bound
        to this runtime's context — per-reader reading sessions over
        P1 manifests, persisted under the workspace.  Via the shared
        live reader, so the books desk and the ``/read`` desk
        actuate one service."""
        return self._live_reader().service

    def _ensure_read_renditions(self, live) -> None:
        """Install the EPUB rendition renderer on the live reader's
        router (idempotent): the EPUB export generator lives in
        books, a layer above the router's social layer, so the
        renderer arrives injected — and this surface owns /read, so
        it does the installing, the same way
        :meth:`_ensure_story_engine` stands the story engine up
        for the books verbs."""
        try:
            live.install_epub_renderer(_read_epub_bytes)
        except Exception as exc:  # noqa: BLE001 - the reply still goes out
            record_failure("runtime_search._ensure_read_renditions", exc)

    def _control_read(self, tail: str, chat_key: str,
                      message=None) -> str:
        """``/read`` — the routed long outputs' desk (Doc 16 P4).

        Long outputs the router sent to the reader (or offered as
        files) live here: the list reopens them, ``go`` actuates a
        reading token (the reader's own grammar), ``get`` delivers
        the branded HTML, PDF or EPUB edition or the raw original
        as a file.  Scope by verb (command_scope): the desk forms
        (bare/list/open) are personal; ``go``/``get`` are chat-bound
        continuations — anyone in the chat the document landed in
        may page/fetch it in place, the owner from anywhere.  The
        desk itself is thin: the shared
        live reader (``social.chat.live_reader``) owns the token
        actuation, the file actions and the reopen/list renders.
        """
        parts = (tail or "").strip().split()
        verb = parts[0].lower() if parts else "list"
        try:
            live = self._live_reader()
        except Exception as exc:  # noqa: BLE001 - chat surface
            record_failure("runtime_search._control_read.router", exc)
            return ("reading is unavailable right now — the output "
                    "store failed to open")
        self._ensure_read_renditions(live)
        reader_key = f"chat:{chat_key}"
        try:
            if verb == "go":
                # /read go <token> <verb> — the reader's callback
                # grammar, on routed outputs (text: documents);
                # story tokens answer to /books go, as story
                # controls answer in reverse there.
                if len(parts) < 3:
                    return "usage: /read go <token> <n|p|c|jN|u>"
                return live.read(
                    parts[1], parts[2], reader_key=reader_key,
                    allow_foreign=bool(
                        message is not None
                        and self._is_operator(message))).text
            if verb == "get":
                # /read get <token> <html|pdf|epub|txt> — the file
                # actions: the branded editions (HTML from the
                # edition renderer, PDF and EPUB from the export
                # generators), or the raw original, delivered as a
                # document through the gateway.
                if len(parts) < 3 or \
                        parts[2].lower() not in (
                            "html", "pdf", "epub", "txt"):
                    return ("usage: /read get <token> "
                            "<html|pdf|epub|txt>")
                fmt = parts[2].lower()
                try:
                    result = live.file_for(
                        parts[1], fmt, reader_key=reader_key,
                        allow_foreign=bool(
                            message is not None
                            and self._is_operator(message)))
                except Exception as exc:  # noqa: BLE001 - chat surface
                    record_failure(
                        "runtime_search._control_read.rendition", exc)
                    from ...core.errors import redact_secrets
                    return (f"the {fmt} edition could not be built "
                            f"— {redact_secrets(str(exc))}")
                if result.kind != "file":
                    return result.text
                path, name, caption = result.file
                chat = self._ref_from_key(chat_key)
                sent = self.gateway.send_file(
                    chat.platform, chat, str(path), caption=caption,
                    name=name)
                if not getattr(sent, "ok", False):
                    return ("⚠️ the file send failed — the gateway "
                            "rejected it; the output itself is "
                            "still in the reader")
                return f"📄 sent above — {name}"
            if verb == "open":
                # /read open <n> — reopen a routed output from the
                # list, at the reader's current page for it.
                if len(parts) < 2 or not parts[1].isdigit():
                    return ("usage: /read open <n> — n from the "
                            "/read list")
                return live.open_recent(
                    reader_key, int(parts[1])).text
            # bare / /read list — this chat's routed outputs.
            return live.list_text(reader_key)
        except Exception as exc:  # noqa: BLE001 - chat surface
            record_failure("runtime_search._control_read", exc)
            return f"read failed: {exc}"

    def _record_story_position(self, reader, slug: str, chapter: int,
                               page: int, chat_key: str):
        """Mirror a story read into the generalized reader's
        per-reader session: this chat's place in the story
        (segment = chapter, page within it), keyed to the story
        manifest's revision.  The manifest is derived when the
        session is created or the chapter is new to it; page moves
        on an existing session are position-only.  Best-effort —
        a session-store failure never breaks the render.  Returns
        the positioned page view, or None when recording failed."""
        try:
            from ...books.manifest import (
                manifest_from_story,
                story_content_resolver,
            )

            svc = self._reader_service()
            reader_key = f"chat:{chat_key}"
            segment_id = f"ch-{chapter}"
            session = svc.session_for(reader_key, f"story:{slug}")
            if session is None or \
                    session.pinned().segment(segment_id) is None:
                session = svc.open(
                    reader_key, manifest_from_story(reader, slug),
                    command_prefix="books go")
            return svc.goto(
                session.session_id, story_content_resolver(reader),
                segment_id=segment_id, page_index=max(0, page - 1))
        except Exception as exc:  # noqa: BLE001 - best-effort mirror
            record_failure("runtime_search._record_story_position", exc)
            return None

    def _story_part_render(self, view, slug: str) -> str:
        """One page of a story chapter as plain text (the no-pager
        reading render): header, the page body, and continuation
        pointers that name what they point at — the next part of
        THIS chapter reads differently from the next chapter, and
        the next chapter is named only once this one has ended."""
        seg = view.segment_id or ""
        number = int(seg[3:]) if seg.startswith("ch-") \
            and seg[3:].isdigit() else view.segment_ordinal
        head = f"📖 {view.title or slug} — chapter {number}"
        if view.segment_title and \
                view.segment_title != f"Chapter {number}":
            head += f" · {view.segment_title}"
        if view.status != "ok":
            lines = [head, "", f"⚠️ {view.note}"]
            lines.append(f"📑 contents: /books contents {slug}")
            return "\n".join(lines)
        lines = [head, "", view.body, "",
                 f"— part {view.page_index + 1} of {view.page_count}"
                 f" · chapter {number} —"]
        if view.has_next_page:
            lines.append(
                f"▸ next part of this chapter: /books part {slug}")
        elif view.has_next_segment or view.declared_total > number:
            lines.append(
                f"▸ end of chapter {number} — next chapter: "
                f"/books read {slug} {number + 1}")
        else:
            lines.append(
                f"▸ end of chapter {number} — no further chapters "
                f"held · /books contents {slug} shows what is held")
        if view.has_prev_page:
            lines.append(f"◂ previous part: /books part {slug} back")
        elif view.has_prev_segment and number > 1:
            lines.append(
                f"◂ previous chapter: /books read {slug} {number - 1}")
        lines.append(f"📑 contents: /books contents {slug}")
        if view.update_available:
            lines.append(
                "✦ this story changed since you opened it — "
                f"/books go {view.token} u switches to the new "
                "revision (your place is kept)")
        return "\n".join(lines)

    def _novel_chapter_reply(self, reader, slug: str, chapter: int,
                             chat_key: str, *, page: int = 1,
                             edit: bool = False, kind: str = "novel",
                             session: str = "novel"):
        """Render one chapter of a followed story: through the live
        reading pager where the surface holds it (one message,
        Next/Prev, edited in place), else the chunked send — the
        honest degradation.  Reading updates the owner's progress
        (reader.read), and the body is the chapter's FULL text
        (chapter_text) on BOTH paths — never read()'s 12000-char
        preview, which the old fallback sent as if it were the
        chapter, stranding everything past it.  The read also
        records this chat's place in the generalized reader's
        per-reader session (Doc 16 P2)."""
        from ...books.reader import ReaderError

        data = reader.read(slug, chapter)
        slug = data["slug"]
        try:
            full = reader.chapter_text(slug, int(data["chapter"]))
        except ReaderError:
            full = data.get("text", "")
        if full.startswith("# "):
            full = full.split("\n", 1)[1].lstrip("\n")
        self._record_story_position(
            reader, slug, int(data["chapter"]), page, chat_key)
        if not _reading_pager_ok(chat_key):
            chat = self._ref_from_key(chat_key)
            return self._send_long_checked(
                chat.platform, chat,
                f"📖 {data.get('title', slug)} — chapter "
                f"{data.get('chapter', chapter)}\n\n{full}")
        story = reader._load(slug)
        return _chapter_actionable(
            kind=kind, slug=slug, title=data.get("title", slug),
            chapter=int(data["chapter"]),
            chapter_title=data.get("chapter_title", ""),
            text=full, page=page,
            total_chapters=int(story.total_chapters or 0),
            has_next=bool(data.get("next")), session=session,
            edit=edit)

    # ── novel engine surface (/novel add|search|status|…) ─────────────
    def _novel_candidates_reply(self, query: str, candidates: list):
        """Ambiguous add/search results: every candidate named with
        its own copyable pick command, plus a pick button each
        (query-prefix callback inside the 47-byte budget)."""
        from ...social.chat.tgbot_buttons import actionable

        lines = [_novel_section("which one?"),
                 f"“{query}” matches {len(candidates)} stories — "
                 "pick the one you mean:"]
        buttons = []
        for i, c in enumerate(candidates, 1):
            c = c if isinstance(c, dict) else {}
            meta = " · ".join(str(x) for x in (
                c.get("author"), c.get("source"),
                f"latest ch {c['latest_chapter']}"
                if c.get("latest_chapter") else "",
                f"match {c['score']}" if c.get("score") is not None
                else "") if x)
            lines.append(f"{i}. 📖 {c.get('title', '?')}"
                         + (f" — {meta}" if meta else ""))
            if c.get("url"):
                lines.append(f"   {c['url']}")
            lines.append(_copy(f"/novel add {query} pick {i}"))
            suffix = f" pick {i}"
            ref = _novel_ref(query, "novel add ", suffix).rstrip()
            if ref:
                buttons.append(_novel_btn(
                    f"{i}. {str(c.get('title', 'pick'))[:24]}",
                    f"novel add {ref}{suffix}"))
        rows = _novel_rows(*[[b] for b in buttons],
                           [_novel_btn("🏠 Home", "menu")])
        return actionable("\n".join(lines), rows)

    def _novel_followed_reply(self, r: dict):
        from ...social.chat.tgbot_buttons import actionable

        slug = str(r.get("slug") or "")
        ref = _novel_ref(slug, "novel continue ")
        lines = [
            _novel_section("following"),
            f"📖 “{r.get('title', slug)}”"
            + (f" by {r['author']}" if r.get("author") else "")
            + (f" [{r['source']}]" if r.get("source") else ""),
            f"  official latest │ ch {r.get('official_latest', '?')}",
            f"  ingested        │ {r.get('ingested', '?')} chapters",
            _novel_section("next"),
            _copy(f"/novel read {slug}"),
            _copy(f"/novel status {slug}"),
            _copy(f"/novel continue {slug}"),
            _copy(f"/novel directions {slug}"),
        ]
        rows = _novel_rows(
            [_novel_btn("📖 Read", f"novel read {ref}"),
             _novel_btn("✍️ Write next", f"novel continue {ref}")],
            [_novel_btn("📊 Status", f"novel status {ref}"),
             _novel_btn("🧭 Directions", f"novel directions {ref}")],
            [_novel_btn("🏠 Home", "menu")])
        return actionable("\n".join(lines), rows)

    def _novel_status_reply(self, engine, slug: str):
        from ...social.chat.tgbot_buttons import actionable

        st = engine.status(slug)
        slug = str(st.get("slug") or slug)
        ref = _novel_ref(slug, "novel directions ")
        official = st.get("official_latest")
        head = st.get("continuation_head")
        divergence = st.get("divergence_chapter")
        arc = st.get("arc")
        if isinstance(arc, dict):
            briefs = arc.get("briefs") or arc.get("chapters") or []
            arc_text = (arc.get("title") or arc.get("name")
                        or f"{len(briefs)} chapter(s) planned"
                        if briefs else "planned")
        else:
            arc_text = str(arc) if arc else "none planned"
        lines = [
            _novel_section("novel status"),
            f"📖 “{st.get('title', slug)}”"
            + (f" by {st['author']}" if st.get("author") else "")
            + (f" [{st['source']}]" if st.get("source") else ""),
            f"  slug              │ {slug}",
            f"  official          │ {st.get('official_status') or 'unknown'}"
            f" · latest ch {official if official is not None else '?'}",
            f"  ingested          │ {st.get('ingested', '?')} chapters"
            + (" — archive seed, not ingested yet"
               if st.get("seeded") else ""),
            "  digest coverage   │ "
            + (f"{(st.get('digest_coverage') or {}).get('digested', '?')} "
               f"of {(st.get('digest_coverage') or {}).get('total', '?')} "
               f"chapters "
               f"({(st.get('digest_coverage') or {}).get('percent', '?')}%)"
               f" — continuation "
               + ("ready" if st.get("continuation_ready")
                  else "gated until the full digest is complete")),
            "  continuation head │ "
            + (f"ch {head}" if head else "none written yet")
            + f" ({st.get('continuation_count', 0)} chapter(s))"
            + (" — unofficial branch past the official end"
               if st.get("continuation_head_external") else ""),
            f"  bible canon       │ through ch "
            f"{st.get('bible_canon_chapters', '?')}",
            "  divergence        │ "
            + (f"from ch {divergence}" if divergence
               else "none — continuation follows the official line"),
            f"  direction         │ {st.get('direction') or 'faithful'}",
            f"  mode              │ {st.get('mode') or 'not set'}",
            f"  arc               │ {arc_text}",
            f"  complete          │ {'yes' if st.get('complete') else 'no'}",
        ]
        try:
            uni = engine.universe(slug) or {}
        except Exception as exc:  # noqa: BLE001 - status still renders
            record_failure("runtime_search._novel_status.universe", exc)
            uni = {}
        members = uni.get("members") if isinstance(uni, dict) else None
        if members:
            names = [str(m.get("title") or m.get("slug") or m)
                     if isinstance(m, dict) else str(m)
                     for m in members]
            lines.append(f"  universe          │ "
                         f"{uni.get('name') or 'linked'}: "
                         + ", ".join(names))
        lines += [
            _novel_section("read / write"),
            _copy(f"/novel next {slug}"),
            _copy(f"/novel continue {slug} 1"),
            _copy(f"/novel arc {slug} write"),
            _copy(f"/novel complete {slug}"),
            _copy(f"/novel continue {slug} unending"),
            _novel_section("steer / check"),
            _copy(f"/novel status {slug}"),
            _copy(f"/novel directions {slug}"),
            _copy(f"/novel analyze {slug}"),
            _copy(f"/novel style {slug}"),
            _copy(f"/novel mode {slug}"),
            _copy(f"/novel panel {slug} {head or official or 1}"),
            _copy(f"/novel releases {slug}"),
            _copy(f"/novel outline {slug}"),
            _copy("/menu"),
        ]
        rows = _novel_rows(
            [_novel_btn("📖 Read next", f"novel next {ref}"),
             _novel_btn("✍️ Write next", f"novel continue {ref}")],
            [_novel_btn("✍️ Chapter", f"novel continue {ref} 1"),
             _novel_btn("📚 Whole arc", f"novel arc {ref} write"),
             _novel_btn("🏁 Complete novel", f"novel complete {ref}"),
             _novel_btn("♾️ Unending", f"novel continue {ref} unending")],
            [_novel_btn("🧭 Directions", f"novel directions {ref}"),
             _novel_btn("🔍 Analyze", f"novel analyze {ref}"),
             _novel_btn("🔔 Check releases", f"novel releases {ref}")],
            [_novel_btn("🎭 Style", f"novel style {ref}"),
             _novel_btn("🎛️ Modes", f"novel mode {ref}")],
            [_novel_btn(f"{'● ' if st.get('mode') == mid else ''}"
                        f"{label}",
                        "novel mode "
                        + _novel_ref(slug, "novel mode ",
                                     " original_unending")
                        + f" {mid}")
             for mid, label, _b in NOVEL_MODES[:3]],
            [_novel_btn(f"{'● ' if st.get('mode') == mid else ''}"
                        f"{label}",
                        "novel mode "
                        + _novel_ref(slug, "novel mode ",
                                     " original_unending")
                        + f" {mid}")
             for mid, label, _b in NOVEL_MODES[3:]],
            [_novel_btn("🏠 Home", "menu")])
        return actionable("\n".join(lines), rows)

    def _novel_engine_chapter_reply(self, engine, slug: str,
                                    chapter, chat_key: str, *,
                                    page: int = 1, edit: bool = False,
                                    user: str = ""):
        """One engine chapter (official or continuation): live pager
        where the surface holds it, else the chunked long send."""
        data = engine.read(slug, chapter, user=user or chat_key)
        slug = str(data.get("slug") or slug)
        number = int(data.get("number") or chapter or 0)
        kind = str(data.get("kind") or "official")
        label = ("✍️ continuation" if kind == "continuation"
                 else "📖 official")
        title = data.get("title") or f"Chapter {number}"
        text = str(data.get("text") or "")
        head = f"{label} — chapter {number} · {title}"
        if not _reading_pager_ok(chat_key):
            chat = self._ref_from_key(chat_key)
            return self._send_long_checked(
                chat.platform, chat, f"{head}\n\n{text}")
        from ...social.chat.chunking import chunk_message
        from ...social.chat.tgbot_buttons import actionable

        pages = chunk_message(text, max_text=READING_PAGE_CHARS) or [""]
        page = min(max(1, int(page or 1)), len(pages))
        ref = _novel_ref(slug, "novel cpage ", " 888 888")
        nav = []
        if page > 1:
            nav.append(_novel_btn(
                "◀ Prev", f"novel cpage {ref} {number} {page - 1}"))
        if page < len(pages):
            nav.append(_novel_btn(
                "Next ▶", f"novel cpage {ref} {number} {page + 1}"))
        chrow = []
        if number > 1:
            chrow.append(_novel_btn(
                f"⏮ ch {number - 1}", f"novel read {ref} {number - 1}"))
        head_ch = data.get("continuation_head") or \
            data.get("official_latest") or 0
        if number and int(head_ch or 0) > number:
            chrow.append(_novel_btn(
                f"ch {number + 1} ⏭", f"novel read {ref} {number + 1}"))
        rows = _novel_rows(
            nav, chrow,
            [_novel_btn("📊 Status", f"novel status {ref}"),
             _novel_btn("🏠 Home", "menu")])
        foot = (f"— page {page} of {len(pages)} · chapter {number} "
                f"({kind}) —")
        return actionable(f"{head}\n\n{pages[page - 1]}\n\n{foot}",
                          rows, session="novel", session_edit=edit)

    def _novel_write_background(self, slug: str, chat_key: str, *,
                                label: str, work) -> str:
        """Background novel writing (continue / arc write / complete):
        start note now, chapters as they land, then a done screen
        whose buttons match what was written."""
        chat = self._ref_from_key(chat_key)
        ref = _novel_ref(slug, "novel continue ")
        try:
            self.gateway.send(
                chat.platform, chat,
                f"✍️ {label} “{slug}” — writing in the story's own "
                "voice; chapters land here as the batch finishes.\n"
                + _copy(f"/novel status {slug}"))
        except Exception as exc:  # noqa: BLE001 - note is best-effort
            record_failure("runtime_search._novel_write_background", exc)

        def _work() -> None:
            try:
                result = work() or {}
                chapters = result.get("chapters") or []
                for ch in chapters:
                    ch = ch if isinstance(ch, dict) else {}
                    self._send_long_checked(
                        chat.platform, chat,
                        f"✍️ continuation — chapter "
                        f"{ch.get('number', '?')} · "
                        f"{ch.get('title', 'new chapter')} "
                        f"({ch.get('words', '?')} words · QA: "
                        f"{_qa_text(ch.get('qa'))}"
                        + (f" · {_style_text(ch)}"
                           if _style_text(ch) else "")
                        + ")\n\n"
                        f"{ch.get('text') or ''}")
                first = chapters[0].get("number") if chapters else None
                last = chapters[-1].get("number") if chapters else None
                lines = [
                    _novel_section("continuation done"),
                    f"✍️ {len(chapters)} new continuation chapter(s) "
                    f"for “{slug}”.",
                ]
                if first:
                    lines.append(_copy(f"/novel read {slug} {first}"))
                lines += [_copy(f"/novel continue {slug}"),
                          _copy(f"/novel status {slug}"),
                          _copy("/menu")]
                fb_ref = _novel_ref(slug, "novel feedback ",
                                    f" {last} complaint")
                rows = _novel_rows(
                    [_novel_btn("📖 Read",
                                f"novel read {ref} {first}")
                     if first else None,
                     _novel_btn("✍️ Write more",
                                f"novel continue {ref}")],
                    [_novel_btn("👍 Praise",
                                f"novel feedback {fb_ref} {last} "
                                "praise"),
                     _novel_btn("⏭ Skip",
                                f"novel feedback {fb_ref} {last} "
                                "skip"),
                     _novel_btn("💬 Complaint",
                                f"novel feedback {fb_ref} {last} "
                                "complaint")] if last else [],
                    [_novel_btn("📊 Status", f"novel status {ref}"),
                     _novel_btn("🏠 Home", "menu")])
                try:
                    self.gateway.send(chat.platform, chat,
                                      "\n".join(lines), buttons=rows)
                except Exception:  # noqa: BLE001 - plain fallback
                    self._notify(chat, "\n".join(lines))
            except Exception as exc:  # noqa: BLE001
                self._notify(chat, f"⚠️ {label} failed for "
                                   f"“{slug}”: {exc}")
            finally:
                self._release_db_thread()

        threading.Thread(target=_work, name=f"novel-write-{slug}",
                         daemon=True).start()
        return ""

    def _control_novel_engine(self, verb: str, rest: str,
                              chat_key: str):
        """Engine-backed /novel verbs.  Returns the reply, or None
        to fall through to the legacy reader/continuer handler
        (official-chapter reads, plain follow, engine absent)."""
        from ...social.chat.tgbot_buttons import actionable

        user = chat_key
        try:
            engine = _novel_engine(self.context)
        except ImportError as exc:
            if verb in ("read", "next", "continue", "follow"):
                return None  # legacy path still serves these
            return f"novel engine unavailable: {exc}"
        except Exception as exc:  # noqa: BLE001 - chat surface
            if verb in ("read", "next", "continue", "follow"):
                return None
            return f"novel engine failed: {type(exc).__name__}: {exc}"

        try:
            if verb == "digest":
                bits = rest.split()
                if not bits:
                    return ("usage: /novel digest <slug> [chapters] — "
                            "one background batch of the FULL digest; "
                            "continuations stay gated until coverage "
                            "is complete")
                slug = bits[0]
                n = int(bits[1]) if len(bits) > 1 and bits[1].isdigit() \
                    else 24
                r = engine.digest_batch(slug, chapters=n) or {}
                cov = r.get("digested", 0)
                lines = [
                    _novel_section("full digest — batch done"),
                    f"📖 “{r.get('title', slug)}”",
                    f"  digested          │ {cov} of "
                    f"{r.get('total', '?')} chapters "
                    f"({r.get('percent', '?')}%)",
                    f"  ingested          │ {r.get('ingested', '?')}",
                    "  continuation ready│ "
                    + ("yes — the bible covers the whole story"
                       if r.get("complete")
                       else "not yet — keep digesting, no writing "
                            "from a partial read"),
                    _novel_section("next"),
                    _copy(f"/novel digest {slug}"),
                    _copy(f"/novel status {slug}"),
                ]
                rows = _novel_rows(
                    [_novel_btn("📊 Status",
                                f"novel status "
                                f"{_novel_ref(slug, 'novel status ')}")],
                    [_novel_btn("🏠 Home", "menu")])
                return actionable("\n".join(lines), rows)

            if verb == "seed":
                if not rest:
                    return ("usage: /novel seed <novel or chapter link> "
                            "[latest <n>] [head <n>] [title <words>] — "
                            "records the novel in the archive WITHOUT "
                            "ingesting it; full ingest later via "
                            "/novel add <same link>")
                bits = rest.split()
                url = bits[0]
                latest = head = 0
                title = ""
                i = 1
                while i < len(bits):
                    low = bits[i].lower()
                    if low == "latest" and i + 1 < len(bits) \
                            and bits[i + 1].isdigit():
                        latest = int(bits[i + 1])
                        i += 2
                    elif low == "head" and i + 1 < len(bits) \
                            and bits[i + 1].isdigit():
                        head = int(bits[i + 1])
                        i += 2
                    elif low == "title":
                        title = " ".join(bits[i + 1:])
                        break
                    else:
                        i += 1
                self._ensure_story_engine()
                r = engine.seed_follow(
                    url, latest_chapter=latest, title=title,
                    continuation_head=head,
                    note=("unofficial continuation branch written "
                          "outside the engine" if head else ""),
                    user=user) or {}
                lines = [
                    _novel_section("seeded — not ingested"),
                    f"📖 “{r.get('title', url)}”"
                    + (f" [{r['source']}]" if r.get("source") else ""),
                    f"  slug              │ {r.get('slug', '?')}",
                    f"  novel page        │ {r.get('url', url)}",
                    f"  chapter pattern   │ "
                    f"{r.get('chapter_url_pattern') or 'needs the list'}",
                    f"  official latest   │ ch {r.get('official_latest', '?')}",
                    f"  ingested          │ {r.get('ingested', 0)} chapters",
                    "  continuation head │ "
                    + (f"ch {r['continuation_head']} (unofficial branch)"
                       if r.get("continuation_head") else "none"),
                    _novel_section("next"),
                    _copy(f"/novel status {r.get('slug', '')}"),
                    _copy(f"/novel add {r.get('url', url)}"),
                ]
                rows = _novel_rows(
                    [_novel_btn("📊 Status",
                                f"novel status "
                                f"{_novel_ref(str(r.get('slug') or ''), '')}")],
                    [_novel_btn("🏠 Home", "menu")])
                return actionable("\n".join(lines), rows)

            if verb in ("add", "follow"):
                if not rest:
                    return ("usage: /novel add <name or link> — e.g. "
                            "/novel add cultivation online")
                pick = None
                query = rest
                m = re.match(r"^(.*?)\s+pick\s+(\d+)$", rest,
                             re.IGNORECASE)
                if m:
                    query, pick = m.group(1).strip(), int(m.group(2))
                elif verb == "follow":
                    return None  # plain follow: legacy trigger path
                self._ensure_story_engine()
                r = engine.add(query, pick=pick, user=user) or {}
                if r.get("status") == "candidates" or (
                        r.get("candidates")
                        and r.get("status") != "followed"):
                    return self._novel_candidates_reply(
                        query, r.get("candidates") or [])
                return self._novel_followed_reply(r)

            if verb == "search":
                if not rest:
                    return "usage: /novel search <title>"
                r = engine.search(rest) or {}
                candidates = r.get("candidates") or []
                if not candidates:
                    return (f"no matches for “{rest}” across the "
                            "archives.\n"
                            + _copy(f"/novel add {rest}"))
                return self._novel_candidates_reply(rest, candidates)

            if verb == "status":
                if not rest:
                    return "usage: /novel status <slug>"
                return self._novel_status_reply(
                    engine, rest.split()[0])

            if verb == "directions":
                if not rest:
                    return "usage: /novel directions <slug>"
                slug = rest.split()[0]
                r = engine.directions(slug) or {}
                slug = str(r.get("slug") or slug)
                ref = _novel_ref(slug, "novel direction ", " x")
                lines = [_novel_section("directions"),
                         f"🧭 where should “{slug}” go?"]
                buttons = []
                for d in r.get("directions") or []:
                    d = d if isinstance(d, dict) else {}
                    did = str(d.get("id") or "")
                    lines.append(
                        f"• {d.get('label') or did}"
                        + (f" — {d['summary']}" if d.get("summary")
                           else ""))
                    threads = d.get("threads") or []
                    if threads:
                        lines.append("  threads: " + ", ".join(
                            str(t) for t in threads))
                    lines.append(_copy(
                        f"/novel direction {slug} {did}"))
                    buttons.append(_novel_btn(
                        f"🧭 {str(d.get('label') or did)[:26]}",
                        f"novel direction {ref} {did}"))
                rows = _novel_rows(
                    *[[b] for b in buttons],
                    [_novel_btn("📊 Status", f"novel status {ref}"),
                     _novel_btn("🏠 Home", "menu")])
                return actionable("\n".join(lines), rows)

            if verb == "direction":
                bits = rest.split()
                if len(bits) < 2:
                    return "usage: /novel direction <slug> <id>"
                slug, direction = bits[0], " ".join(bits[1:])
                engine.set_direction(slug, direction, user=user)
                ref = _novel_ref(slug, "novel continue ")
                lines = [
                    _novel_section("direction set"),
                    f"🧭 “{slug}” now continues: {direction}",
                    _copy(f"/novel continue {slug}"),
                    _copy(f"/novel arc {slug}"),
                    _copy(f"/novel status {slug}"),
                ]
                rows = _novel_rows(
                    [_novel_btn("✍️ Write next",
                                f"novel continue {ref}"),
                     _novel_btn("📚 Plan arc", f"novel arc {ref}")],
                    [_novel_btn("📊 Status", f"novel status {ref}"),
                     _novel_btn("🏠 Home", "menu")])
                return actionable("\n".join(lines), rows)

            if verb == "arc":
                bits = rest.split()
                if not bits:
                    return ("usage: /novel arc <slug> [chapters] "
                            "[direction] | /novel arc <slug> write "
                            "[direction]")
                slug, tail = bits[0], bits[1:]
                if tail and tail[0].lower() == "write":
                    direction = " ".join(tail[1:]) or "faithful"
                    return self._novel_write_background(
                        slug, chat_key, label="writing the whole arc of",
                        work=lambda: engine.write(
                            slug, direction=direction, mode="arc",
                            user=user))
                chapters, direction = 10, "faithful"
                for tok in tail:
                    if tok.isdigit():
                        chapters = int(tok)
                    else:
                        direction = tok
                r = engine.plan_arc(slug, direction=direction,
                                    chapters=chapters) or {}
                slug = str(r.get("slug") or slug)
                arc = r.get("arc") or {}
                briefs = (arc.get("briefs") or arc.get("chapters")
                          if isinstance(arc, dict) else arc) or []
                ref = _novel_ref(slug, "novel arc ", " write")
                lines = [_novel_section("arc plan"),
                         f"📚 “{slug}” — {len(briefs)} chapter(s), "
                         f"direction: {r.get('direction') or direction}"]
                lines += _brief_lines(briefs)
                lines += [_copy(f"/novel arc {slug} write"),
                          _copy(f"/novel continue {slug}"),
                          _copy(f"/novel status {slug}")]
                rows = _novel_rows(
                    [_novel_btn("📚 Write whole arc",
                                f"novel arc {ref} write"),
                     _novel_btn("✍️ Chapter",
                                f"novel continue {ref} 1")],
                    [_novel_btn("📊 Status", f"novel status {ref}"),
                     _novel_btn("🏠 Home", "menu")])
                return actionable("\n".join(lines), rows)

            if verb == "outline":
                bits = rest.split()
                if not bits:
                    return "usage: /novel outline <slug> [direction]"
                slug = bits[0]
                direction = " ".join(bits[1:]) or "faithful"
                r = engine.plan_completion(
                    slug, direction=direction) or {}
                outline = r.get("outline") or r
                ref = _novel_ref(slug, "novel complete ")
                lines = [_novel_section("completion outline"),
                         f"🏁 how “{slug}” ends "
                         f"(direction: {direction}):"]
                lines += _outline_lines(outline)
                lines += [_copy(f"/novel complete {slug}"),
                          _copy(f"/novel directions {slug}"),
                          _copy(f"/novel status {slug}")]
                rows = _novel_rows(
                    [_novel_btn("🏁 Complete novel",
                                f"novel complete {ref}"),
                     _novel_btn("🧭 Directions",
                                f"novel directions {ref}")],
                    [_novel_btn("📊 Status", f"novel status {ref}"),
                     _novel_btn("🏠 Home", "menu")])
                return actionable("\n".join(lines), rows)

            if verb == "complete":
                bits = rest.split()
                if not bits:
                    return "usage: /novel complete <slug> [direction]"
                slug = bits[0]
                direction = " ".join(bits[1:]) or "faithful"
                return self._novel_write_background(
                    slug, chat_key, label="completing",
                    work=lambda: engine.complete(
                        slug, direction=direction, user=user))

            if verb == "continue":
                bits = rest.split()
                if not bits:
                    return ("usage: /novel continue <slug> [n] "
                            "[direction|mode] | /novel continue "
                            "<slug> unending [n] — writes n "
                            "continuation "
                            "chapters in the story's voice")
                slug, n, direction, mode = bits[0], 1, "faithful", "chapter"
                for tok in bits[1:]:
                    if tok.isdigit():
                        n = int(tok)
                    elif tok.lower() in _NOVEL_MODE_IDS \
                            or tok.lower() in _LEGACY_WRITE_MODES:
                        mode = tok.lower()
                    else:
                        direction = tok
                n = max(1, n)
                cap_raw = os.environ.get("NM_NOVEL_CONTINUE_MAX", "")
                if cap_raw.strip().isdigit() and int(cap_raw) > 0:
                    n = min(n, int(cap_raw))
                label = (f"continuing [{mode}] ({n} chapter(s) now)"
                         if mode != "chapter"
                         else f"continuing ({n} chapter(s))")
                return self._novel_write_background(
                    slug, chat_key, label=label,
                    work=lambda: engine.write(
                        slug, n=n, direction=direction, user=user,
                        mode=mode))

            if verb == "read":
                bits = rest.split()
                if not bits:
                    return "usage: /novel read <slug> [chapter]"
                slug = bits[0]
                chapter = int(bits[1]) if len(bits) > 1 \
                    and bits[1].isdigit() else 0
                if not chapter:
                    return None  # resume: legacy reader
                try:
                    st = engine.status(slug) or {}
                    official = st.get("official_latest")
                except Exception as exc:  # noqa: BLE001
                    record_failure(
                        "runtime_search._control_novel.read.status",
                        exc)
                    official = None
                if official is not None and chapter <= int(official):
                    return None  # official chapter: legacy pager
                if official is None:
                    # Unknown boundary: only take over a chapter the
                    # engine itself calls a continuation.
                    try:
                        probe = engine.read(slug, chapter, user=user)
                    except Exception:  # noqa: BLE001
                        return None
                    if (probe or {}).get("kind") != "continuation":
                        return None
                return self._novel_engine_chapter_reply(
                    engine, slug, chapter, chat_key)

            if verb == "cpage":
                bits = rest.split()
                if len(bits) < 3 or not bits[1].isdigit() \
                        or not bits[2].isdigit():
                    return "usage: /novel cpage <slug> <chapter> <page>"
                return self._novel_engine_chapter_reply(
                    engine, bits[0], int(bits[1]), chat_key,
                    page=int(bits[2]), edit=True)

            if verb == "next":
                if not rest:
                    return "usage: /novel next <slug>"
                slug = rest.split()[0]
                try:
                    return self._novel_engine_chapter_reply(
                        engine, slug, None, chat_key)
                except Exception as exc:  # noqa: BLE001
                    record_failure(
                        "runtime_search._control_novel.next", exc)
                    return None  # legacy next still serves

            if verb == "releases":
                if not rest:
                    return "usage: /novel releases <slug>"
                slug = rest.split()[0]
                r = engine.check_releases(slug) or {}
                slug = str(r.get("slug") or slug)
                new = int(r.get("new_chapters") or 0)
                ref = _novel_ref(slug, "novel reconcile ")
                lines = [
                    _novel_section("release check"),
                    f"🔔 “{slug}” — official latest ch "
                    f"{r.get('official_latest', '?')}",
                    f"  new official chapters │ {new}",
                    "  divergence            │ "
                    + (f"from ch {r['divergence_chapter']}"
                       if r.get("divergence_chapter") else "none"),
                ]
                if new:
                    lines += [
                        "the author published past where the "
                        "continuation diverged — reconcile decides "
                        "what survives:",
                        _copy(f"/novel reconcile {slug} keep_both"),
                        _copy(f"/novel reconcile {slug} adopt_official"),
                        _copy(f"/novel reconcile {slug} merge"),
                    ]
                lines.append(_copy(f"/novel status {slug}"))
                rows = _novel_rows(
                    [_novel_btn("🔀 Reconcile",
                                f"novel reconcile {ref}")] if new
                    else [],
                    [_novel_btn("📊 Status", f"novel status {ref}"),
                     _novel_btn("🏠 Home", "menu")])
                return actionable("\n".join(lines), rows)

            if verb == "reconcile":
                bits = rest.split()
                if not bits:
                    return ("usage: /novel reconcile <slug> "
                            "[keep_both|adopt_official|merge]")
                slug = bits[0]
                mode = bits[1].lower() if len(bits) > 1 else "keep_both"
                if mode not in ("keep_both", "adopt_official",
                                "merge"):
                    return ("usage: /novel reconcile <slug> "
                            "[keep_both|adopt_official|merge]")
                r = engine.reconcile(slug, mode=mode) or {}
                ref = _novel_ref(slug, "novel status ")
                lines = [_novel_section("reconciled"),
                         f"🔀 “{slug}” — mode: {mode}"]
                for k, v in r.items():
                    if isinstance(v, (dict, list)):
                        lines.append(f"  {k}: {len(v)} item(s)")
                    else:
                        lines.append(f"  {k}: {v}")
                lines += [_copy(f"/novel status {slug}"),
                          _copy(f"/novel next {slug}"),
                          _copy("/menu")]
                rows = _novel_rows(
                    [_novel_btn("📖 Read next", f"novel next {ref}"),
                     _novel_btn("📊 Status", f"novel status {ref}")],
                    [_novel_btn("🏠 Home", "menu")])
                return actionable("\n".join(lines), rows)

            if verb == "analyze":
                if not rest:
                    return "usage: /novel analyze <slug>"
                slug = rest.split()[0]
                r = engine.analyze(slug) or {}
                slug = str(r.get("slug") or slug)
                ref = _novel_ref(slug, "novel directions ")
                lines = [_novel_section("analysis"),
                         f"🔍 “{r.get('title') or slug}” — themes, "
                         "trajectory, motivations"]
                for key, label in (
                        ("themes", "themes"),
                        ("trajectory", "trajectory"),
                        ("motivations", "motivations"),
                        ("character_motivations",
                         "character motivations"),
                        ("characters", "character motivations"),
                        ("building_toward", "building toward"),
                        ("setups_awaiting_payoff",
                         "setups awaiting payoff"),
                        ("power_dynamics", "power dynamics"),
                        ("tone", "tone"), ("voice", "voice"),
                        ("arcs", "arcs"),
                        ("open_threads", "open threads"),
                        ("summary", "summary")):
                    val = r.get(key)
                    if not val:
                        continue
                    lines.append(_novel_section(label))
                    if isinstance(val, list):
                        for item in val:
                            if isinstance(item, dict):
                                name = (item.get("name")
                                        or item.get("character")
                                        or item.get("theme")
                                        or item.get("thread")
                                        or item.get("title") or "")
                                body = (item.get("summary")
                                        or item.get("motivation")
                                        or item.get("description")
                                        or item.get("note")
                                        or item.get("arc") or "")
                                lines.append(
                                    f"• {name}" + (f" — {body}"
                                                   if body else ""))
                            else:
                                lines.append(f"• {item}")
                    elif isinstance(val, dict):
                        lines += [f"• {k}: {v}"
                                  for k, v in val.items()]
                    else:
                        lines.append(str(val))
                lines += [_copy(f"/novel directions {slug}"),
                          _copy(f"/novel continue {slug}"),
                          _copy(f"/novel status {slug}"),
                          _copy("/menu")]
                rows = _novel_rows(
                    [_novel_btn("🧭 Directions",
                                f"novel directions {ref}"),
                     _novel_btn("✍️ Write next",
                                f"novel continue {ref}")],
                    [_novel_btn("📊 Status", f"novel status {ref}"),
                     _novel_btn("🏠 Home", "menu")])
                return actionable("\n".join(lines), rows)

            if verb == "original":
                if not rest:
                    return ("usage: /novel original <premise> [genre] "
                            "— creates your own story, novel-engine "
                            "standard")
                bits = rest.split()
                genres = {"mystery", "thriller", "horror", "scifi",
                          "sci-fi", "fantasy", "romance", "cultivation",
                          "xianxia", "wuxia", "litrpg", "progression"}
                genre = ""
                if len(bits) > 1 and bits[-1].lower() in genres:
                    genre = bits.pop().lower()
                premise = " ".join(bits).strip()
                if not premise:
                    return "usage: /novel original <premise> [genre]"
                chat = self._ref_from_key(chat_key)
                try:
                    self.gateway.send(
                        chat.platform, chat,
                        f"✍️ creating your original"
                        f"{f' [{genre}]' if genre else ''} — "
                        f"“{premise[:80]}”…")
                except Exception as exc:  # noqa: BLE001
                    record_failure(
                        "runtime_search._control_novel.original", exc)

                def _original_work() -> None:
                    try:
                        r = engine.create_original(
                            premise, genre=genre, user=user) or {}
                        slug = str(r.get("slug") or "")
                        chapters = r.get("chapters") or []
                        if not chapters and isinstance(
                                r.get("chapter_1"), dict):
                            chapters = [r["chapter_1"]]
                        for ch in chapters:
                            ch = ch if isinstance(ch, dict) else {}
                            if ch.get("text"):
                                self._send_long_checked(
                                    chat.platform, chat,
                                    f"📖 {ch.get('title', 'chapter 1')}"
                                    f"\n\n{ch['text']}")
                        lines = [
                            _novel_section("original created"),
                            f"📖 “{r.get('title') or premise[:60]}”"
                            + (f" [{genre}]" if genre else "")
                            + " — your story stands on its own now.",
                        ]
                        if slug:
                            lines += [
                                _copy(f"/novel read {slug}"),
                                _copy(f"/novel continue {slug}"),
                                _copy(f"/novel continue {slug} unending"),
                                _copy(f"/novel status {slug}"),
                            ]
                        ref = _novel_ref(slug, "novel continue ")
                        rows = _novel_rows(
                            [_novel_btn("📖 Read",
                                        f"novel read {ref}"),
                             _novel_btn("✍️ Write next",
                                        f"novel continue {ref}"),
                             _novel_btn("♾️ Unending",
                                        f"novel continue {ref} "
                                        "unending")],
                            [_novel_btn("📊 Status",
                                        f"novel status {ref}"),
                             _novel_btn("🏠 Home", "menu")]) \
                            if slug else _novel_rows(
                                [_novel_btn("🏠 Home", "menu")])
                        try:
                            self.gateway.send(chat.platform, chat,
                                              "\n".join(lines),
                                              buttons=rows)
                        except Exception:  # noqa: BLE001
                            self._notify(chat, "\n".join(lines))
                    except Exception as exc:  # noqa: BLE001
                        self._notify(chat,
                                     f"⚠️ original failed: {exc}")
                    finally:
                        self._release_db_thread()

                threading.Thread(target=_original_work,
                                 name="novel-original",
                                 daemon=True).start()
                return ""

            if verb == "mode":
                bits = rest.split()
                if not bits:
                    return "usage: /novel mode <slug> [mode]"
                slug = bits[0]
                if len(bits) > 1:
                    mode = bits[1].lower()
                    if mode not in _NOVEL_MODE_IDS:
                        return ("usage: /novel mode <slug> <"
                                + "|".join(m for m, _l, _b
                                           in NOVEL_MODES) + ">")
                    engine.set_mode(slug, mode, user=user)
                    ref = _novel_ref(slug, "novel continue ")
                    lines = [
                        _novel_section("mode set"),
                        f"🎛️ “{slug}” mode: {mode}",
                        _copy(f"/novel continue {slug} 1 {mode}"),
                        _copy(f"/novel mode {slug}"),
                        _copy(f"/novel status {slug}"),
                    ]
                    rows = _novel_rows(
                        [_novel_btn("✍️ Write next",
                                    f"novel continue {ref} 1 {mode}"),
                         _novel_btn("🎛️ Modes",
                                    f"novel mode {ref}")],
                        [_novel_btn("📊 Status",
                                    f"novel status {ref}"),
                         _novel_btn("🏠 Home", "menu")])
                    return actionable("\n".join(lines), rows)
                current = ""
                try:
                    current = str((engine.status(slug) or {}).get(
                        "mode") or "")
                except Exception as exc:  # noqa: BLE001
                    record_failure(
                        "runtime_search._control_novel.mode", exc)
                ref = _novel_ref(slug, "novel mode ",
                                 " original_unending")
                lines = [_novel_section("novel modes"),
                         f"🎛️ how should “{slug}” run?"
                         + (f" (current: {current})" if current
                            else "")]
                buttons = []
                for mid, label, blurb in NOVEL_MODES:
                    mark = "● " if mid == current else ""
                    lines.append(f"{mark}{label} — {blurb}")
                    lines.append(_copy(f"/novel mode {slug} {mid}"))
                    lines.append(_copy(
                        f"/novel continue {slug} 1 {mid}"))
                    buttons.append(_novel_btn(
                        f"{mark}{label}", f"novel mode {ref} {mid}"))
                rows = _novel_rows(
                    buttons[:3], buttons[3:],
                    [_novel_btn("📊 Status", f"novel status {ref}"),
                     _novel_btn("🏠 Home", "menu")])
                return actionable("\n".join(lines), rows)

            if verb == "style":
                if not rest:
                    return "usage: /novel style <slug>"
                slug = rest.split()[0]
                r = engine.style_profile(slug) or {}
                slug = str(r.get("slug") or slug)
                ref = _novel_ref(slug, "novel analyze ")
                lines = [_novel_section("style fingerprint"),
                         f"🎭 “{r.get('title') or slug}” — the "
                         "author's fingerprint and its ranges"]

                def _render(label, val, indent=""):
                    if isinstance(val, dict):
                        if {"min", "max"} <= set(val) or \
                                {"low", "high"} <= set(val):
                            lo = val.get("min", val.get("low"))
                            hi = val.get("max", val.get("high"))
                            mean = val.get("mean", val.get("avg"))
                            lines.append(
                                f"{indent}• {label}: {lo}–{hi}"
                                + (f" (mean {mean})"
                                   if mean is not None else ""))
                            return
                        lines.append(f"{indent}{label}:")
                        for k, v in val.items():
                            _render(k, v, indent + "  ")
                    elif isinstance(val, list):
                        lines.append(f"{indent}• {label}: "
                                     + ", ".join(str(x) for x in val))
                    else:
                        lines.append(f"{indent}• {label}: {val}")

                for key in ("fingerprint", "profile", "aggregate",
                            "human_ranges", "ranges",
                            "metrics", "features", "voice"):
                    if r.get(key):
                        lines.append(_novel_section(key))
                        _render(key, r[key])
                for key, val in r.items():
                    if key not in ("slug", "title", "fingerprint",
                                   "profile", "aggregate",
                                   "human_ranges", "ranges", "metrics",
                                   "features", "voice"):
                        _render(key, val)
                lines += [_copy(f"/novel analyze {slug}"),
                          _copy(f"/novel continue {slug}"),
                          _copy(f"/novel status {slug}"),
                          _copy("/menu")]
                rows = _novel_rows(
                    [_novel_btn("🔍 Analyze",
                                f"novel analyze {ref}"),
                     _novel_btn("✍️ Write next",
                                f"novel continue {ref}")],
                    [_novel_btn("📊 Status", f"novel status {ref}"),
                     _novel_btn("🏠 Home", "menu")])
                return actionable("\n".join(lines), rows)

            if verb == "feedback":
                bits = rest.split(None, 2)
                if len(bits) < 3 or not bits[1].isdigit():
                    return ("usage: /novel feedback <slug> <chapter> "
                            "<continue|skip|praise|complaint|text>")
                slug, chapter, reaction = bits[0], int(bits[1]), bits[2]
                r = engine.feedback(slug, chapter, reaction,
                                    user=user) or {}
                ref = _novel_ref(slug, "novel continue ")
                lines = [
                    _novel_section("feedback noted"),
                    f"💬 “{slug}” ch {chapter}: {reaction} — noted; "
                    "it steers what she writes next.",
                ]
                if isinstance(r, dict):
                    for k, v in r.items():
                        if not isinstance(v, (dict, list)):
                            lines.append(f"  {k}: {v}")
                lines += [_copy(f"/novel next {slug}"),
                          _copy(f"/novel continue {slug}"),
                          _copy(f"/novel status {slug}")]
                rows = _novel_rows(
                    [_novel_btn("📖 Read next", f"novel next {ref}"),
                     _novel_btn("✍️ Write next",
                                f"novel continue {ref}")],
                    [_novel_btn("📊 Status", f"novel status {ref}"),
                     _novel_btn("🏠 Home", "menu")])
                return actionable("\n".join(lines), rows)

            if verb == "demo":
                title = rest.strip()
                chat = self._ref_from_key(chat_key)
                try:
                    house = _literary_house(self.context)
                except Exception as exc:  # noqa: BLE001
                    record_failure(
                        "runtime_search._control_novel.demo.house",
                        exc)
                    house = None
                try:
                    self.gateway.send(
                        chat.platform, chat,
                        "🏛️ novel demo — the whole house, end to "
                        "end: add/import → analyze → outline → "
                        "write → editor/critic/beta panel → "
                        "delivered sample.")
                except Exception as exc:  # noqa: BLE001
                    record_failure(
                        "runtime_search._control_novel.demo", exc)

                def _demo_work() -> None:
                    try:
                        from ...books.tools import _run_novel_demo

                        def _progress(stage):
                            try:
                                self.gateway.send(
                                    chat.platform, chat,
                                    f"⏳ demo stage: {stage}…")
                            except Exception:  # noqa: BLE001
                                pass

                        r = _run_novel_demo(
                            self.context, title=title, user=user,
                            progress=_progress, engine=engine,
                            house=house)
                        slug = str(r.get("slug") or "")
                        chapter = r.get("chapter") or {}
                        metrics = r.get("metrics") or {}
                        if chapter.get("text"):
                            metric_line = " · ".join(
                                f"{k} {v}" for k, v in metrics.items()
                                if v is not None)
                            self._send_long_checked(
                                chat.platform, chat,
                                f"✍️ demo sample — {slug} chapter "
                                f"{chapter.get('number', '?')} · "
                                f"{chapter.get('title', '')} "
                                f"({chapter.get('words', '?')} "
                                f"words)\nmetrics: {metric_line}\n\n"
                                f"{chapter['text']}")
                        lines = [_novel_section("demo done")]
                        for stage in r.get("stages") or []:
                            mark = "✓" if stage.get("ok") else "✗"
                            lines.append(
                                f"  {mark} {stage.get('stage')}"
                                + (f" — {stage['error']}"
                                   if stage.get("error") else ""))
                        number = chapter.get("number")
                        if slug and number:
                            lines += [
                                _copy(f"/novel read {slug} {number}"),
                                _copy(f"/novel scores {slug}"),
                                _copy(f"/novel panel {slug} "
                                      f"{number}"),
                                _copy(f"/novel feedback {slug} "
                                      f"{number} praise"),
                                _copy(f"/novel status {slug}"),
                            ]
                        lines.append(_copy("/menu"))
                        ref = _novel_ref(
                            slug, "novel feedback ",
                            f" {number} complaint")
                        rows = _novel_rows(
                            [_novel_btn(
                                "👍 Praise",
                                f"novel feedback {ref} {number} "
                                "praise"),
                             _novel_btn(
                                 "⏭ Skip",
                                 f"novel feedback {ref} {number} "
                                 "skip"),
                             _novel_btn(
                                 "💬 Complaint",
                                 f"novel feedback {ref} {number} "
                                 "complaint")],
                            [_novel_btn("📊 Scores",
                                        f"novel scores {ref}"),
                             _novel_btn("🏛️ House",
                                        "novel house")],
                            [_novel_btn("🏠 Home", "menu")]) \
                            if slug and number else _novel_rows(
                                [_novel_btn("🏠 Home", "menu")])
                        try:
                            self.gateway.send(chat.platform, chat,
                                              "\n".join(lines),
                                              buttons=rows)
                        except Exception:  # noqa: BLE001
                            self._notify(chat, "\n".join(lines))
                    except Exception as exc:  # noqa: BLE001
                        self._notify(chat,
                                     f"⚠️ demo failed: {exc}")
                    finally:
                        self._release_db_thread()

                threading.Thread(target=_demo_work,
                                 name="novel-demo",
                                 daemon=True).start()
                return ""

            if verb == "scores":
                if not rest:
                    return "usage: /novel scores <slug>"
                slug = rest.split()[0]
                from ...books.tools import _novel_scores

                r = _novel_scores(engine, slug)
                rows_data = r.get("chapters") or []
                ref = _novel_ref(slug, "novel status ")
                lines = [_novel_section("qa scores"),
                         f"📊 “{slug}” — per-chapter QA trend"]
                if not rows_data:
                    lines.append("no stored chapter scores yet — "
                                 "write a chapter first:")
                    lines.append(_copy(f"/novel continue {slug}"))
                for row in rows_data:
                    if not isinstance(row, dict):
                        lines.append(f"  {row}")
                        continue
                    scores = row.get("scores") \
                        if isinstance(row.get("scores"), dict) \
                        else row
                    overall = scores.get("overall",
                                         row.get("score"))
                    bar = ""
                    if isinstance(overall, (int, float)):
                        filled = max(0, min(10, round(overall * 10)))
                        bar = "█" * filled + "░" * (10 - filled)
                    bits = [f"{k} {scores[k]}" for k in
                            ("continuity", "repetition", "tension",
                             "human_likeness", "style")
                            if scores.get(k) is not None]
                    lines.append(
                        f"  ch {row.get('number') or row.get('chapter') or '?'}"
                        f" │ {bar} {overall if overall is not None else '?'}"
                        + (f" · {' · '.join(bits)}" if bits else ""))
                lines += [_copy(f"/novel status {slug}"),
                          _copy(f"/novel continue {slug}"),
                          _copy("/menu")]
                rows = _novel_rows(
                    [_novel_btn("✍️ Write next",
                                f"novel continue {ref}"),
                     _novel_btn("📊 Status", f"novel status {ref}")],
                    [_novel_btn("🏠 Home", "menu")])
                return actionable("\n".join(lines), rows)

            if verb == "cadence":
                bits = rest.split()
                if len(bits) < 2 or bits[1].lower() not in (
                        "daily", "weekly", "off"):
                    return ("usage: /novel cadence <slug> "
                            "daily|weekly|off [hour]")
                slug, cadence = bits[0], bits[1].lower()
                hour = int(bits[2]) if len(bits) > 2 \
                    and bits[2].isdigit() else 9
                from ...books.tools import _novel_cadence_set

                r = _novel_cadence_set(self.context, slug, cadence,
                                       hour)
                ref = _novel_ref(slug, "novel status ")
                if cadence == "off":
                    headline = f"🕘 “{slug}” chapter drops: off"
                else:
                    headline = (f"🕘 “{slug}” drops a chapter "
                                f"{cadence} at {hour:02d}:00")
                lines = [_novel_section("cadence"), headline,
                         f"  persisted │ {r.get('persisted')}"]
                if r.get("scheduled"):
                    lines.append("  scheduler │ job registered: "
                                 f"{r.get('job_name')} "
                                 f"({r.get('spec')})")
                elif r.get("hook_needed"):
                    lines.append(
                        "  scheduler │ no scheduler reachable here "
                        "— setting persisted; boot hook must "
                        f"register job {r.get('job_name')!r} "
                        f"spec {r.get('spec')!r} → novel_write "
                        f"slug={slug}")
                lines += [_copy(f"/novel cadence {slug} daily {hour}"),
                          _copy(f"/novel cadence {slug} weekly {hour}"),
                          _copy(f"/novel cadence {slug} off"),
                          _copy(f"/novel status {slug}"),
                          _copy("/menu")]
                rows = _novel_rows(
                    [_novel_btn("🕘 Daily",
                                f"novel cadence {ref} daily {hour}"),
                     _novel_btn("🕘 Weekly",
                                f"novel cadence {ref} weekly {hour}"),
                     _novel_btn("⏹ Off",
                                f"novel cadence {ref} off")],
                    [_novel_btn("📊 Status", f"novel status {ref}"),
                     _novel_btn("🏠 Home", "menu")])
                return actionable("\n".join(lines), rows)

            if verb == "universe":
                bits = rest.split()
                if bits and bits[0].lower() == "link":
                    tail = bits[1:]
                    name = ""
                    if "as" in tail:
                        i = tail.index("as")
                        name = " ".join(tail[i + 1:])
                        tail = tail[:i]
                    if len(tail) < 2:
                        return ("usage: /novel universe link <slug1> "
                                "<slug2> [...] [as <name>]")
                    r = engine.link_universe(tail, name=name) or {}
                    members = r.get("members") or tail
                    lines = [_novel_section("universe linked"),
                             f"🌌 {r.get('name') or name or 'universe'}"
                             f" — {len(members)} stories share one "
                             "world now:"]
                    buttons = []
                    for m in members:
                        mslug = str(m.get("slug") or m) \
                            if isinstance(m, dict) else str(m)
                        title = m.get("title") if isinstance(m, dict) \
                            else ""
                        lines.append(f"• {title or mslug}")
                        lines.append(_copy(f"/novel status {mslug}"))
                        buttons.append(_novel_btn(
                            f"📖 {str(title or mslug)[:26]}",
                            "novel status "
                            + _novel_ref(mslug, "novel status ")))
                    rows = _novel_rows(
                        *[[b] for b in buttons],
                        [_novel_btn("🏠 Home", "menu")])
                    return actionable("\n".join(lines), rows)
                if not bits:
                    return ("usage: /novel universe <slug> | /novel "
                            "universe link <slug1> <slug2> [as <name>]")
                slug = bits[0]
                r = engine.universe(slug) or {}
                members = r.get("members") or []
                if not members:
                    return (f"“{slug}” isn't linked into a universe "
                            "yet.\n" + _copy(
                                f"/novel universe link {slug} <slug2>"))
                lines = [_novel_section("universe"),
                         f"🌌 {r.get('name') or 'universe'} — "
                         f"{len(members)} linked stories:"]
                buttons = []
                for m in members:
                    mslug = str(m.get("slug") or m) \
                        if isinstance(m, dict) else str(m)
                    title = m.get("title") if isinstance(m, dict) else ""
                    lines.append(f"• {title or mslug}"
                                 + (" (this one)" if mslug == slug
                                    else ""))
                    lines.append(_copy(f"/novel status {mslug}"))
                    buttons.append(_novel_btn(
                        f"📖 {str(title or mslug)[:26]}",
                        "novel status "
                        + _novel_ref(mslug, "novel status ")))
                rows = _novel_rows(*[[b] for b in buttons],
                                   [_novel_btn("🏠 Home", "menu")])
                return actionable("\n".join(lines), rows)
        except Exception as exc:  # noqa: BLE001 - chat surface
            record_failure(f"runtime_search._control_novel.{verb}", exc)
            return f"novel {verb} failed: {type(exc).__name__}: {exc}"
        return None

    # ── literary house (/novel house|personas|persona|ask|convene) ──
    def _control_novel_house(self, verb: str, rest: str,
                             chat_key: str):
        from ...social.chat.tgbot_buttons import actionable

        try:
            house = _literary_house(self.context)
        except ImportError as exc:
            return f"literary house unavailable: {exc}"
        except Exception as exc:  # noqa: BLE001 - chat surface
            return (f"literary house failed: "
                    f"{type(exc).__name__}: {exc}")

        def _persona_lines(personas):
            lines, buttons = [], []
            for p in personas or []:
                if isinstance(p, dict):
                    name = str(p.get("name") or p.get("id") or "?")
                    role = p.get("role") or ""
                    genre = p.get("genre") or ""
                    voice = p.get("voice") or ""
                else:
                    name, role, genre, voice = str(p), "", "", ""
                lines.append(
                    f"• {name}"
                    + (f" — {role}" if role else "")
                    + (f" [{genre}]" if genre else "")
                    + (f": {voice}" if voice else ""))
                lines.append(_copy(f"/novel persona {name}"))
                lines.append(_copy(f"/novel ask {name} <task>"))
                ref = _novel_ref(name, "novel persona ")
                buttons.append(_novel_btn(f"🖋️ {name[:26]}",
                                          f"novel persona {ref}"))
            return lines, buttons

        try:
            if verb == "house":
                r = house.roster() or {}
                if isinstance(r, list):
                    r = {"personas": r}
                lines = [_novel_section("literary house"),
                         "🏛️ the house roster — authors, poets, "
                         "editors and critics on staff"]
                roles = r.get("roles") or []
                tiers = r.get("model_tiers") or r.get("tiers") or {}
                role_names = []
                if roles:
                    lines.append(_novel_section("team by role"))
                for role in roles:
                    if isinstance(role, dict):
                        rname = str(role.get("role")
                                    or role.get("name") or "")
                        count = role.get("count")
                        tier = (role.get("model_tier")
                                or role.get("tier")
                                or role.get("model")
                                or (tiers.get(rname)
                                    if isinstance(tiers, dict)
                                    else None))
                        members = role.get("personas") or \
                            role.get("members") or []
                        names = [str(m.get("name") or m)
                                 if isinstance(m, dict) else str(m)
                                 for m in members]
                        lines.append(
                            f"• {rname}"
                            + (f" — {count} persona(s)"
                               if count is not None else "")
                            + (f" · model tier: {tier}" if tier
                               else "")
                            + (f" · {', '.join(names)}" if names
                               else ""))
                    else:
                        rname = str(role)
                        tier = tiers.get(rname) \
                            if isinstance(tiers, dict) else None
                        lines.append(
                            f"• {rname}"
                            + (f" · model tier: {tier}" if tier
                               else ""))
                    if rname:
                        role_names.append(rname)
                        lines.append(_copy(f"/novel personas {rname}"))
                team = r.get("team")
                if isinstance(team, (dict, list)) and team:
                    lines.append(_novel_section("team"))
                    if isinstance(team, dict):
                        for role_name, members in team.items():
                            names = [str(m.get("name") or m)
                                     if isinstance(m, dict)
                                     else str(m)
                                     for m in (members or [])]
                            tier = tiers.get(role_name) \
                                if isinstance(tiers, dict) else None
                            lines.append(
                                f"• {role_name}: "
                                + ", ".join(names)
                                + (f" · model tier: {tier}"
                                   if tier else ""))
                    else:
                        for member in team:
                            lines.append(f"• {member}")
                queue = r.get("queue") or r.get("commissions")
                if queue:
                    lines.append(
                        f"  commissions queued │ {len(queue)}")
                personas = r.get("personas") or r.get("members") or []
                if personas:
                    lines.append(_novel_section("personas"))
                    plines, _ = _persona_lines(personas)
                    lines += plines
                for key, val in r.items():
                    if key not in ("roles", "personas", "members") \
                            and not isinstance(val, (dict, list)):
                        lines.append(f"  {key}: {val}")
                lines += [_copy("/novel personas"),
                          _copy("/novel persona create <role> <name>"),
                          _copy("/novel convene <task>"),
                          _copy("/novel debate <topic>"),
                          _copy("/novel queue"),
                          _copy("/menu")]
                buttons = [_novel_btn(
                    f"🏛️ {role[:26]}",
                    "novel personas "
                    + _novel_ref(role, "novel personas "))
                    for role in role_names]
                rows = _novel_rows(
                    *[[b] for b in buttons],
                    [_novel_btn("🖋️ All personas", "novel personas"),
                     _novel_btn("🏠 Home", "menu")])
                return actionable("\n".join(lines), rows)

            if verb == "personas":
                role = rest.split()[0] if rest else None
                r = house.list_personas(role=role)
                personas = r.get("personas") if isinstance(r, dict) \
                    else r
                lines = [_novel_section("personas"),
                         f"🖋️ {role or 'all'} personas "
                         f"({len(personas or [])}):"]
                plines, buttons = _persona_lines(personas)
                lines += plines or ["  none yet — create one:"]
                lines += [_copy("/novel persona create <role> <name> "
                                "[genre]"),
                          _copy("/novel house"), _copy("/menu")]
                rows = _novel_rows(
                    *[[b] for b in buttons],
                    [_novel_btn("🏛️ House", "novel house"),
                     _novel_btn("🏠 Home", "menu")])
                return actionable("\n".join(lines), rows)

            if verb == "persona":
                bits = rest.split()
                if bits and bits[0].lower() == "create":
                    if len(bits) < 3:
                        return ("usage: /novel persona create <role> "
                                "<name> [genre]")
                    role, tail = bits[1], bits[2:]
                    genres = {"mystery", "thriller", "horror",
                              "scifi", "sci-fi", "fantasy", "romance",
                              "poetry", "cultivation", "xianxia",
                              "wuxia", "litrpg", "literary"}
                    genre = ""
                    if len(tail) > 1 and tail[-1].lower() in genres:
                        genre = tail.pop().lower()
                    name = " ".join(tail)
                    r = house.create_persona(role, name=name,
                                             genre=genre) or {}
                    pname = str(r.get("name") or name) \
                        if isinstance(r, dict) else name
                    lines = [
                        _novel_section("persona created"),
                        f"🖋️ {pname} joins the house as {role}"
                        + (f" [{genre}]" if genre else "") + ".",
                        _copy(f"/novel persona {pname}"),
                        _copy(f"/novel ask {pname} <task>"),
                        _copy(f"/novel personas {role}"),
                        _copy("/novel house"),
                    ]
                    ref = _novel_ref(pname, "novel persona ")
                    rows = _novel_rows(
                        [_novel_btn("🖋️ Persona",
                                    f"novel persona {ref}"),
                         _novel_btn("🏛️ House", "novel house")],
                        [_novel_btn("🏠 Home", "menu")])
                    return actionable("\n".join(lines), rows)
                if not rest:
                    return ("usage: /novel persona <name> | /novel "
                            "persona create <role> <name> [genre]")
                r = house.persona(rest) or {}
                if not isinstance(r, dict):
                    r = {"name": rest, "voice": str(r)}
                name = str(r.get("name") or rest)
                lines = [_novel_section("persona"),
                         f"🖋️ {name}"
                         + (f" — {r['role']}" if r.get("role") else "")
                         + (f" [{r['genre']}]" if r.get("genre")
                            else "")]
                for key in ("voice", "style", "bio", "description",
                            "works", "id"):
                    if r.get(key):
                        lines.append(f"  {key}: {r[key]}")
                lines += [_copy(f"/novel ask {name} <task>"),
                          _copy("/novel personas"),
                          _copy("/novel house"), _copy("/menu")]
                rows = _novel_rows(
                    [_novel_btn("🖋️ All personas", "novel personas"),
                     _novel_btn("🏛️ House", "novel house")],
                    [_novel_btn("🏠 Home", "menu")])
                return actionable("\n".join(lines), rows)

            if verb in ("ask", "convene"):
                if verb == "ask":
                    bits = rest.split(None, 1)
                    if len(bits) < 2:
                        return "usage: /novel ask <persona> <task...>"
                    persona, task = bits[0], bits[1]
                    label = f"asking {persona}"
                    work = lambda: house.work(persona, task)  # noqa: E731
                else:
                    if not rest:
                        return "usage: /novel convene <task...>"
                    persona, task = "", rest
                    label = "convening the house"
                    work = lambda: house.convene(task)  # noqa: E731
                chat = self._ref_from_key(chat_key)
                try:
                    self.gateway.send(
                        chat.platform, chat,
                        f"🏛️ {label} — “{task[:80]}”…")
                except Exception as exc:  # noqa: BLE001
                    record_failure(
                        "runtime_search._control_novel_house", exc)

                def _house_work() -> None:
                    try:
                        r = work() or {}
                        if not isinstance(r, dict):
                            r = {"text": str(r)}
                        text = str(r.get("text") or r.get("output")
                                   or "")
                        attribution = r.get("attribution") or \
                            r.get("by") or persona
                        head = "🏛️ literary house"
                        if attribution:
                            head += f" — {attribution}"
                        if text:
                            self._send_long_checked(
                                chat.platform, chat,
                                f"{head}\n\n{text}")
                        lines = [_novel_section("house done"),
                                 f"🏛️ done: “{task[:80]}”"]
                        if persona:
                            lines.append(_copy(
                                f"/novel ask {persona} <task>"))
                        lines += [_copy(f"/novel convene {task}"),
                                  _copy("/novel house"),
                                  _copy("/menu")]
                        rows = _novel_rows(
                            [_novel_btn("🏛️ House", "novel house"),
                             _novel_btn("🖋️ Personas",
                                        "novel personas")],
                            [_novel_btn("🏠 Home", "menu")])
                        try:
                            self.gateway.send(chat.platform, chat,
                                              "\n".join(lines),
                                              buttons=rows)
                        except Exception:  # noqa: BLE001
                            self._notify(chat, "\n".join(lines))
                    except Exception as exc:  # noqa: BLE001
                        self._notify(chat,
                                     f"⚠️ {label} failed: {exc}")
                    finally:
                        self._release_db_thread()

                threading.Thread(target=_house_work,
                                 name="novel-house", daemon=True).start()
                return ""
            if verb == "panel":
                bits = rest.split()
                if len(bits) < 2 or not bits[1].isdigit():
                    return ("usage: /novel panel <slug> <chapter> "
                            "[n] — parallel beta readers on one "
                            "chapter")
                slug, chapter = bits[0], int(bits[1])
                n = int(bits[2]) if len(bits) > 2 \
                    and bits[2].isdigit() else None
                chat = self._ref_from_key(chat_key)
                try:
                    self.gateway.send(
                        chat.platform, chat,
                        f"🏛️ convening the beta panel on "
                        f"“{slug}” ch {chapter} — readers in "
                        "parallel…")
                except Exception as exc:  # noqa: BLE001
                    record_failure(
                        "runtime_search._control_novel.panel", exc)

                def _panel_work() -> None:
                    try:
                        r = house.beta_panel(f"{slug}:{chapter}",
                                             n=n) or {}
                        if isinstance(r, list):
                            r = {"readers": r}
                        readers = (r.get("readers") or r.get("panel")
                                   or r.get("verdicts") or [])
                        lines = [
                            _novel_section("beta panel"),
                            f"🏛️ “{slug}” ch {chapter} — "
                            f"{len(readers)} beta reader(s)"]
                        for reader in readers:
                            if isinstance(reader, dict):
                                name = (reader.get("persona")
                                        or reader.get("name")
                                        or "reader")
                                verdict = (reader.get("verdict")
                                           or reader.get("score")
                                           or "")
                                notes = (reader.get("notes")
                                         or reader.get("note")
                                         or reader.get("summary")
                                         or "")
                                lines.append(
                                    f"• {name}"
                                    + (f" — {verdict}" if verdict
                                       else "")
                                    + (f": {notes}" if notes
                                       else ""))
                            else:
                                lines.append(f"• {reader}")
                        consensus = r.get("consensus") or \
                            r.get("summary")
                        if consensus:
                            lines.append(_novel_section("consensus"))
                            lines.append(str(consensus))
                        ref = _novel_ref(slug, "novel feedback ",
                                         f" {chapter} praise")
                        lines += [
                            _copy(f"/novel feedback {slug} "
                                  f"{chapter} praise"),
                            _copy(f"/novel feedback {slug} "
                                  f"{chapter} complaint"),
                            _copy(f"/novel read {slug} {chapter}"),
                            _copy(f"/novel status {slug}"),
                            _copy("/menu")]
                        rows = _novel_rows(
                            [_novel_btn(
                                "👍 Praise",
                                f"novel feedback {ref} {chapter} "
                                "praise"),
                             _novel_btn(
                                 "👎 Complaint",
                                 f"novel feedback {ref} {chapter} "
                                 "complaint")],
                            [_novel_btn("📖 Read chapter",
                                        f"novel read {ref} "
                                        f"{chapter}"),
                             _novel_btn("🏛️ House",
                                        "novel house")],
                            [_novel_btn("🏠 Home", "menu")])
                        try:
                            self.gateway.send(chat.platform, chat,
                                              "\n".join(lines),
                                              buttons=rows)
                        except Exception:  # noqa: BLE001
                            self._notify(chat, "\n".join(lines))
                    except Exception as exc:  # noqa: BLE001
                        self._notify(chat,
                                     f"⚠️ beta panel failed: {exc}")
                    finally:
                        self._release_db_thread()

                threading.Thread(target=_panel_work,
                                 name="novel-panel",
                                 daemon=True).start()
                return ""

            if verb == "queue":
                bits = rest.split(None, 2)
                action = bits[0].lower() if bits else ""
                if action == "add":
                    if len(bits) < 3:
                        return ("usage: /novel queue add <persona> "
                                "<task...>")
                    persona, task = bits[1], bits[2]
                    r = house.queue_work(persona, task) or {}
                    lines = [
                        _novel_section("commission queued"),
                        f"🏛️ queued for {persona}: “{task[:80]}”",
                    ]
                    if isinstance(r, dict):
                        for k, v in r.items():
                            if not isinstance(v, (dict, list)):
                                lines.append(f"  {k}: {v}")
                    lines += [_copy("/novel queue"),
                              _copy("/novel queue run"),
                              _copy("/novel house"), _copy("/menu")]
                    rows = _novel_rows(
                        [_novel_btn("▶️ Run queue",
                                    "novel queue run"),
                         _novel_btn("🏛️ House", "novel house")],
                        [_novel_btn("🏠 Home", "menu")])
                    return actionable("\n".join(lines), rows)
                if action == "run":
                    chat = self._ref_from_key(chat_key)
                    try:
                        self.gateway.send(
                            chat.platform, chat,
                            "🏛️ running the house commission "
                            "queue…")
                    except Exception as exc:  # noqa: BLE001
                        record_failure(
                            "runtime_search._control_novel.queue",
                            exc)

                    def _queue_work() -> None:
                        try:
                            r = house.run_queue() or {}
                            results = []
                            if isinstance(r, dict):
                                results = (r.get("results")
                                           or r.get("done")
                                           or r.get("commissions")
                                           or [])
                            elif isinstance(r, list):
                                results = r
                            for item in results:
                                if isinstance(item, dict) \
                                        and item.get("text"):
                                    who = item.get("attribution") \
                                        or item.get("persona") \
                                        or "the house"
                                    self._send_long_checked(
                                        chat.platform, chat,
                                        f"🏛️ {who}\n\n"
                                        f"{item['text']}")
                            lines = [
                                _novel_section("queue done"),
                                f"🏛️ {len(results)} commission(s) "
                                "completed.",
                                _copy("/novel queue"),
                                _copy("/novel house"),
                                _copy("/menu")]
                            rows = _novel_rows(
                                [_novel_btn("🏛️ House",
                                            "novel house"),
                                 _novel_btn("🖋️ Personas",
                                            "novel personas")],
                                [_novel_btn("🏠 Home", "menu")])
                            try:
                                self.gateway.send(
                                    chat.platform, chat,
                                    "\n".join(lines), buttons=rows)
                            except Exception:  # noqa: BLE001
                                self._notify(chat, "\n".join(lines))
                        except Exception as exc:  # noqa: BLE001
                            self._notify(
                                chat, f"⚠️ queue run failed: {exc}")
                        finally:
                            self._release_db_thread()

                    threading.Thread(target=_queue_work,
                                     name="novel-queue",
                                     daemon=True).start()
                    return ""
                # bare /novel queue — the commission list
                commissions = None
                lister = getattr(house, "queue", None) or \
                    getattr(house, "list_queue", None) or \
                    getattr(house, "commissions", None)
                if callable(lister):
                    r = lister() or {}
                    commissions = (r.get("queue")
                                   or r.get("commissions")
                                   if isinstance(r, dict) else r)
                else:
                    roster = house.roster() or {}
                    if isinstance(roster, dict):
                        commissions = roster.get("queue") or \
                            roster.get("commissions")
                lines = [_novel_section("house commissions")]
                if commissions:
                    for i, item in enumerate(commissions, 1):
                        if isinstance(item, dict):
                            lines.append(
                                f"{i}. {item.get('persona') or '?'}"
                                f" — {item.get('task') or ''}"
                                + (f" [{item['status']}]"
                                   if item.get("status") else ""))
                        else:
                            lines.append(f"{i}. {item}")
                else:
                    lines.append("no commissions queued.")
                lines += [
                    _copy("/novel queue add <persona> <task>"),
                    _copy("/novel queue run"),
                    _copy("/novel house"), _copy("/menu")]
                rows = _novel_rows(
                    [_novel_btn("▶️ Run queue", "novel queue run"),
                     _novel_btn("🏛️ House", "novel house")],
                    [_novel_btn("🏠 Home", "menu")])
                return actionable("\n".join(lines), rows)

            if verb == "debate":
                if not rest:
                    return "usage: /novel debate <topic...>"
                chat = self._ref_from_key(chat_key)
                try:
                    self.gateway.send(
                        chat.platform, chat,
                        f"🏛️ the house debates: “{rest[:80]}”…")
                except Exception as exc:  # noqa: BLE001
                    record_failure(
                        "runtime_search._control_novel.debate", exc)

                def _debate_work() -> None:
                    try:
                        r = house.debate(rest) or {}
                        if not isinstance(r, dict):
                            r = {"text": str(r)}
                        text = str(r.get("text")
                                   or r.get("transcript") or "")
                        if text:
                            self._send_long_checked(
                                chat.platform, chat,
                                f"🏛️ house debate — {rest[:80]}\n\n"
                                f"{text}")
                        lines = [_novel_section("debate done")]
                        if r.get("verdict") or r.get("consensus"):
                            lines.append(
                                f"verdict: {r.get('verdict') or r.get('consensus')}")
                        lines += [_copy(f"/novel debate {rest}"),
                                  _copy("/novel house"),
                                  _copy("/menu")]
                        rows = _novel_rows(
                            [_novel_btn("🏛️ House", "novel house"),
                             _novel_btn("🖋️ Personas",
                                        "novel personas")],
                            [_novel_btn("🏠 Home", "menu")])
                        try:
                            self.gateway.send(chat.platform, chat,
                                              "\n".join(lines),
                                              buttons=rows)
                        except Exception:  # noqa: BLE001
                            self._notify(chat, "\n".join(lines))
                    except Exception as exc:  # noqa: BLE001
                        self._notify(chat,
                                     f"⚠️ debate failed: {exc}")
                    finally:
                        self._release_db_thread()

                threading.Thread(target=_debate_work,
                                 name="novel-debate",
                                 daemon=True).start()
                return ""

        except Exception as exc:  # noqa: BLE001 - chat surface
            record_failure(f"runtime_search._control_novel.{verb}",
                           exc)
            return f"novel {verb} failed: {type(exc).__name__}: {exc}"
        return None

    def _control_novel(self, tail: str, chat_key: str) -> str:
        """``/novel`` — story reader + novel-continuation engine.

        add <name|link> [pick n] | search <title> | status <slug> |
        directions <slug> | direction <slug> <id> |
        arc <slug> [chapters] [direction] | arc <slug> write |
        outline <slug> | complete <slug> [direction] |
        continue <slug> [n] [direction] | continue <slug> unending [n] |
        analyze <slug> | original <premise> [genre] | read <slug> [chapter] |
        next <slug> | releases <slug> | reconcile <slug> [mode] |
        universe <slug> | universe link <slug1> <slug2> [as <name>] |
        follow <url|title> | list | sources | sync <slug> |
        write <premise> | chapter <slug> | branch … | publish … |
        scene …

        Engine verbs dispatch first (see ``_control_novel_engine``);
        official-chapter reads, plain follow and an absent engine
        fall through to the legacy reader/continuer below.  Following
        is a trigger: the reading engine fetches the whole story and
        reads it herself (library + bible digestion) in the
        background; new chapters are read on discovery.
        """
        from ...books.reader import StoryReader, ReaderError
        from ...books.continuation import StoryContinuer

        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower() if parts else "list"
        rest = parts[1].strip() if len(parts) > 1 else ""
        if verb == "caps":
            return self._books_status_reply("novel")
        if verb in ("house", "personas", "persona", "ask",
                    "convene", "panel", "queue", "debate"):
            return self._control_novel_house(verb, rest, chat_key)
        if verb in ("add", "search", "status", "directions",
                    "direction", "arc", "outline", "complete",
                    "analyze", "original", "mode", "style",
                    "feedback", "demo", "scores", "cadence",
                    "continue", "read", "next", "cpage", "releases",
                    "reconcile", "universe", "follow"):
            engine_reply = self._control_novel_engine(
                verb, rest, chat_key)
            if engine_reply is not None:
                return engine_reply
        try:
            reader = StoryReader(self.context)
        except Exception as exc:  # noqa: BLE001
            return f"novel system failed: {exc}"

        if verb == "sources":
            # Book-source state from the ONE registry (pass #89):
            # seed vs grown story sites, health, fetch outcomes,
            # candidates pending verification.
            return reader.source_status_text()

        if verb == "list":
            stories = reader.following()
            unreadable = reader.last_following_unreadable
            if not stories:
                if unreadable:
                    return (f"no readable followed stories — {unreadable} "
                            "story(ies) on disk are unreadable "
                            "(corrupt story.json)")
                return ("no stories followed yet. /novel follow <url or title> — "
                        "e.g. /novel follow my vampire system")
            # Her reading progress rides the list (the bible's
            # digested watermark per story) — the owner can SEE that
            # following leads to reading, and how far she has got.
            digested_by_slug: dict[str, int] = {}
            try:
                from ...books.bible import BibleBuilder

                bibles = BibleBuilder(self.context)
                for s in stories:
                    bible = bibles.load(s["slug"])
                    if bible is not None:
                        digested_by_slug[s["slug"]] = int(
                            bible.chapters_digested or 0)
            except Exception as exc:  # noqa: BLE001 - list still renders
                record_failure("runtime_search._control_novel.list", exc)
            lines = ["followed stories:"]
            for s in stories:
                line = (
                    f"  {s['slug']} — {s.get('title', '?')} "
                    f"[{s.get('source', '?')}] ch {s.get('current_chapter', 0)}/"
                    f"{s.get('total_chapters') or '?'}")
                if s.get("ingest_total"):
                    line += (f" · library {s.get('ingested', 0)}/"
                             f"{s['ingest_total']}"
                             + (" ✓" if s.get("library_complete") else ""))
                if digested_by_slug.get(s["slug"]):
                    line += (f" · she's read through "
                             f"{digested_by_slug[s['slug']]}")
                lines.append(line)
            if unreadable:
                lines.append(f"  ({unreadable} story(ies) on disk unreadable"
                             " — corrupt story.json)")
            return "\n".join(lines)

        if verb == "follow":
            if not rest:
                return "usage: /novel follow <url or story title>"
            self._ensure_story_engine()
            try:
                story = reader.follow(rest, chat_key=chat_key)
            except ReaderError as exc:
                return f"follow failed: {exc}"
            except Exception as exc:  # noqa: BLE001
                return f"follow failed: {type(exc).__name__}: {exc}"
            # Following is a trigger, not a download: follow() has
            # published story.followed, and the reading engine is
            # already fetching the story and reading it herself
            # (library + bible).  The reply reports the state as it
            # stands NOW and never claims chapters not yet read.
            state = reader.ingest_state(story.slug)
            digested = 0
            try:
                from ...books.bible import BibleBuilder

                bible = BibleBuilder(self.context).load(story.slug)
                digested = int(bible.chapters_digested or 0) if bible else 0
            except Exception as exc:  # noqa: BLE001 - reply still goes out
                record_failure("runtime_search._control_novel.follow", exc)
            if state["complete"] and digested >= int(state["total"] or 0) \
                    and state["total"]:
                return (f"📖 following “{story.title}” [{story.source}] — "
                        f"{state['total']} chapters, the whole story is "
                        f"in its library and she's read it through. "
                        f"/novel read {story.slug} · "
                        f"/novel continue {story.slug} writes from the "
                        f"true ending.")
            return (f"📖 following “{story.title}” [{story.source}] — "
                    f"{story.total_chapters or '?'} chapters. She's "
                    f"reading it now — fetching the chapters and "
                    f"working through them herself; "
                    f"{state['ingested']} of "
                    f"{state['total'] or story.total_chapters or '?'} "
                    f"are in its library so far, and she's read "
                    f"through {digested}. I'll ping here when she's "
                    f"through them. /novel read {story.slug} works "
                    f"meanwhile.")

        if verb in ("sync", "ingest"):
            if not rest:
                return ("usage: /novel sync <slug> — she fetches and "
                        "reads the rest of the story (resumes where "
                        "she left off)")
            try:
                slug = reader.resolve_slug(rest.split()[0])
            except ReaderError as exc:
                return f"sync failed: {exc}"
            # The same trigger the follow fires, asked for by hand:
            # the reading engine runs the read (fetch + digest) and
            # pings the outcome here.  No private thread — the work
            # rides the standing consumer, so a sync, a follow and a
            # discovery can never double-read the same story.
            self._ensure_story_engine()
            try:
                from ...books.reading_engine import TOPIC_READ_REQUESTED
                from ...core.events import Event, global_bus

                global_bus.publish(Event(
                    topic=TOPIC_READ_REQUESTED,
                    data={"slug": slug, "chat_key": chat_key},
                    source=__name__))
            except Exception as exc:  # noqa: BLE001
                record_failure("runtime_search._control_novel.sync", exc)
                return f"sync failed: {type(exc).__name__}: {exc}"
            return ("📚 she's on it — fetching and reading the rest "
                    "of the story, resuming where she left off. "
                    "I'll ping here when she's through.")

        if verb in ("read", "next"):
            if not rest:
                return f"usage: /novel {verb} <slug> [chapter]"
            bits = rest.split()
            slug, ch = bits[0], int(bits[1]) if len(bits) > 1 and bits[1].isdigit() else 0
            try:
                if verb == "next":
                    story = reader._load(slug)
                    ch = (story.current_chapter or 0) + 1
                return self._novel_chapter_reply(reader, slug, ch,
                                                  chat_key)
            except ReaderError as exc:
                return f"read failed: {exc}"
            except Exception as exc:  # noqa: BLE001
                return f"read failed: {type(exc).__name__}: {exc}"

        if verb == "page":
            # Pager continuation: novel page <ref> <chapter> <page> —
            # a button tap (or the typed equivalent) re-renders the
            # live reading message at the asked page, in place.
            bits = rest.split()
            if len(bits) < 3 or not bits[1].isdigit() \
                    or not bits[2].isdigit():
                return "usage: /novel page <story> <chapter> <page>"
            try:
                return self._novel_chapter_reply(
                    reader, bits[0], int(bits[1]), chat_key,
                    page=int(bits[2]), edit=True)
            except ReaderError as exc:
                return f"read failed: {exc}"
            except Exception as exc:  # noqa: BLE001
                return f"read failed: {type(exc).__name__}: {exc}"

        if verb == "continue":
            if not rest:
                return "usage: /novel continue <slug> [n] — writes n new chapters in the story's voice"
            bits = rest.split()
            slug = bits[0]
            n = int(bits[1]) if len(bits) > 1 and bits[1].isdigit() else 1
            # No hard cap (owner rule): NM_NOVEL_CONTINUE_MAX caps
            # only when the owner sets it; unlimited by default.
            n = max(1, n)
            _cap = os.environ.get("NM_NOVEL_CONTINUE_MAX", "")
            if _cap.strip().isdigit() and int(_cap) > 0:
                n = min(n, int(_cap))
            chat = self._ref_from_key(chat_key)
            try:
                self.gateway.send(chat.platform, chat,
                                  f"✍️ continuing the story — {n} chapter(s) "
                                  f"in its own voice…")
            except Exception as exc:  # noqa: BLE001
                record_failure("runtime_search._control_novel:499", exc)

            def _work() -> None:
                try:
                    continuer = StoryContinuer(self.context)
                    result = continuer.continue_story(slug, n=n)
                    for ch in result.get("chapters", []):
                        self._send_long_checked(
                            chat.platform, chat,
                            f"📖 {ch.get('title', 'new chapter')}\n\n"
                            f"{(ch.get('text') or '')[:5500]}")
                    self._notify(chat, f"✍️ done — {len(result.get('chapters', []))} "
                                       f"new chapter(s) for “{result.get('title', slug)}”.")
                except Exception as exc:  # noqa: BLE001
                    self._notify(chat, f"⚠️ continue failed: {exc}")
                finally:
                    self._release_db_thread()

            import threading
            threading.Thread(target=_work, name=f"novel-continue-{slug}",
                             daemon=True).start()
            return ""

        if verb == "write":
            # /novel write <premise> [genre] [novel|serial]
            if not rest:
                return ("usage: /novel write <premise> [genre] [novel|serial] — "
                        "genres: mystery thriller horror scifi fantasy romance")
            from ...books.fiction import FictionWriter
            bits = rest.split()
            genre, mode, premise = "fantasy", "novel", rest
            # trailing tokens that match a genre/mode are flags, not premise
            genres = {"mystery", "thriller", "horror", "scifi", "sci-fi",
                      "fantasy", "romance"}
            while bits and (bits[-1].lower() in genres
                            or bits[-1].lower() in ("novel", "serial")):
                tok = bits.pop().lower()
                if tok in ("novel", "serial"):
                    mode = tok
                else:
                    genre = "scifi" if tok == "sci-fi" else tok
            premise = " ".join(bits).strip()
            if not premise:
                return "give me a premise — /novel write <premise> [genre]"
            chat = self._ref_from_key(chat_key)
            try:
                self.gateway.send(chat.platform, chat,
                                  f"✍️ shaping your {genre} {mode}…")
            except Exception as exc:  # noqa: BLE001
                record_failure("runtime_search._control_novel:548", exc)

            def _wstart() -> None:
                try:
                    fw = FictionWriter(self.context)
                    r = fw.start(premise, genre=genre, mode=mode)
                    ch1 = r.get("chapter_1") or {}
                    self._send_long_checked(
                        chat.platform, chat,
                        f"📖 {r.get('title')} — chapter 1\n\n"
                        f"{(ch1.get('text') or '')[:5500]}")
                    self._notify(
                        chat,
                        f"✍️ “{r.get('title')[:60]}” started [{genre}/{mode}] — "
                        f"{r.get('shape', '')} /novel chapter {r.get('slug')} for more.")
                except Exception as exc:  # noqa: BLE001
                    self._notify(chat, f"⚠️ write failed: {exc}")
                finally:
                    self._release_db_thread()

            import threading
            threading.Thread(target=_wstart, name="novel-write",
                             daemon=True).start()
            return ""

        if verb == "chapter":
            if not rest:
                return "usage: /novel chapter <slug> — writes the next chapter"
            from ...books.fiction import FictionWriter
            slug = rest.split()[0]
            chat = self._ref_from_key(chat_key)
            try:
                fw = FictionWriter(self.context)
                r = fw.write_next(slug)
            except Exception as exc:  # noqa: BLE001
                return f"chapter failed: {exc}"
            return self._send_long_checked(
                chat.platform, chat,
                f"📖 {r.get('title', 'next chapter')}\n\n"
                f"{(r.get('text') or '')[:5500]}")

        if verb == "branch":
            # /novel branch <slug> fork <name> <from_ch> <premise>
            # /novel branch <slug> list
            # /novel branch <slug> merge|abandon <name>
            from ...books.branches import StoryBranch, list_branches
            bits = rest.split(None, 3)
            if len(bits) < 2:
                return ("usage: /novel branch <slug> fork <name> <from_ch> <premise> | "
                        "/novel branch <slug> list | /novel branch <slug> merge|abandon <name>")
            slug, action = bits[0], bits[1].lower()
            if action == "list":
                branches = list_branches(slug, context=self.context)
                if not branches:
                    return f"no branches for '{slug}'"
                return "\n".join(
                    f"  {b['branch']} — from ch {b['forked_from']} "
                    f"({b['chapters']} ch, {b['status']}): {b['premise']}"
                    for b in branches)
            if action == "fork":
                if len(bits) < 4:
                    return "usage: /novel branch <slug> fork <name> <from_ch> <premise>"
                name_ch = bits[2].split(None, 1)
                if len(name_ch) < 2 or not name_ch[1].split(None, 1)[0].isdigit():
                    return "usage: /novel branch <slug> fork <name> <from_ch> <premise>"
                name = name_ch[0]
                from_ch = int(name_ch[1].split(None, 1)[0])
                premise = name_ch[1].split(None, 1)[1] if len(name_ch[1].split(None, 1)) > 1 else bits[3]
                r = StoryBranch(slug, name, context=self.context).fork(from_ch, premise)
                if not r.get("ok"):
                    return f"fork failed: {r.get('reason')}"
                return (f"🌿 branched '{name}' from ch {from_ch}: {premise[:100]} — "
                        f"write into it, merge or abandon when decided.")
            if action in ("merge", "abandon"):
                if len(bits) < 3:
                    return f"usage: /novel branch <slug> {action} <name>"
                r = StoryBranch(slug, bits[2], context=self.context).merge() if action == "merge" \
                    else StoryBranch(slug, bits[2], context=self.context).abandon()
                if not r.get("ok"):
                    return f"{action} failed: {r.get('reason')}"
                return f"🌿 branch '{bits[2]}' {action}ed."
            return f"unknown branch action '{action}'"

        if verb == "publish":
            # /novel publish <slug> start [daily|weekly|manual]
            # /novel publish <slug> release | status
            from ...books.publish import SerialPublication
            bits = rest.split(None, 2)
            if len(bits) < 2:
                return ("usage: /novel publish <slug> start [daily|weekly|manual] | "
                        "/novel publish <slug> release | /novel publish <slug> status")
            slug, action = bits[0], bits[1].lower()
            pub = SerialPublication(slug, context=self.context)
            if action == "start":
                cadence = bits[2].strip().lower() if len(bits) > 2 else "daily"
                r = pub.start(cadence)
                if not r.get("ok"):
                    return f"publish failed: {r.get('reason')}"
                return (f"📰 '{slug}' serializing [{cadence}] — chapters drip on cadence. "
                        f"/novel publish {slug} release to drop the next now.")
            if action == "release":
                r = pub.release()
                if not r.get("ok"):
                    return f"release: {r.get('reason', 'not due')}"
                chat = self._ref_from_key(chat_key)
                self._send_long_checked(
                    chat.platform, chat,
                    f"📰 {r['title']} — chapter {r['chapter']}\n\n"
                    f"{(r['text'] or '')[:5500]}")
                return f"released ch {r['chapter']} ({r['released_count']} total)."
            if action == "status":
                r = pub.status()
                if not r.get("ok"):
                    return f"no publication for '{slug}'"
                return (f"📰 {slug} [{r['cadence']}/{r['status']}]: "
                        f"{r['released']}/{r['total_chapters']} released, "
                        f"{r['followers']} followers, {r['feedback_count']} reactions.")
            return f"unknown publish action '{action}'"

        if verb == "scene":
            # /novel scene <slug> <character> <prompt> — character writes a scene
            if not rest:
                return "usage: /novel scene <slug> <character> <scene prompt>"
            bits = rest.split(None, 2)
            if len(bits) < 3:
                return "usage: /novel scene <slug> <character> <scene prompt>"
            slug, character, prompt = bits
            try:
                from ...characters.store import CharacterStore
                from ...books.collab import CollaborativeSession
                store = CharacterStore()
                char = store.get(character) or store.get_by_name(character)
                if char is None:
                    return f"character '{character}' not found — /character list"
                sess = CollaborativeSession(slug, self.context)
                sess.cast_character(char)
                r = sess.write_scene(character, prompt)
                if not r.get("ok"):
                    return f"scene failed: {r.get('reason')}"
                chat = self._ref_from_key(chat_key)
                return self._send_long_checked(
                    chat.platform, chat,
                    f"🎭 {character} writes:\n\n{(r['text'] or '')[:5500]}")
            except Exception as exc:  # noqa: BLE001
                return f"scene failed: {exc}"

        lines = [_novel_section("novel"),
                 "📚 find it, follow it, read it, continue it past "
                 "the author's last chapter — or finish it whole."]
        lines += [_copy(cmd) for cmd in (
            "/novel add <name or link>",
            "/novel search <title>",
            "/novel list",
            "/novel status <slug>",
            "/novel read <slug> [chapter]",
            "/novel next <slug>",
            "/novel continue <slug> [n] [direction]",
            "/novel continue <slug> unending [n]",
            "/novel analyze <slug>",
            "/novel style <slug>",
            "/novel mode <slug> [mode]",
            "/novel feedback <slug> <chapter> <reaction>",
            "/novel house",
            "/novel personas [role]",
            "/novel persona create <role> <name> [genre]",
            "/novel ask <persona> <task>",
            "/novel convene <task>",
            "/novel panel <slug> <chapter>",
            "/novel queue [add <persona> <task> | run]",
            "/novel debate <topic>",
            "/novel demo [title]",
            "/novel scores <slug>",
            "/novel cadence <slug> daily|weekly|off [hour]",
            "/novel original <premise> [genre]",
            "/novel directions <slug>",
            "/novel direction <slug> <id>",
            "/novel arc <slug> [chapters] [direction]",
            "/novel arc <slug> write",
            "/novel outline <slug>",
            "/novel complete <slug> [direction]",
            "/novel releases <slug>",
            "/novel reconcile <slug> [keep_both|adopt_official|merge]",
            "/novel universe <slug>",
            "/novel universe link <slug1> <slug2> [as <name>]",
            "/novel follow <url or title>",
            "/novel sync <slug>",
            "/novel sources",
            "/novel write <premise> [genre]",
            "/novel chapter <slug>",
            "/novel branch <slug> list",
            "/novel publish <slug> status",
            "/novel scene <slug> <character> <prompt>",
            "/menu",
        )]
        return "\n".join(lines)
