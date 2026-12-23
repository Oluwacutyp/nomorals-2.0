"""``nm books`` — the book library surface: ingest, search, read, and the
reading companion (progress, bookmarks, notes, collections, tags, ratings)."""

from __future__ import annotations

__all__ = [
    "_cmd_books",
]

import argparse
import sys
from typing import Any

from ..emit import _emit


def _library(context: Any) -> Any:
    from ...books.library import Library

    return Library(context)


def _cmd_books(args: argparse.Namespace, context: Any) -> int:
    """`nm books <action>` — library CLI surface."""
    from ...books.library import LibraryError

    lib = _library(context)
    action = (getattr(args, "action", "list") or "list").lower()
    target = (getattr(args, "target", "") or "").strip()

    def need(what: str) -> str:
        if not target:
            print(f"books {action} needs {what} — see nm books --help",
                  file=sys.stderr)
            raise SystemExit(2)
        return target

    try:
        if action == "list":
            tag = (getattr(args, "find", "") or "").strip()
            books = (lib.books_with_tag(tag) if tag
                     else [{"slug": b["slug"], "title": b["title"],
                            "author": b["author"], "chapters": b["chapters"],
                            "words": b["words"], "rating": b["rating"],
                            "tags": b["tags"],
                            "progress": b["progress_percent"]}
                           for b in lib.list_books()])
            if tag:
                lines = [f"  {b['slug']:<28} {b['title'][:60]}"
                         for b in books]
                _emit(args, {"tag": tag, "books": books},
                      f"tag {tag!r}:\n" + "\n".join(lines)
                      if lines else f"no books tagged {tag!r}")
                return 0
            lines = [f"  {b['slug']:<28} {b['title'][:48]:<50} "
                     f"{'★' * b['rating'] or '·':<5} "
                     f"{b['progress']:>5}%  {','.join(b['tags'][:3])}"
                     for b in books]
            _emit(args, {"books": books},
                  "library:\n" + "\n".join(lines)
                  if lines else "library is empty — nm books ingest <file>")
            return 0

        if action == "ingest":
            path = need("a file path")
            res = lib.ingest(path, title=getattr(args, "title", "") or "",
                             author=getattr(args, "author", "") or "")
            _emit(args, res.to_dict(),
                  f"ingested {res.slug} — “{res.title}” "
                  f"({res.chapters} chapters, {res.words} words, "
                  f"{res.strategy})")
            return 0

        if action == "search":
            query = need("a search query")
            hits = lib.search(query, top=int(getattr(args, "limit", 8) or 8))
            payload = {"query": query, "hits": [h.to_dict() for h in hits]}
            lines = [f"  [{h.book_slug}] {h.title} — {h.chapter} "
                     f"(score {h.score:.2f})\n    {h.passage[:160]}"
                     for h in hits]
            _emit(args, payload,
                  f"{len(hits)} hit(s) for {query!r}:\n" + "\n".join(lines)
                  if lines else f"no hits for {query!r}")
            return 0

        if action == "read":
            slug = need("a book slug or story URL")
            if slug.startswith("http"):
                # story reader: follow the URL, read a chapter
                from ...books.reader import StoryReader
                from ...books.sources import SourceError
                try:
                    reader = StoryReader(context)
                    followed = reader.follow(slug)
                    out = reader.read(
                        followed.slug,
                        chapter=int(getattr(args, "chapter", 0) or 0))
                except SourceError as exc:
                    print(f"books read: {exc}", file=sys.stderr)
                    return 1
                _emit(args, out,
                      f"chapter {out['chapter']}: {out.get('title', '')}\n"
                      f"{out['text']}"
                      f"\n[…truncated]" if out.get("truncated") else "")
                return 0
            out = lib.read(slug, chapter=int(getattr(args, "chapter", 0) or 0))
            if "outline" in out:
                lines = [f"  {c['n']:>3}. {c['title'][:60]:<62} {c['words']}w"
                         for c in out["outline"]]
                _emit(args, out,
                      f"{out['title']} — {out['chapters']} chapters, "
                      f"{out['total_words']} words\n" + "\n".join(lines))
            else:
                _emit(args, out,
                      f"chapter {out['chapter']}: {out['chapter_title']}\n"
                      f"{out['text']}"
                      f"\n[…truncated]" if out["truncated"] else "")
            return 0

        if action == "drop":
            slug = need("a book slug")
            out = lib.drop(slug)
            _emit(args, out, f"dropped {slug}")
            return 0

        if action == "resume":
            slug = need("a book slug")
            out = lib.resume(slug)
            _emit(args, out, out["hint"])
            return 0

        if action == "progress":
            slug = need("a book slug")
            chapter = int(getattr(args, "chapter", 0) or 0)
            if chapter >= 1:
                out = lib.set_progress(slug, chapter,
                                       int(getattr(args, "offset", 0) or 0))
                _emit(args, out,
                      f"{slug}: now at chapter {out['chapter']} "
                      f"({out['percent']}%)")
            else:
                out = lib.get_progress(slug)
                _emit(args, out,
                      f"{slug}: "
                      + (f"chapter {out['chapter']} “{out['chapter_title']}” "
                         f"({out['percent']}%)" if out["started"]
                         else "not started"))
            return 0

        if action == "bookmark":
            if getattr(args, "list", False):
                marks = lib.list_bookmarks(target)
                lines = [f"  #{m['id']} [{m['slug']}] ch{m['chapter']} "
                         f"+{m['offset_chars']} — {m['label'] or '(no label)'}"
                         for m in marks]
                _emit(args, {"bookmarks": marks},
                      "bookmarks:\n" + "\n".join(lines)
                      if lines else "no bookmarks")
                return 0
            rm_id = int(getattr(args, "id", 0) or 0)
            if rm_id:
                out = lib.remove_bookmark(rm_id)
                _emit(args, out, f"removed bookmark #{rm_id}")
                return 0
            slug = need("a book slug")
            chapter = int(getattr(args, "chapter", 0) or 0)
            if chapter < 1:
                print("books bookmark needs --chapter — "
                      "nm books bookmark <slug> --chapter N [--label L]",
                      file=sys.stderr)
                return 2
            out = lib.add_bookmark(slug, chapter,
                                   int(getattr(args, "offset", 0) or 0),
                                   getattr(args, "label", "") or "")
            _emit(args, out,
                  f"bookmark #{out['id']}: {slug} ch{chapter}"
                  + (f" — {out['label']}" if out["label"] else ""))
            return 0

        if action == "note":
            if getattr(args, "list", False):
                notes = lib.list_notes(target)
                lines = [f"  #{n['id']} [{n['slug']}] ch{n['chapter']}: "
                         f"{n['note'][:80]}" for n in notes]
                _emit(args, {"notes": notes},
                      "notes:\n" + "\n".join(lines)
                      if lines else "no notes")
                return 0
            rm_id = int(getattr(args, "id", 0) or 0)
            if rm_id:
                out = lib.remove_note(rm_id)
                _emit(args, out, f"removed note #{rm_id}")
                return 0
            slug = need("a book slug")
            chapter = int(getattr(args, "chapter", 0) or 0)
            text = (getattr(args, "note_text", "") or "").strip()
            if chapter < 1 or not text:
                print("books note needs --chapter and --note-text — "
                      "nm books note <slug> --chapter N --note-text \"...\"",
                      file=sys.stderr)
                return 2
            out = lib.add_note(slug, chapter,
                               int(getattr(args, "offset", 0) or 0),
                               quote=getattr(args, "quote", "") or "",
                               note=text)
            _emit(args, out, f"note #{out['id']}: {slug} ch{chapter}")
            return 0

        if action == "shelf":
            if getattr(args, "list", False):
                cols = lib.list_collections()
                lines = [f"  {c['name']:<24} {c['books']} book(s)"
                         for c in cols]
                _emit(args, {"collections": cols},
                      "collections:\n" + "\n".join(lines)
                      if lines else "no collections yet")
                return 0
            name = need("a collection name")
            if getattr(args, "create", False):
                out = lib.create_collection(name)
                _emit(args, out, f"collection {name!r} "
                                 f"{'created' if out['created'] else 'already exists'}")
                return 0
            if getattr(args, "delete", False):
                out = lib.delete_collection(name)
                _emit(args, out, f"deleted collection {name!r}")
                return 0
            add = (getattr(args, "add", "") or "").strip()
            if add:
                out = lib.add_to_collection(name, add)
                _emit(args, out, f"added {add} to {name!r}")
                return 0
            rm = (getattr(args, "remove", "") or "").strip()
            if rm:
                out = lib.remove_from_collection(name, rm)
                _emit(args, out, f"removed {rm} from {name!r}")
                return 0
            out = lib.shelf(name)
            lines = [f"  {b['slug']:<28} {b['title'][:48]:<50} "
                     f"{'★' * b['rating'] or '·':<5} {b['progress_percent']:>5}%"
                     for b in out["books"]]
            _emit(args, out,
                  f"shelf {name!r}:\n" + "\n".join(lines)
                  if lines else f"shelf {name!r} is empty")
            return 0

        if action == "tag":
            if getattr(args, "list", False):
                tags = lib.list_tags()
                lines = [f"  {t['tag']:<24} {t['books']} book(s)"
                         for t in tags]
                _emit(args, {"tags": tags},
                      "tags:\n" + "\n".join(lines) if lines else "no tags yet")
                return 0
            find = (getattr(args, "find", "") or "").strip()
            if find:
                books = lib.books_with_tag(find)
                lines = [f"  {b['slug']:<28} {b['title'][:60]}"
                         for b in books]
                _emit(args, {"tag": find, "books": books},
                      f"tag {find!r}:\n" + "\n".join(lines)
                      if lines else f"no books tagged {find!r}")
                return 0
            slug = need("a book slug")
            set_arg = getattr(args, "set", None)
            if set_arg is not None:
                out = lib.set_tags(slug, set_arg)
                _emit(args, out,
                      f"{slug}: tags → {', '.join(out['tags']) or '(cleared)'}")
                return 0
            tags = lib.get_tags(slug)
            _emit(args, {"slug": slug, "tags": tags},
                  f"{slug}: {', '.join(tags) or 'no tags'}")
            return 0

        if action == "rate":
            slug = need("a book slug")
            stars = int(getattr(args, "stars", 0) or 0)
            if stars:
                out = lib.rate(slug, stars)
                _emit(args, out, f"{slug}: rated {'★' * stars}")
            else:
                r = lib.get_rating(slug)
                _emit(args, {"slug": slug, "stars": r},
                      f"{slug}: {'★' * r if r else 'not rated'}")
            return 0

        if action == "continue":
            slug = need("a followed story slug")
            from ...books.serial import SerialManager
            out = SerialManager(context).continue_past_ending(
                slug, n=max(1, int(getattr(args, "chapters", 1) or 1)),
                from_chapter=int(getattr(args, "from_chapter", 0) or 0),
                direction=getattr(args, "direction", "") or "")
            lines = [f"continued {slug} — {len(out['chapters'])} chapter(s) "
                     f"from chapter {out['continued_from_chapter']}"]
            for ch in out["chapters"]:
                drift = ch.get("drift") or {}
                lines.append(f"  ch {ch.get('chapter')} — {ch.get('words', 0)}w · "
                             f"voice drift {drift.get('drift', '—')}")
            _emit(args, out, "\n".join(lines))
            return 0

        if action == "sources":
            from ...books.descriptors import list_sources
            sources = list_sources()
            lines = [f"  {'✓' if s['verified'] else '?'} {s['id']:<14} "
                     f"{s['rights_class']:<18} {s['licence']}"
                     + (" (needs API key)" if s["requires_key"] else "")
                     for s in sources]
            _emit(args, {"sources": sources},
                  "story sources (legal first):\n" + "\n".join(lines))
            return 0

        if action in ("serial", "novel"):
            from ...books.serial import SerialManager
            mgr = SerialManager(context)
            premise = (getattr(args, "premise", "") or "").strip()
            for_whom_raw = (getattr(args, "for_whom", "") or "").strip()
            for_whom = {"name": for_whom_raw} if for_whom_raw else {}
            if premise:
                start = (mgr.start_serial if action == "serial"
                         else mgr.start_novel)(
                    premise, genre=getattr(args, "genre", "") or "fantasy",
                    for_whom=for_whom,
                    wisdom_theme=getattr(args, "theme", "") or "")
                _emit(args, start,
                      f"started {action} {start['slug']} — "
                      f"{start['title']} (chapter 1 written)")
                return 0
            slug = need("a serial/novel slug, or --premise to start one")
            if getattr(args, "status", False):
                out = mgr.status(slug)
                _emit(args, out,
                      f"{out['title']} — {out['chapters_written']} chapters · "
                      f"drift entries: {len(out.get('drift_log', []))}")
                return 0
            if action == "serial":
                out = mgr.write_next(
                    slug, direction=getattr(args, "direction", "") or "")
                _emit(args, out,
                      f"chapter {out.get('number')} — {out.get('words', 0)}w · "
                      f"bible updated: {out.get('bible_updated')}")
                return 0
            out = mgr.write_novel(
                slug, max_chapters=int(getattr(args, "chapters", 0) or 0))
            _emit(args, out,
                  f"novel {slug} — {out['chapters_written']} chapters written")
            return 0

        if action == "cache":
            from ...books import cache_sync
            if getattr(args, "list", False):
                cached = cache_sync.list_cached(context)
                lines = [f"  {c['slug']:<28} {c['cache_bytes']} bytes cached"
                         for c in cached]
                _emit(args, {"cached": cached},
                      "cached stories:\n" + "\n".join(lines)
                      if lines else "no cached stories")
                return 0
            if getattr(args, "import_", False):
                out = cache_sync.import_cache(context, need("a cache zip path"))
                _emit(args, out,
                      f"imported {out['slug']} — {out['imported_files']} "
                      f"files, {out['skipped_files']} skipped")
                return 0
            slug = need("a followed story slug to export")
            dest = getattr(args, "path", "") or ""
            out = cache_sync.export_cache(
                context, slug, dest or f"{slug}-cache.zip")
            _emit(args, out, f"exported {slug} → {out['path']} "
                             f"({out['files']} files)")
            return 0

        if action == "class":
            slug = need("a book slug")
            class_name = (getattr(args, "book_class", "") or "").strip()
            if not class_name:
                print("books class needs --class <name> — "
                      "nm books class <slug> --class fiction",
                      file=sys.stderr)
                return 2
            out = lib.classify(slug, class_name)
            _emit(args, out,
                  f"{slug} is on the {out['class']} shelf")
            return 0

        if action == "classes":
            classes = lib.classes()
            lines = [f"  {c['class']:<24} {c['books']} book(s)"
                     for c in classes]
            _emit(args, {"classes": classes},
                  "classes:\n" + "\n".join(lines)
                  if lines else "no classes yet — "
                  "nm books class <slug> --class <name>")
            return 0

        if action == "central":
            from ...books.tools import _render_central

            view = lib.central_library()
            _emit(args, view, _render_central(view))
            return 0

        if action == "export":
            slug = need("a book slug")
            out = lib.export_book_pdf(slug)
            _emit(args, out,
                  f"exported {slug} → {out['pdf']} "
                  f"({out['pdf_bytes']} bytes, {out['chapters']} chapters)")
            return 0


        if action == "declassify":
            slug = need("a book slug")
            class_name = (getattr(args, "book_class", "") or "").strip()
            if not class_name:
                print("books declassify needs --class <name> — "
                      "nm books declassify <slug> --class fiction",
                      file=sys.stderr)
                return 2
            out = lib.declassify(slug, class_name)
            _emit(args, out,
                  f"{slug} is off the {out['class']} shelf")
            return 0

        if action == "read-aloud":
            slug = need("a book slug")
            read_aloud = getattr(lib, "read_aloud", None)
            if read_aloud is None:
                print("books read-aloud: unavailable in this build "
                      "yet (Library.read_aloud has not landed) — "
                      "nm book caps reports the TTS truth",
                      file=sys.stderr)
                return 1
            from ...books.tools import _call_supported

            out = _call_supported(
                read_aloud, slug,
                int(getattr(args, "chapter", 0) or 0),
                user=getattr(args, "for_whom", "") or "")
            payload = out if isinstance(out, dict) else {"result": out}
            _emit(args, payload,
                  f"read-aloud {slug}: "
                  f"{payload.get('path') or payload.get('audio') or payload}")
            return 0

        if action == "to-novel":
            slug = need("a book slug")
            to_novel = getattr(lib, "to_novel", None)
            if to_novel is None:
                print("books to-novel: unavailable in this build yet "
                      "(Library.to_novel has not landed)",
                      file=sys.stderr)
                return 1
            from ...books.tools import _call_supported

            mode = (getattr(args, "mode", "") or "").strip()
            theme = (getattr(args, "theme", "") or "").strip()
            if not mode and theme in (
                    "continue_ongoing", "sequel", "original_ending",
                    "original_unending", "continue_unending",
                    "extended_ending"):
                mode = theme
            out = _call_supported(to_novel, slug, mode=mode)
            payload = out if isinstance(out, dict) else {"result": out}
            if mode and payload.get("slug"):
                try:
                    from ...books.novel_engine import NovelEngine

                    payload = {**payload, "mode_set": NovelEngine(
                        context).set_mode(payload["slug"], mode)}
                except Exception as exc:  # noqa: BLE001
                    payload = {**payload,
                               "mode_error": f"mode not set: {exc}"}
            _emit(args, payload,
                  f"{slug} handed to the novel engine"
                  + (f" [{mode}]" if mode else "")
                  + f": {payload.get('slug', slug)}")
            return 0

        print(f"books: unknown action {action}", file=sys.stderr)
        return 2
    except LibraryError as exc:
        print(f"books: {exc}", file=sys.stderr)
        return 1
    except SystemExit as exc:
        return int(exc.code or 0)
