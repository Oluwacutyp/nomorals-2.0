"""``nm book`` — books surfaces."""

from __future__ import annotations

__all__ = [
    "_cmd_book",
]

import argparse
import sys
from typing import Any
from ..emit import _emit



def _cmd_book(args: argparse.Namespace, context: Any) -> int:
    """`nm book <list|create|run|status|build>` — the BookForge CLI surface."""
    from ...books import BookForge
    from ...books.model import slugify

    forge = BookForge(context)
    action = getattr(args, "action", "list") or "list"

    if action == "list":
        books = forge.list_books()
        unreadable = forge.last_list_unreadable
        lines = [f"  {b['slug']:<28} {b['title'][:50]:<52} "
                 f"{b['written']}/{b['chapters']} ch · {b['words']}w · {b['status']}"
                 for b in books]
        if lines:
            text = "books:\n" + "\n".join(lines)
            if unreadable:
                text += (f"\n  ({unreadable} book(s) on disk unreadable"
                         " — corrupt book.json)")
        elif unreadable:
            text = (f"no readable books — {unreadable} book(s) on disk are"
                    " unreadable (corrupt book.json)")
        else:
            text = "no books yet — nm book create \"<topic>\""
        _emit(args, {"books": books, "unreadable": unreadable}, text)
        return 0

    if action == "create":
        topic = (getattr(args, "topic", "") or "").strip()
        if not topic:
            print("book create needs a topic — nm book create \"<topic>\"", file=sys.stderr)
            return 2
        book = forge.create(
            topic,
            chapters=int(getattr(args, "chapters", 0) or 0),
            words_per_chapter=int(getattr(args, "words", 0) or 0),
            research=not getattr(args, "no_research", False),
        )
        plan_note = (f"({len(book.chapters)} chapters planned)"
                     if not book.organic
                     else "(organic — grows as it's written)")
        _emit(args, {"slug": book.slug, "title": book.display_title,
                      "chapters": len(book.chapters), "organic": book.organic},
              f"created {book.slug} — “{book.display_title}” {plan_note}")
        return 0

    if action == "run":
        topic = (getattr(args, "topic", "") or "").strip()
        if not topic:
            print("book run needs a topic — nm book run \"<topic>\"", file=sys.stderr)
            return 2

        def _progress(result: dict[str, Any]) -> None:
            if not getattr(args, "json", False):
                print(f"  chapter {result.get('chapter')}: "
                      f"{str(result.get('note') or result.get('status') or '')[:80]}")

        result = forge.run(
            topic,
            chapters=int(getattr(args, "chapters", 0) or 0),
            words_per_chapter=int(getattr(args, "words", 0) or 0),
            research=not getattr(args, "no_research", False),
            on_chapter=_progress,
        )
        _emit(args, result,
              f"book built: {result.get('slug')} → {result.get('pdf', result.get('manuscript', ''))}")
        return 0


    if action == "caps" or (
            action == "status"
            and not (getattr(args, "slug", "") or "").strip()
            and not (getattr(args, "topic", "") or "").strip()):
        # nm book caps / bare nm book status — the standalone books
        # status (caps, backend truth, sources, modes, counts), the
        # same report /book caps and the books_status tool render.
        from ...books.standalone import books_status, render_books_status

        status = books_status(context)
        text = render_books_status(status)
        if action == "status":
            books = forge.list_books()
            text += "\n\nauthored books:\n" + (
                "\n".join(
                    f"  {b['slug']} — {b['status']} · "
                    f"{b['written']}/{b['chapters']} ch · {b['words']}w"
                    for b in books)
                or "  none yet — nm book create \"<topic>\"")
        _emit(args, status, text)
        return 0

    if action == "house":
        # nm book house [roster] | house personas [--slug <role>] |
        # house ask --slug <persona> --direction "<task>" |
        # house convene --direction "<task>" [--theme role,role]
        from ...books.literary_house import LiteraryHouse

        house = LiteraryHouse(context)
        sub = (getattr(args, "topic", "") or "roster").strip().lower()
        try:
            def _pdict(persona: Any) -> dict[str, Any]:
                if isinstance(persona, dict):
                    return persona
                return {"id": getattr(persona, "id", ""),
                        "name": getattr(persona, "name", str(persona)),
                        "role": getattr(persona, "role", ""),
                        "voice": getattr(persona, "voice", "")}

            if sub in ("", "roster"):
                result = house.roster()
                rows = result if isinstance(result, list) else \
                    (result.get("roles") or [])
                lines = []
                payload_rows = []
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    people = [_pdict(x)
                              for x in row.get("personas") or []]
                    payload_rows.append({**row, "personas": people})
                    lines.append(
                        f"  {row.get('role', '?')}: "
                        f"{row.get('persona_count', len(people))} "
                        "persona(s)"
                        + (": " + ", ".join(x["name"] for x in people)
                           if people else ""))
                _emit(args, {"roster": payload_rows},
                      "literary house roster:\n" + "\n".join(lines)
                      if lines else "literary house: no roles yet")
                return 0
            if sub == "personas":
                role = (getattr(args, "slug", "") or "").strip()
                result = house.list_personas(role=role or None)
                raw = (result.get("personas")
                       if isinstance(result, dict) else result) or []
                personas = [_pdict(x) for x in raw]
                lines = [f"  {x['name']} [{x['role']}]"
                         + (f" — {x['voice']}" if x.get("voice") else "")
                         for x in personas]
                _emit(args, {"personas": personas},
                      "personas:\n" + "\n".join(lines)
                      if lines else "no personas"
                      + (f" in role {role!r}" if role else ""))
                return 0
            if sub == "ask":
                persona = (getattr(args, "slug", "") or "").strip()
                task = (getattr(args, "direction", "") or "").strip()
                if not persona or not task:
                    print('book house ask needs --slug <persona> and '
                          '--direction "<task>"', file=sys.stderr)
                    return 2
                result = house.work(persona, task)
                _emit(args, result,
                      str(result.get("text", result))
                      if isinstance(result, dict) else str(result))
                return 0
            if sub == "convene":
                task = (getattr(args, "direction", "") or "").strip()
                if not task:
                    print('book house convene needs '
                          '--direction "<task>"', file=sys.stderr)
                    return 2
                roles = [r.strip() for r in
                         (getattr(args, "theme", "") or "").split(",")
                         if r.strip()]
                result = house.convene(task, roles=roles or None)
                _emit(args, result,
                      str(result.get("text", result))
                      if isinstance(result, dict) else str(result))
                return 0
        except Exception as exc:  # noqa: BLE001
            print(f"book house {sub}: {exc}", file=sys.stderr)
            return 1
        print("book house: roster | personas | ask | convene",
              file=sys.stderr)
        return 2

    # ── story reader + fiction studio ────────────────────────────────
    from ...books.reader import StoryReader
    reader = StoryReader(context)

    if action == "search-stories":
        query = (getattr(args, "topic", "") or "").strip()
        if not query:
            print("book search-stories needs a title — nm book search-stories \"My Vampire System\"",
                  file=sys.stderr)
            return 2
        hits = reader.search(query, limit=10)
        lines = [f"  [{h['source']}] {h['title'][:60]:<62} {h['url']}" for h in hits]
        _emit(args, {"query": query, "hits": hits},
              f"{len(hits)} hit(s) for {query!r}:\n" + "\n".join(lines)
              if lines else f"no stories found for {query!r}")
        return 0

    if action == "follow":
        target = (getattr(args, "topic", "") or "").strip()
        if not target:
            print("book follow needs a URL or title", file=sys.stderr)
            return 2
        story = reader.follow(target)
        _emit(args, {"story": story.to_dict()},
              f"following {story.slug} — “{story.title}” "
              f"[{story.source}] {story.total_chapters or '?'} chapters")
        return 0

    if action == "following":
        stories = reader.following()
        unreadable = reader.last_following_unreadable
        lines = [f"  {s['slug']:<30} {s['title'][:48]:<50} "
                 f"{s['progress']:<12} [{s['source']}]" for s in stories]
        if lines:
            text = "followed stories:\n" + "\n".join(lines)
            if unreadable:
                text += (f"\n  ({unreadable} story(ies) on disk unreadable"
                         " — corrupt story.json)")
        elif unreadable:
            text = (f"no readable followed stories — {unreadable} "
                    "story(ies) on disk are unreadable (corrupt story.json)")
        else:
            text = "not following any stories — nm book follow \"<title>\""
        _emit(args, {"stories": stories, "unreadable": unreadable}, text)
        return 0

    if action in ("read", "next", "prev"):
        rslug = (getattr(args, "slug", "") or "").strip() or \
            (getattr(args, "topic", "") or "").strip()
        if not rslug:
            print(f"book {action} needs --slug", file=sys.stderr)
            return 2
        try:
            if action == "read":
                ch_no = int(getattr(args, "chapters", 0) or 0)
                result = reader.read(rslug, chapter=ch_no)
            elif action == "next":
                result = reader.next(rslug)
            else:
                result = reader.prev(rslug)
        except Exception as exc:  # noqa: BLE001
            print(f"book {action}: {exc}", file=sys.stderr)
            return 1
        text = result.pop("text", "")
        _emit(args, result,
              f"“{result['title']}” ch.{result['chapter']}: "
              f"{result['chapter_title']} ({result['words']}w)\n\n{text[:3000]}")
        return 0

    if action == "sync":
        rslug = (getattr(args, "slug", "") or "").strip()
        result = reader.sync(rslug,
                             chapters=int(getattr(args, "chapters", 0) or 0))
        lines = [f"  {s['slug']}: fetched {s['fetched'] or 'none'} "
                 f"(total {s['new_total'] or '?'})" for s in result["synced"]]
        _emit(args, result, "synced:\n" + "\n".join(lines))
        return 0

    if action == "progress":
        rslug = (getattr(args, "slug", "") or "").strip()
        if not rslug:
            print("book progress needs --slug", file=sys.stderr)
            return 2
        ch_no = int(getattr(args, "chapters", 0) or 0)
        if ch_no >= 1:
            result = reader.set_progress(rslug, ch_no)
            verb = "set"
        else:
            result = reader.resume(rslug)
            verb = "resume"
        _emit(args, result,
              f"{verb}: “{result['title']}” — chapter {result['chapter']} "
              f"of {result['total_chapters'] or '?'}")
        return 0

    if action == "bookmark":
        from ...books.reader import ReaderError
        rslug = (getattr(args, "slug", "") or "").strip()
        if not rslug:
            print("book bookmark needs --slug", file=sys.stderr)
            return 2
        ch_no = int(getattr(args, "chapters", 0) or 0)
        try:
            if ch_no >= 1:
                result = reader.add_bookmark(rslug, ch_no,
                                             label=getattr(args, "topic", ""))
                mark = result["bookmark"]
                _emit(args, result,
                      f"bookmarked #{mark['id']}: ch.{mark['chapter']} "
                      f"“{mark['label']}”")
            else:
                marks = reader.list_bookmarks(rslug)
                lines = [f"  #{m['id']} ch.{m['chapter']} {m['label']}"
                         for m in marks]
                _emit(args, {"bookmarks": marks},
                      "bookmarks:\n" + "\n".join(lines) if lines
                      else "no bookmarks")
        except ReaderError as exc:
            print(f"book bookmark: {exc}", file=sys.stderr)
            return 1
        return 0

    if action == "bible":
        from ...books.continuation import StoryContinuer
        rslug = (getattr(args, "slug", "") or "").strip()
        if not rslug:
            print("book bible needs --slug", file=sys.stderr)
            return 2
        try:
            bible = StoryContinuer(context).prepare(
                rslug, chapters=int(getattr(args, "chapters", 0) or 6))
        except Exception as exc:  # noqa: BLE001
            print(f"book bible: {exc}", file=sys.stderr)
            return 1
        _emit(args, {"bible": bible.to_dict()}, bible.brief()[:3000])
        return 0

    if action == "continue":
        from ...books.continuation import StoryContinuer
        rslug = (getattr(args, "slug", "") or "").strip()
        if not rslug:
            print("book continue needs --slug", file=sys.stderr)
            return 2
        try:
            result = StoryContinuer(context).continue_story(
                rslug, n=int(getattr(args, "chapters", 0) or 1),
                words=int(getattr(args, "words", 0) or 1500),
                direction=getattr(args, "direction", "") or "")
        except Exception as exc:  # noqa: BLE001
            print(f"book continue: {exc}", file=sys.stderr)
            return 1
        for ch in result["chapters"]:
            print(f"── {ch['title']} ({ch['words']}w) → {ch['path']}")
            if not getattr(args, "json", False):
                print(ch["text"][:2500])
                print()
        _emit(args, {"slug": result["slug"],
                     "chapters": [{"number": c["number"], "title": c["title"],
                                   "words": c["words"], "path": c["path"]}
                                  for c in result["chapters"]]},
              "")
        return 0

    if action == "fiction":
        from ...books.fiction import FictionWriter
        premise = (getattr(args, "topic", "") or "").strip()
        if not premise:
            print("book fiction needs a premise — nm book fiction \"...\" --genre mystery --mode novel",
                  file=sys.stderr)
            return 2
        try:
            result = FictionWriter(context).start(
                premise, genre=getattr(args, "genre", "") or "fantasy",
                mode=getattr(args, "mode", "") or "novel",
                theme=getattr(args, "theme", "") or "")
        except Exception as exc:  # noqa: BLE001
            print(f"book fiction: {exc}", file=sys.stderr)
            return 1
        ch1 = result.pop("chapter_1", {})
        print(f"started {result['slug']} — “{result['title']}” "
              f"[{result['genre']}/{result['mode']}]")
        print(f"shape: {result['shape']}")
        if not getattr(args, "json", False):
            print(f"\n── chapter 1 ({ch1.get('words', 0)}w)\n")
            print((ch1.get("text", "") or "")[:3000])
        _emit(args, {**result, "chapter_1_path": ch1.get("path", "")}, "")
        return 0

    if action == "fiction-write":
        from ...books.fiction import FictionWriter
        rslug = (getattr(args, "slug", "") or "").strip()
        if not rslug:
            print("book fiction-write needs --slug", file=sys.stderr)
            return 2
        try:
            result = FictionWriter(context).write_next(
                rslug, direction=getattr(args, "direction", "") or "")
        except Exception as exc:  # noqa: BLE001
            print(f"book fiction-write: {exc}", file=sys.stderr)
            return 1
        print(f"── chapter {result['number']} [{result['arc']}] "
              f"({result['words']}w) → {result['path']}")
        if result.get("validation_notes") and not getattr(args, "json", False):
            print("validation notes:", "; ".join(result["validation_notes"]))
        if not getattr(args, "json", False):
            print()
            print(result["text"][:3000])
        _emit(args, {k: v for k, v in result.items() if k != "text"}, "")
        return 0

    if action == "fiction-status":
        from ...books.fiction import FictionWriter
        rslug = (getattr(args, "slug", "") or "").strip()
        if not rslug:
            print("book fiction-status needs --slug", file=sys.stderr)
            return 2
        try:
            st = FictionWriter(context).status(rslug)
        except Exception as exc:  # noqa: BLE001
            print(f"book fiction-status: {exc}", file=sys.stderr)
            return 1
        lines = [f"  {a['name']:<44} [{a['status']}]" for a in st["arcs"]]
        _emit(args, st,
              f"{st['slug']} — “{st['title']}” [{st['genre']}/{st['mode']}]\n"
              f"chapters: {st['chapters_written']}/{st['total_planned'] or '?'} "
              f"· current arc: {st['current_arc']}\n"
              f"open threads: {len(st['open_threads'])}\n" + "\n".join(lines))
        return 0

    # ── novel continuation engine ───────────────────────────────────
    # NOTE: parser.py's book action choices do not list the novel-*
    # actions yet (parser.py is outside this change's file list);
    # these handlers follow the existing generic arg patterns
    # (--slug / topic / --chapters / --direction / --mode / --words /
    # --theme as universe name) so they light up the moment the
    # choices are added there.
    if action.startswith("novel-"):
        from ...books.novel_engine import NovelEngine

        engine = NovelEngine(context)
        rslug = (getattr(args, "slug", "") or "").strip() or \
            (getattr(args, "topic", "") or "").strip()
        direction = getattr(args, "direction", "") or "faithful"
        try:
            if action == "novel-search":
                query = (getattr(args, "topic", "") or "").strip()
                if not query:
                    print('book novel-search needs a title — nm book '
                          'novel-search "Cultivation Online"',
                          file=sys.stderr)
                    return 2
                result = engine.search(query)
                lines = [
                    f"  {i}. {c.get('title', '?')} — "
                    f"{c.get('author', '?')} [{c.get('source', '?')}] "
                    f"latest ch {c.get('latest_chapter', '?')} "
                    f"{c.get('url', '')}"
                    for i, c in enumerate(
                        result.get("candidates") or [], 1)]
                _emit(args, result,
                      f"{len(lines)} candidate(s) for {query!r}:\n"
                      + "\n".join(lines) if lines
                      else f"no matches for {query!r}")
                return 0
            if not rslug:
                print(f"book {action} needs --slug", file=sys.stderr)
                return 2
            if action == "novel-status":
                result = engine.status(rslug)
                _emit(args, result,
                      f"{result.get('slug', rslug)} — "
                      f"“{result.get('title', '?')}” "
                      f"[{result.get('source', '?')}] "
                      f"{result.get('official_status') or 'unknown'}\n"
                      f"official latest ch "
                      f"{result.get('official_latest', '?')} · "
                      f"ingested {result.get('ingested', '?')} · "
                      f"bible canon {result.get('bible_canon_chapters', '?')} · "
                      f"continuation head "
                      f"{result.get('continuation_head') or 'none'} "
                      f"({result.get('continuation_count', 0)}) · "
                      f"divergence "
                      f"{result.get('divergence_chapter') or 'none'} · "
                      f"direction {result.get('direction') or 'faithful'} · "
                      f"complete {bool(result.get('complete'))}")
                return 0
            if action == "novel-seed":
                url = (getattr(args, "topic", "") or "").strip()
                if not url:
                    print('book novel-seed needs a URL — nm book '
                          'novel-seed <novel-or-chapter-link> '
                          '--latest 2759 --head 2763', file=sys.stderr)
                    return 2
                result = engine.seed_follow(
                    url,
                    latest_chapter=int(getattr(args, "latest", 0) or 0),
                    title=(getattr(args, "slug", "") or "").strip(),
                    continuation_head=int(getattr(args, "head", 0) or 0),
                    note=("unofficial continuation branch written "
                          "outside the engine"
                          if int(getattr(args, "head", 0) or 0) else ""))
                _emit(args, result,
                      f"seeded {result.get('slug', '?')} — "
                      f"“{result.get('title', '?')}” "
                      f"[{result.get('source', '?')}] "
                      f"official latest ch "
                      f"{result.get('official_latest', '?')} · "
                      f"ingested {result.get('ingested', 0)} · "
                      f"continuation head "
                      f"{result.get('continuation_head') or 'none'} · "
                      f"pattern "
                      f"{result.get('chapter_url_pattern') or 'needs the list'}")
                return 0
            if action == "novel-digest":
                if not rslug:
                    print("book novel-digest needs --slug",
                          file=sys.stderr)
                    return 2
                result = engine.digest_batch(
                    rslug, chapters=int(
                        getattr(args, "chapters", 0) or 24))
                _emit(args, result,
                      f"digest batch for {rslug}: "
                      f"{result.get('digested', '?')} of "
                      f"{result.get('total', '?')} chapters "
                      f"({result.get('percent', '?')}%) · "
                      f"continuation ready: "
                      f"{bool(result.get('complete'))}")
                return 0
            if action == "novel-directions":
                result = engine.directions(rslug)
                lines = [
                    f"  {d.get('id', '?'):<20} {d.get('label', '')} — "
                    f"{d.get('summary', '')}"
                    for d in result.get("directions") or []]
                _emit(args, result,
                      f"directions for {rslug}:\n" + "\n".join(lines))
                return 0
            if action == "novel-arc":
                result = engine.plan_arc(
                    rslug, direction=direction,
                    chapters=int(getattr(args, "chapters", 0) or 10))
                arc = result.get("arc") or {}
                briefs = (arc.get("briefs") or arc.get("chapters")
                          if isinstance(arc, dict) else arc) or []
                lines = []
                for i, b in enumerate(briefs, 1):
                    if isinstance(b, dict):
                        lines.append(
                            f"  ch {b.get('number') or b.get('chapter') or i}"
                            f" — {b.get('title', '')}: "
                            f"{b.get('summary') or b.get('brief') or ''}")
                    else:
                        lines.append(f"  {i}. {b}")
                _emit(args, result,
                      f"arc for {rslug} [{direction}]:\n"
                      + "\n".join(lines))
                return 0
            if action == "novel-outline":
                result = engine.plan_completion(
                    rslug, direction=direction)
                _emit(args, result,
                      f"completion outline for {rslug} "
                      f"[{direction}]: {result}")
                return 0
            if action == "novel-complete":
                result = engine.complete(
                    rslug, direction=direction,
                    words=int(getattr(args, "words", 0) or 0) or None)
                chapters = result.get("chapters") or []
                _emit(args, {"slug": rslug,
                             "chapters": [
                                 {k: c.get(k) for k in
                                  ("number", "title", "words", "qa")}
                                 for c in chapters],
                             "status": result.get("status")},
                      f"completed {rslug}: {len(chapters)} "
                      "continuation chapter(s) written")
                return 0
            if action == "novel-reconcile":
                mode = (getattr(args, "mode", "") or
                        "keep_both").strip().lower()
                if mode not in ("keep_both", "adopt_official",
                                "merge"):
                    print("book novel-reconcile --mode "
                          "keep_both|adopt_official|merge",
                          file=sys.stderr)
                    return 2
                result = engine.reconcile(rslug, mode=mode)
                _emit(args, result,
                      f"reconciled {rslug} [{mode}]: {result}")
                return 0
            if action == "novel-analyze":
                result = engine.analyze(rslug)
                _emit(args, result, f"analysis of {rslug}: {result}")
                return 0
            if action == "novel-original":
                premise = (getattr(args, "topic", "") or "").strip()
                if not premise:
                    print('book novel-original needs a premise — nm '
                          'book novel-original "..." --genre fantasy',
                          file=sys.stderr)
                    return 2
                result = engine.create_original(
                    premise, genre=getattr(args, "genre", "") or "")
                _emit(args, {k: v for k, v in result.items()
                             if k != "chapters"},
                      f"original created: {result.get('slug')} — "
                      f"“{result.get('title', premise[:60])}”")
                return 0
            if action == "novel-mode":
                mode = (getattr(args, "mode", "") or "").strip().lower()
                if mode:
                    result = engine.set_mode(rslug, mode)
                    _emit(args, result,
                          f"{rslug} mode: {mode}")
                else:
                    result = engine.status(rslug)
                    _emit(args, {"slug": rslug,
                                 "mode": result.get("mode")},
                          f"{rslug} mode: "
                          f"{result.get('mode') or 'not set'} "
                          "(continue_ongoing|sequel|original_ending|"
                          "original_unending|continue_unending|"
                          "extended_ending)")
                return 0
            if action == "novel-style":
                result = engine.style_profile(rslug)
                _emit(args, result,
                      f"style profile of {rslug}: {result}")
                return 0
            if action == "novel-feedback":
                reaction = (getattr(args, "topic", "") or "").strip()
                chapter = int(getattr(args, "chapters", 0) or 0)
                if not reaction or chapter < 1:
                    print("book novel-feedback needs --slug, "
                          "--chapters <chapter> and a reaction as "
                          "topic", file=sys.stderr)
                    return 2
                result = engine.feedback(rslug, chapter, reaction)
                _emit(args, result,
                      f"feedback noted: {rslug} ch {chapter}: "
                      f"{reaction}")
                return 0
            if action == "novel-universe":
                topic = (getattr(args, "topic", "") or "").strip()
                slugs = [s for s in topic.replace(",", " ").split()
                         if s]
                if len(slugs) >= 2:
                    result = engine.link_universe(
                        slugs, name=getattr(args, "theme", "") or "")
                    _emit(args, result,
                          f"universe linked: {', '.join(slugs)}")
                else:
                    result = engine.universe(rslug)
                    members = result.get("members") or []
                    lines = [
                        f"  {m.get('slug') or m} — "
                        f"{m.get('title', '') if isinstance(m, dict) else ''}"
                        for m in members]
                    _emit(args, result,
                          f"universe of {rslug} "
                          f"({result.get('name') or 'unnamed'}):\n"
                          + "\n".join(lines) if lines
                          else f"{rslug} is not in a universe")
                return 0
        except Exception as exc:  # noqa: BLE001
            print(f"book {action}: {exc}", file=sys.stderr)
            return 1
        print(f"book: unknown action {action}", file=sys.stderr)
        return 2

    if action not in ("status", "build", "review"):
        print(f"book: unknown action {action}", file=sys.stderr)
        return 2

    # status / build need a slug
    slug = (getattr(args, "slug", "") or "").strip()
    if not slug:
        topic = (getattr(args, "topic", "") or "").strip()
        slug = slugify(topic) if topic else ""
    if not slug:
        print("book status/build needs --slug (or a topic) — nm book status --slug <slug>",
              file=sys.stderr)
        return 2
    try:
        book = forge.load(slug)
    except Exception as exc:  # noqa: BLE001
        print(f"book: {exc}", file=sys.stderr)
        return 1

    if action == "status":
        payload = {"slug": book.slug, "title": book.display_title,
                   "status": book.status, "chapters": len(book.chapters),
                   "written": book.chapters_written, "words": book.total_words}
        lines = [f"  chapter {c.number}: {c.title[:50]:<52} [{c.status}] {c.words}w"
                 for c in book.chapters]
        _emit(args, payload,
              f"{book.slug} — “{book.display_title}” [{book.status}]\n"
              f"chapters: {book.chapters_written}/{len(book.chapters)} written, "
              f"{book.total_words} words\n" + "\n".join(lines))
        return 0

    if action == "review":
        # re-run the post-draft L3 pass without rebuilding the PDF
        report = forge.review(slug)
        coh = report.get("coherence", {}) or {}
        counts = coh.get("counts", {}) or {}
        crit = report.get("critique", {}) or {}
        _emit(args, report,
              f"{slug} — L3 review: verdict {crit.get('verdict', '?')} · "
              f"{counts.get('total', 0)} coherence findings "
              f"({counts.get('contradictions', 0)} contradictions) · "
              f"clean={report.get('clean')} · bible {report.get('bible')}\n"
              f"report: {forge.book_dir(slug) / 'l3_report.json'}")
        return 0

    if action == "build":
        result = forge.build(slug)
        _emit(args, result,
              f"built {slug}: {result.get('pdf', result.get('manuscript', ''))}")
        return 0

    print(f"book: unknown action {action}", file=sys.stderr)
    return 2
