"""Books standalone slice B: no hard caps, honest truncation,
per-user progress, widened ingest, read-aloud + novel bridges."""
from __future__ import annotations

import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from nomorals.books.library import Library
from nomorals.books.reader import FollowedStory, StoryReader
from nomorals.books.sources import Chapter, StoryMeta
from nomorals.documents.model import full_text
from nomorals.documents.parsers import parse_bytes


def _ctx():
    tmp = tempfile.mkdtemp()
    return SimpleNamespace(
        db=None, settings=SimpleNamespace(workspace_dir=tmp)), tmp


def _book_text(chapters=3, para="Dragons fly over the valley at dawn. "):
    parts = ["# The Dragon Codex\n\nby Ember Wright\n"]
    for i in range(1, chapters + 1):
        parts.append(f"# Chapter {i} — Part {i}\n\n" + para * 30 + "\n")
    return "\n".join(parts)


def _make_epub(path, bodies, title="The Dragon Codex"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml",
                   '<?xml version="1.0"?><container version="1.0" '
                   'xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                   '<rootfiles><rootfile full-path="OEBPS/content.opf" '
                   'media-type="application/oebps-package+xml"/>'
                   "</rootfiles></container>")
        items = "".join(
            f'<item id="c{i}" href="ch{i}.xhtml" '
            'media-type="application/xhtml+xml"/>'
            for i in range(1, len(bodies) + 1))
        refs = "".join(f'<itemref idref="c{i}"/>'
                       for i in range(1, len(bodies) + 1))
        z.writestr("OEBPS/content.opf",
                   '<?xml version="1.0"?><package '
                   'xmlns="http://www.idpf.org/2007/opf" version="3.0">'
                   '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                   f"<dc:title>{title}</dc:title>"
                   "<dc:creator>Ember Wright</dc:creator></metadata>"
                   f"<manifest>{items}</manifest>"
                   f"<spine>{refs}</spine></package>")
        for i, body in enumerate(bodies, 1):
            z.writestr(f"OEBPS/ch{i}.xhtml", body)
    Path(path).write_bytes(buf.getvalue())
    return Path(path)


class _EnvClean(unittest.TestCase):
    def setUp(self):
        self._saved = {k: v for k, v in os.environ.items()
                       if k.startswith("NM_BOOKS_")}
        for k in self._saved:
            del os.environ[k]

    def tearDown(self):
        for k in [k for k in os.environ if k.startswith("NM_BOOKS_")]:
            del os.environ[k]
        os.environ.update(self._saved)


class IngestStandaloneTests(_EnvClean):
    def test_txt_ingest_and_read_full_text(self):
        ctx, tmp = _ctx()
        lib = Library(ctx)
        p = Path(tmp) / "codex.txt"
        p.write_text(_book_text(), encoding="utf-8")
        res = lib.ingest(p)
        self.assertFalse(res.truncated)
        self.assertEqual(res.original_chars, len(_book_text()))
        out = lib.read(res.slug, chapter=2)
        self.assertFalse(out["truncated"])
        self.assertGreater(len(out["text"]), 1000)

    def test_ingest_truncation_honesty_env_and_explicit(self):
        ctx, tmp = _ctx()
        lib = Library(ctx)
        p = Path(tmp) / "codex.txt"
        text = _book_text()
        p.write_text(text, encoding="utf-8")
        with mock.patch.dict(os.environ,
                             {"NM_BOOKS_INGEST_MAX_CHARS": "900"}):
            res = lib.ingest(p)
        self.assertTrue(res.truncated)
        self.assertEqual(res.original_chars, len(text))
        self.assertIn("truncated", res.note)
        self.assertTrue(res.to_dict()["truncated"])
        # explicit max_chars honoured over env
        with mock.patch.dict(os.environ,
                             {"NM_BOOKS_INGEST_MAX_CHARS": "900"}):
            res2 = lib.ingest(p, max_chars=len(text) + 10)
        self.assertFalse(res2.truncated)

    def test_epub_div_blockquote_li_pre_and_malformed_spine(self):
        ctx, tmp = _ctx()
        bodies = [
            "<html><body><h1>Chapter One</h1>"
            "<div>" + "Div prose about dragons. " * 20 + "</div>"
            "<blockquote>" + "Quoted wisdom here. " * 10 + "</blockquote>"
            "<ul><li>First list item of the codex</li>"
            "<li>Second list item of the codex</li></ul>"
            "<pre>verse line one\nverse line two</pre>"
            "</body></html>",
            "<html><body><h1>Broken</h1><p>unclosed",
            "<html><body><h1>Chapter Three</h1><p>"
            + "The bargain was struck at dusk. " * 20
            + "</p></body></html>",
        ]
        epub = _make_epub(Path(tmp) / "codex.epub", bodies)
        doc = parse_bytes(epub.read_bytes(), filename="codex.epub")
        text = full_text(doc)
        for needle in ("Div prose about dragons", "Quoted wisdom",
                       "First list item", "verse line one"):
            self.assertIn(needle, text)
        self.assertEqual(doc.metadata.get("skipped_spine_files"),
                         ["OEBPS/ch2.xhtml"])
        lib = Library(ctx)
        res = lib.ingest(epub)
        self.assertGreaterEqual(res.chapters, 1)
        hits = lib.search("Div prose dragons")
        self.assertTrue(hits)

    def test_odt_and_rtf_ingest(self):
        ctx, tmp = _ctx()
        lib = Library(ctx)
        odt = Path(tmp) / "codex.odt"
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("mimetype",
                       "application/vnd.oasis.opendocument.text")
            z.writestr("content.xml",
                       '<?xml version="1.0"?>'
                       '<office:document-content '
                       'xmlns:office="urn:oasis:names:tc:opendocument:'
                       'xmlns:office:1.0" '
                       'xmlns:text="urn:oasis:names:tc:opendocument:'
                       'xmlns:text:1.0"><office:body><office:text>'
                       "<text:h>Chapter One</text:h><text:p>"
                       + "Odt dragons over the valley. " * 30
                       + "</text:p></office:text></office:body>"
                       "</office:document-content>")
        odt.write_bytes(buf.getvalue())
        res = lib.ingest(odt, title="Odt Codex")
        self.assertGreaterEqual(res.chapters, 1)

        rtf = Path(tmp) / "codex.rtf"
        rtf.write_text(
            r"{\rtf1\ansi Chapter One\par "
            + r"Rtf dragons over the valley. " * 30 + "}",
            encoding="utf-8")
        res2 = lib.ingest(rtf, title="Rtf Codex")
        self.assertGreaterEqual(res2.chapters, 1)

    def test_pdf_page_cap_env_and_unlimited_default(self):
        from nomorals.core.pdf import render_pdf
        text = "\n\n".join(
            f"Page filler paragraph {i}. " + "word " * 60
            for i in range(120))
        data = render_pdf(text, title="Big Book")
        doc = parse_bytes(data, filename="big.pdf")
        self.assertGreater(doc.metadata["pages"], 1)
        self.assertNotIn("pdf_max_pages_cap", doc.metadata)
        with mock.patch.dict(os.environ, {"NM_BOOKS_PDF_MAX_PAGES": "1"}):
            capped = parse_bytes(data, filename="big.pdf")
        self.assertEqual(capped.metadata["pages"], 1)
        self.assertEqual(capped.metadata["pdf_max_pages_cap"], 1)

    def test_feed_unlimited_and_explicit_cap_honest(self):
        ctx, _tmp = _ctx()
        lib = Library(ctx)
        items = "".join(
            f"<item><title>Item {i}</title>"
            f"<link>https://example.com/{i}</link>"
            f"<description>{'Feed body text. ' * 10}</description></item>"
            for i in range(150))
        feed = (f"<rss version='2.0'><channel><title>Big Feed</title>"
                f"{items}</channel></rss>").encode()
        fetcher = lambda url, timeout: (feed, "application/rss+xml", url)
        res = lib.ingest_feed("https://example.com/feed.xml",
                              fetcher=fetcher)
        self.assertEqual(res.chapters, 150)
        self.assertFalse(res.truncated)
        ctx2, _ = _ctx()
        lib2 = Library(ctx2)
        res2 = lib2.ingest_feed("https://example.com/feed.xml",
                                fetcher=fetcher, max_items=5)
        self.assertEqual(res2.chapters, 5)
        self.assertTrue(res2.truncated)

    def test_stale_chapter_files_cleaned_on_reingest(self):
        ctx, tmp = _ctx()
        lib = Library(ctx)
        p = Path(tmp) / "codex.txt"
        p.write_text(_book_text(chapters=3), encoding="utf-8")
        res = lib.ingest(p)
        chapters_dir = lib.book_dir(res.slug) / "chapters"
        self.assertEqual(len(list(chapters_dir.glob("*.md"))), 4)
        p.write_text(_book_text(chapters=1), encoding="utf-8")
        lib.ingest(p)
        self.assertEqual(
            sorted(f.name for f in chapters_dir.glob("*.md")),
            ["001.md", "002.md"])

    def test_persisted_text_unlimited_by_default(self):
        ctx, tmp = _ctx()
        lib = Library(ctx)
        p = Path(tmp) / "codex.txt"
        p.write_text(_book_text(), encoding="utf-8")
        res = lib.ingest(p)
        long_label = "L" * 500
        mark = lib.add_bookmark(res.slug, 1, label=long_label)
        self.assertEqual(mark["label"], long_label)
        self.assertEqual(lib.list_bookmarks(res.slug)[0]["label"],
                         long_label)
        note = lib.add_note(res.slug, 1, quote="Q" * 3000,
                            note="N" * 5000)
        self.assertEqual(len(note["quote"]), 3000)
        self.assertEqual(len(note["note"]), 5000)
        stored = lib.list_notes(res.slug)[0]
        self.assertEqual(len(stored["note"]), 5000)
        coll = lib.create_collection("C" * 200)
        self.assertEqual(len(coll["collection"]), 200)


class ProgressStandaloneTests(_EnvClean):
    def _lib_with_book(self):
        ctx, tmp = _ctx()
        lib = Library(ctx)
        p = Path(tmp) / "codex.txt"
        p.write_text(_book_text(), encoding="utf-8")
        return ctx, lib, lib.ingest(p).slug

    def test_library_per_user_progress_isolation(self):
        _ctx_, lib, slug = self._lib_with_book()
        lib.set_progress(slug, 2)
        lib.set_progress(slug, 3, user="alice")
        lib.read(slug, chapter=1, user="bob")
        self.assertEqual(lib.get_progress(slug)["chapter"], 2)
        self.assertEqual(lib.get_progress(slug, user="alice")["chapter"], 3)
        self.assertEqual(lib.get_progress(slug, user="bob")["chapter"], 1)
        self.assertEqual(lib.resume(slug, user="alice")
                         ["progress"]["chapter"], 3)
        self.assertFalse(lib.get_progress(slug, user="carol")["started"])

    def test_library_progress_migrates_old_db(self):
        ctx, lib, slug = self._lib_with_book()
        lib.set_progress(slug, 2, offset_chars=42)
        # downgrade to the pre-user schema, as an old library.db has it
        con = sqlite3.connect(lib.db_path())
        con.execute("CREATE TABLE rp_old (slug TEXT PRIMARY KEY, "
                    "chapter INTEGER, offset_chars INTEGER, "
                    "updated_at REAL)")
        con.execute("INSERT INTO rp_old SELECT slug, chapter, "
                    "offset_chars, updated_at FROM reading_progress "
                    "WHERE user = ''")
        con.execute("DROP TABLE reading_progress")
        con.execute("ALTER TABLE rp_old RENAME TO reading_progress")
        con.commit()
        con.close()
        lib2 = Library(ctx)
        prog = lib2.get_progress(slug)
        self.assertEqual((prog["chapter"], prog["offset_chars"]), (2, 42))
        lib2.set_progress(slug, 3, user="alice")
        self.assertEqual(lib2.get_progress(slug)["chapter"], 2)
        self.assertEqual(lib2.get_progress(slug, user="alice")["chapter"], 3)
        # idempotent: a third open keeps both rows
        lib3 = Library(ctx)
        self.assertEqual(lib3.get_progress(slug, user="alice")["chapter"], 3)

    def _reader_with_story(self):
        ctx, _tmp = _ctx()
        reader = StoryReader(ctx)
        story = FollowedStory(slug="tale-test", title="Tale",
                              url="https://example.com/tale",
                              source="test", total_chapters=3)
        reader._save(story)
        for n in (1, 2, 3):
            reader._store_chapter("tale-test", Chapter(
                number=n, title=f"Chapter {n}", url="",
                paragraphs=[f"Chapter {n} body. " * 40]
                + (["Long tail. " * 2000] if n == 2 else []),
                source="test"))
        return reader

    def test_reader_per_user_progress_and_preview(self):
        reader = self._reader_with_story()
        out = reader.read("tale-test", chapter=2, user="alice")
        self.assertFalse(out["truncated"])  # full text, no 12000 cut
        self.assertGreater(len(out["text"]), 12000)
        self.assertEqual(reader.get_progress("tale-test")["chapter"], 0)
        self.assertEqual(
            reader.get_progress("tale-test", user="alice")["chapter"], 2)
        self.assertEqual(
            reader.resume("tale-test", user="alice")["resume_chapter"], 2)
        # bob defaults to his own start, not alice's position
        bob = reader.read("tale-test", user="bob")
        self.assertEqual(bob["chapter"], 1)
        # story.json carries the additive dict, owner fields untouched
        data = json.loads((reader.story_dir("tale-test")
                           / "story.json").read_text())
        self.assertEqual(data["current_chapter"], 0)
        self.assertEqual(data["progress_by_user"]["alice"]["chapter"], 2)
        with mock.patch.dict(
                os.environ, {"NM_BOOKS_CHAPTER_PREVIEW_CHARS": "100"}):
            capped = reader.read("tale-test", chapter=2, track=False)
        self.assertTrue(capped["truncated"])
        self.assertEqual(len(capped["text"]), 100)
        self.assertGreater(capped["original_chars"], 12000)

    def test_reader_profile_caps_opt_in_and_env(self):
        reader = self._reader_with_story()
        profile = reader._profile()
        self.assertEqual((profile["sync_chapters"],
                          profile["list_limit"]), (0, 0))
        with mock.patch.dict(
                os.environ, {"NM_BOOKS_READER_PROFILE_CAPS": "on"}):
            capped = reader._profile()
        self.assertIn((capped["sync_chapters"], capped["list_limit"]),
                      ((3, 60), (8, 400)))
        with mock.patch.dict(os.environ, {
                "NM_BOOKS_READER_PROFILE_CAPS": "on",
                "NM_BOOKS_READER_LIST_LIMIT": "7",
                "NM_BOOKS_READER_SYNC_CHAPTERS": "5"}):
            env = reader._profile()
        self.assertEqual((env["sync_chapters"], env["list_limit"]), (5, 7))

    def test_reader_highlight_long_text_kept(self):
        reader = self._reader_with_story()
        mark = reader.add_highlight("tale-test", 1, "Q" * 3000,
                                    note="N" * 3000)["highlight"]
        self.assertEqual(len(mark["quote"]), 3000)
        self.assertEqual(len(mark["note"]), 3000)


class BridgeStandaloneTests(_EnvClean):
    def _lib_with_book(self):
        ctx, tmp = _ctx()
        lib = Library(ctx)
        p = Path(tmp) / "codex.txt"
        p.write_text(_book_text(), encoding="utf-8")
        return lib, lib.ingest(p).slug

    def test_read_aloud_fake_and_honest_no_backend(self):
        lib, slug = self._lib_with_book()

        class FakeTTS:
            def __init__(self):
                self.calls = []

            def speak(self, text, out_path=""):
                self.calls.append(text)
                return {"backend": "fake", "path": "/tmp/fake.wav",
                        "segments": 1}

        fake = FakeTTS()
        out = lib.read_aloud(slug, chapter=1, tts=fake)
        self.assertTrue(out["ok"])
        self.assertEqual(out["backend"], "fake")
        self.assertFalse(out["truncated"])
        with mock.patch("nomorals.voice.tts.available_backends",
                        return_value=[]):
            out2 = lib.read_aloud(slug, chapter=1)
        self.assertFalse(out2["ok"])
        self.assertIn("no TTS backend", out2["reason"])

    def test_synthesize_long_text_chunked_not_cut(self):
        from nomorals.books.mechanical import synthesize_for_read_aloud

        class FakeTTS:
            def __init__(self):
                self.chars = 0

            def speak(self, text, out_path=""):
                self.chars += len(text)
                return {"backend": "fake", "path": "/tmp/f.wav",
                        "segments": 1}

        fake = FakeTTS()
        text = "A sentence to speak aloud. " * 400
        out = synthesize_for_read_aloud(text, tts=fake)
        self.assertTrue(out["ok"])
        self.assertFalse(out["truncated"])
        self.assertGreater(fake.chars, 3000)
        with mock.patch.dict(os.environ,
                             {"NM_BOOKS_READ_ALOUD_CHARS": "500"}):
            capped = synthesize_for_read_aloud(text, tts=FakeTTS())
        self.assertTrue(capped["truncated"])
        self.assertEqual(capped["original_chars"], len(text))
        self.assertEqual(capped["chars"], 500)

    def test_to_novel_bridge_fake_engine(self):
        lib, slug = self._lib_with_book()
        seen = {}

        class FakeEngine:
            def import_text(self, title, text, author="", user=""):
                seen.update(title=title, text=text, author=author,
                            user=user)
                return {"status": "imported", "slug": "dragon-import"}

        out = lib.to_novel(slug, engine=FakeEngine(), user="alice")
        self.assertEqual(out["status"], "imported")
        self.assertEqual(out["library_slug"], slug)
        self.assertIn("Chapter 1:", seen["text"])
        self.assertIn("Dragons fly", seen["text"])
        self.assertEqual(seen["user"], "alice")


class SourceStandaloneTests(_EnvClean):
    def test_gutendex_pagination_walk(self):
        from nomorals.books.descriptors import GutenbergAdapter
        adapter = GutenbergAdapter()
        pages = {
            1: {"count": 5, "next": "x", "results": [
                {"id": i, "title": f"Book {i}", "authors": [],
                 "download_count": i} for i in (1, 2)]},
            2: {"count": 5, "next": "x", "results": [
                {"id": i, "title": f"Book {i}", "authors": [],
                 "download_count": i} for i in (3, 4)]},
            3: {"count": 5, "next": None, "results": [
                {"id": 5, "title": "Book 5", "authors": [],
                 "download_count": 5}]},
        }
        urls = []

        def fake_api(url, timeout=30.0):
            urls.append(url)
            page = int(url.rsplit("page=", 1)[1])
            return pages[page]

        adapter._api = fake_api
        with mock.patch.dict(os.environ,
                             {"NM_BOOKS_GUTENDEX_PAGE_SIZE": "2"}):
            hits = adapter.search("book", limit=0)  # unlimited walk
        self.assertEqual(len(hits), 5)
        self.assertTrue(all("page_size=2" in u for u in urls))
        hits2 = adapter.search("book", limit=3)
        self.assertEqual(len(hits2), 3)

    def test_union_oclc_merge_keys(self):
        from nomorals.books.union_catalog import Candidate, UnionCatalog
        ctx, tmp = _ctx()
        catalog = UnionCatalog(home=tmp)
        catalog.ingest([Candidate(
            title="Pride and Prejudice", authors=["Jane Austen"],
            identifiers={"oclc": "(OCoLC)ocm0012345"},
            source_ref="a")], "openlibrary")
        out = catalog.ingest([Candidate(
            title="Pride and Prejudice", authors=["Austen, Jane"],
            identifiers={"oclc": "ocn12345"}, source_ref="b")],
            "archiveorg")
        works = catalog.store.list()
        self.assertEqual(len(works), 1)
        self.assertEqual(works[0].identifiers.get("oclc"), "12345")
        self.assertEqual(len(works[0].holdings), 2)
        self.assertEqual(out["created"], 0)

    def test_grown_adapter_delegation(self):
        from nomorals.books.sources import adapter_for_url
        desc = SimpleNamespace(domain="grown.example", kinds=("book",))

        class FakeReg:
            def all(self):
                return [desc]

            def origin_for(self, d):
                return "grown"

        adapter = adapter_for_url("https://grown.example/novel/1",
                                  source_registry=FakeReg())
        self.assertEqual(adapter.name, "grown:grown.example")

    def test_download_story_texts_and_cover(self):
        from nomorals.books.sources import GenericAdapter
        adapter = GenericAdapter(name="fake", domains=("example.com",))
        adapter.novel = lambda url: StoryMeta(
            title="Tale", url=url, source="fake",
            cover_url="https://example.com/cover.jpg")
        adapter.chapter_list = lambda url, limit=0: [
            (1, "One", "https://example.com/1")]
        adapter.fetch_chapter = lambda url: Chapter(
            number=1, title="One", url=url, paragraphs=["Body text."])
        adapter.download_cover = lambda meta, dest: str(
            Path(dest) / "cover.jpg")
        out = adapter.download_story("https://example.com/tale",
                                     cover_dir="/tmp/covers")
        self.assertEqual(out["chapter_texts"], ["Body text."])
        self.assertEqual(out["cover_url"],
                         "https://example.com/cover.jpg")
        self.assertTrue(out["cover_path"].endswith("cover.jpg"))

    def test_search_per_source_ceiling_env(self):
        from nomorals.books import sources
        captured = {}
        original = sources.ADAPTERS[0].search

        def fake_search(query, limit=10):
            captured["limit"] = limit
            return []

        sources.ADAPTERS[0].search = fake_search
        try:
            sources.search_all("dragon", limit=10,
                               sources=[sources.ADAPTERS[0].name])
            self.assertEqual(captured["limit"], 30)  # scales, no 50 ceiling
            with mock.patch.dict(
                    os.environ, {"NM_BOOKS_SEARCH_PER_SOURCE": "7"}):
                sources.search_all("dragon", limit=10,
                                   sources=[sources.ADAPTERS[0].name])
            self.assertEqual(captured["limit"], 7)
        finally:
            sources.ADAPTERS[0].search = original


if __name__ == "__main__":
    unittest.main()
