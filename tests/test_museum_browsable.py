"""Devon museum, made real: a browsable museum, not a flat census.

Failing-first for the museum lane (base 0b3a4ceb). What is wrong on
base, pinned here:

* /museum returns the whole census as one flat wall of text — no hall,
  no pages, no buttons, nothing to tap, no way to open an item.
* The Impossible reader's digested facts (physics / chemistry /
  biology, shelved into the knowledge graph) are invisible: the museum
  has no knowledge-graph exhibitor.
* Shelved files are invisible from /museum: the files fold-in into the
  central museum never happened.
* Only characters WITH a learn doc exhibit; character definitions
  themselves never show.
* Books carry no class tag, so the Library's class shelving is
  invisible in the museum.
* Three museum construction sites (chat tool, console, file class)
  build three different censuses.
* The museum has no font of its own.

The rig is the museum-command harness (real tools, tmp home); the
character half redirects the default character dir with
NOMORALS_DATA_DIR so no test writes into the real home.
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any

from nomorals.agents.context import build_context
from nomorals.agents.partner_runtime import PartnerRuntime
from nomorals.core.config import load_settings
from nomorals.core.policy import CapabilitySet
from tests.test_gapfix_museum_command import _msg
from tests.test_gapfix_museum_send import _SendRecordingGateway

_BOOK_TEXT = (
    "Chapter One\n\nThe quick brown fox jumps over the lazy dog, "
    "and the dog watches the fox go by without a sound.\n\n"
    "Chapter Two\n\nPack my box with five dozen liquor jugs, "
    "and pour a cup of tea while the kettle sings its song.\n\n"
    "Chapter Three\n\nHow vexingly quick daft zebras jump, "
    "and the brown fox runs home through the quiet evening.\n")


def _text(reply: Any) -> str:
    return str(getattr(reply, "text", reply) or "")


def _buttons(reply: Any) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for row in (getattr(reply, "buttons", None) or []):
        for label, data in row:
            out.append((str(label), str(data)))
    return out


class _MuseumBase(unittest.TestCase):
    def setUp(self) -> None:
        scratch = Path.home() / "workspace" / "devon-museum-verify"
        scratch.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(
            prefix="nm-museum-browsable-", dir=str(scratch))
        self._old_data_dir = os.environ.get("NOMORALS_DATA_DIR")
        os.environ["NOMORALS_DATA_DIR"] = str(
            Path(self.tmp.name) / "nomorals-data")
        settings = load_settings(overrides={
            "home": self.tmp.name,
            "partner.platforms": "local",
            "chat.local_enabled": "true",
            "partner.owner_chats": "5478650254",
            "partner.owner_sender_ids": "5478650254",
        })
        self.context = build_context(
            settings, with_executor=False, with_router=False,
            with_tools=True)

        class _Router:
            def chat(self, *a: Any, **k: Any) -> Any:
                raise AssertionError("test must not call the model")

        self.context.router = _Router()
        self.gateway = _SendRecordingGateway()
        self.runtime = PartnerRuntime(self.context, gateway=self.gateway)

    def tearDown(self) -> None:
        with contextlib.suppress(Exception):
            self.runtime.stop()
        self.context.close()
        self.tmp.cleanup()
        if self._old_data_dir is None:
            os.environ.pop("NOMORALS_DATA_DIR", None)
        else:
            os.environ["NOMORALS_DATA_DIR"] = self._old_data_dir

    def _run(self, text: str, *, owner: bool = True,
             chat_key: str = "telegram:999") -> Any:
        return self.runtime.handle_control(
            text, chat_key, message=_msg(text, chat_key=chat_key,
                                         owner=owner))

    def _tool_census(self) -> Any:
        outcome = self.context.tools.call("museum_census", capabilities=CapabilitySet.all())
        self.assertTrue(outcome.ok, outcome)
        return outcome.value

    def _ingest_book(self, title: str = "Test Book") -> str:
        book = Path(self.tmp.name) / "test-book.txt"
        book.write_text(_BOOK_TEXT, encoding="utf-8")
        ingested = self.context.tools.call("library_ingest", capabilities=CapabilitySet.all(), path=str(book), title=title)
        self.assertTrue(ingested.ok, ingested)
        return str(ingested.value["slug"])

    def _seed_downloads(self, count: int) -> list[Path]:
        root = Path(self.tmp.name) / "data" / "downloads"
        root.mkdir(parents=True, exist_ok=True)
        out = []
        for i in range(1, count + 1):
            p = root / f"note-{i:02d}.txt"
            p.write_text(f"downloaded note {i}\n", encoding="utf-8")
            out.append(p)
        return out

    def _seed_impossible_facts(self) -> list[str]:
        from nomorals.agents.kg import KnowledgeGraph
        from nomorals.impossible.library import shelve_digestion

        graph = KnowledgeGraph(self.context.db)
        res = shelve_digestion(
            graph, claim_id="test-claim-1",
            problem="what is quantum tunnelling",
            digest_result={"results": {
                "arxiv": [
                    {"status": "found",
                     "title": "Quantum tunnelling in enzymes",
                     "source": "arXiv",
                     "url": "https://arxiv.org/abs/2401.00001",
                     "doi": "10.48550/arXiv.2401.00001",
                     "year": "2024",
                     "abstract": "Enzymes exploit tunnelling."},
                    {"status": "found",
                     "title": "Tunnelling rates in water",
                     "source": "arXiv",
                     "url": "https://arxiv.org/abs/2401.00002",
                     "doi": "",
                     "year": "2023",
                     "abstract": "Water tunnels too."},
                ]}},
            domain="physics")
        self.assertEqual(res.get("shelved"), 2, res)
        return ["Quantum tunnelling in enzymes",
                "Tunnelling rates in water"]

    def _seed_characters(self) -> None:
        from nomorals.characters.character import Character
        from nomorals.characters.store import CharacterStore

        chars = Path(self.tmp.name) / "nomorals-data" / "characters"
        store = CharacterStore(data_dir=chars)
        store.save(Character(id="ava", name="Ava", roles=["sage"]))
        store.save(Character(id="rex", name="Rex", roles=["dj"]))
        learn_dir = chars / "learn"
        learn_dir.mkdir(parents=True, exist_ok=True)
        (learn_dir / "ava.json").write_text(json.dumps({
            "version": 1,
            "entries": [{"text": "Ava learned the route",
                         "grade": 0.9}],
            "stats": {"graded": 1, "mean_grade": 0.9}}),
            encoding="utf-8")

    def _seed_file(self) -> Path:
        from nomorals.files.store import FileStore

        # A plain-path ref must sit under a file root: the loose file
        # starts in the downloads intake, then shelves away from it.
        loose = Path(self.tmp.name) / "data" / "downloads" / "loose-note.txt"
        loose.parent.mkdir(parents=True, exist_ok=True)
        loose.write_text("a shelved note\n", encoding="utf-8")
        store = FileStore(self.context)
        shelved = store.shelve(str(loose))
        return Path(str(shelved.path))


class MuseumCollectionsTest(_MuseumBase):
    def test_impossible_facts_exhibit(self) -> None:
        titles = self._seed_impossible_facts()
        value = self._tool_census()
        self.assertIn("impossible-facts", value["by_shelf"])
        facts = [c for c in value["artifacts"]
                 if c["kind"] == "impossible-fact"]
        self.assertEqual(len(facts), 2)
        got = {c["title"] for c in facts}
        self.assertEqual(got, set(titles))
        for card in facts:
            self.assertFalse(card["sendable"])
            self.assertIn("domain:physics", card["tags"])
            self.assertIn("source:arXiv", card["tags"])

    def test_knowledge_graph_lists_digested_facts(self) -> None:
        from nomorals.agents.kg import KnowledgeGraph

        self._seed_impossible_facts()
        graph = KnowledgeGraph(self.context.db)
        rows = graph.digested_facts("impossible_digest")
        self.assertEqual(len(rows), 2)
        self.assertEqual(
            {r["title"] for r in rows},
            {"Quantum tunnelling in enzymes",
             "Tunnelling rates in water"})
        self.assertEqual({r["domain"] for r in rows}, {"physics"})

    def test_files_exhibit_in_central_museum(self) -> None:
        shelved = self._seed_file()
        value = self._tool_census()
        files = [c for c in value["artifacts"]
                 if c["shelf"].startswith("files")]
        self.assertEqual(len(files), 1, value["by_shelf"])
        self.assertEqual(files[0]["path"], str(shelved))
        self.assertTrue(files[0]["sendable"])

    def test_all_characters_exhibit(self) -> None:
        self._seed_characters()
        value = self._tool_census()
        chars = [c for c in value["artifacts"]
                 if c["kind"] == "character"]
        self.assertEqual({c["title"] for c in chars},
                         {"Ava — sage", "Rex — dj"})
        self.assertIn("characters", value["by_shelf"])
        # The learned one keeps its learned card too.
        learned = [c for c in value["artifacts"]
                   if c["kind"] == "character-learned"]
        self.assertEqual(len(learned), 1)
        self.assertIn("Ava", learned[0]["title"])

    def test_book_carries_class_tag(self) -> None:
        slug = self._ingest_book()
        outcome = self.context.tools.call("museum_library", capabilities=CapabilitySet.all(), action="classify", slug=slug,
            class_name="physics")
        self.assertTrue(outcome.ok, outcome)
        value = self._tool_census()
        books = [c for c in value["artifacts"]
                 if c["kind"] == "library-book"]
        self.assertEqual(len(books), 1)
        self.assertIn("class:physics", books[0]["tags"])

    def test_library_book_classes_map(self) -> None:
        from nomorals.books.library import Library

        slug = self._ingest_book()
        lib = Library(self.context)
        lib.classify(slug, "physics")
        self.assertEqual(lib.book_classes_map(), {slug: ["physics"]})

    def test_three_construction_sites_agree(self) -> None:
        from nomorals.cmdline.commands.museum import _museum as _console_museum
        from nomorals.files.exhibit import museum_with_files

        self._seed_impossible_facts()
        self._seed_characters()
        self._seed_file()
        self._seed_downloads(2)
        tool_shelves = set(self._tool_census()["by_shelf"])
        console_shelves = set(
            _console_museum(self.context).census()["by_shelf"])
        files_shelves = set(
            museum_with_files(self.context).census()["by_shelf"])
        self.assertEqual(tool_shelves, console_shelves,
                         (tool_shelves, console_shelves))
        self.assertEqual(tool_shelves, files_shelves,
                         (tool_shelves, files_shelves))
        for shelf in ("impossible-facts", "characters"):
            self.assertIn(shelf, tool_shelves)
        self.assertTrue(
            any(s.startswith("files") for s in tool_shelves),
            tool_shelves)


class MuseumBoardTest(_MuseumBase):
    def test_bare_museum_is_a_hall_not_a_wall(self) -> None:
        self._ingest_book()
        self._seed_downloads(3)
        reply = self._run("/museum")
        self.assertTrue(hasattr(reply, "buttons"), reply)
        self.assertEqual(getattr(reply, "session", ""), "museum")
        text = _text(reply)
        # The hall names shelves and counts — never card lines.
        self.assertIn("library-books", text)
        self.assertIn("downloads-files", text)
        self.assertNotIn("library-book:", text)
        self.assertNotIn("downloads-files:note", text)
        data = [d for _label, d in _buttons(reply)]
        self.assertIn("museum shelf library-books", data)
        self.assertIn("museum shelf downloads-files", data)

    def test_empty_museum_hall_says_so(self) -> None:
        # An empty museum is a plain sentence — no buttons, nothing
        # to tap (the drafts board's "no drafts" shape).
        reply = self._run("/museum")
        self.assertIsInstance(reply, str)
        # card_for_text restyles the sentence ("Museum — empty. ..."),
        # so pin the words it actually carries, not the pre-frame form.
        self.assertIn("Museum — empty", reply)
        self.assertEqual(_buttons(reply), [])

    def test_flat_census_still_available(self) -> None:
        self._ingest_book()
        tool_value = self._tool_census()
        reply = self._run("/museum all")
        self.assertIsInstance(reply, str)
        self.assertEqual(reply, tool_value["card_text"])

    def test_shelf_board_pages_eight_at_a_time(self) -> None:
        self._seed_downloads(10)
        reply = self._run("/museum shelf downloads-files")
        self.assertTrue(hasattr(reply, "buttons"), reply)
        text = _text(reply)
        for n in range(1, 9):
            self.assertIn(f"{n}. ", text)
        self.assertNotIn("9. ", text)
        data = [d for _label, d in _buttons(reply)]
        self.assertIn("museum open 1", data)
        self.assertIn("museum open 8", data)
        self.assertNotIn("museum open 9", data)
        self.assertIn("museum page 2", data)
        page2 = self._run("/museum page 2")
        text2 = _text(page2)
        self.assertIn("9. ", text2)
        self.assertIn("10. ", text2)
        self.assertIn("note-09.txt", text2)
        self.assertIn("note-10.txt", text2)
        self.assertNotIn("note-01.txt", text2)
        data2 = [d for _label, d in _buttons(page2)]
        self.assertIn("museum open 9", data2)
        self.assertIn("museum open 10", data2)
        self.assertIn("museum page 1", data2)

    def test_shelf_name_opens_the_board_too(self) -> None:
        self._seed_downloads(2)
        reply = self._run("/museum downloads-files")
        self.assertTrue(hasattr(reply, "buttons"), reply)
        self.assertEqual(getattr(reply, "session", ""), "museum")
        self.assertIn("1. ", _text(reply))

    def test_open_item_shows_detail_and_send(self) -> None:
        paths = self._seed_downloads(2)
        self._run("/museum shelf downloads-files")
        reply = self._run("/museum open 1")
        text = _text(reply)
        self.assertIn("downloads-files:note-01.txt", text)
        self.assertIn(str(paths[0]), text)
        data = [d for _label, d in _buttons(reply)]
        self.assertIn("museum send 1", data)
        self.assertIn("museum page 1", data)

    def test_send_number_sends_the_card(self) -> None:
        paths = self._seed_downloads(2)
        self._run("/museum shelf downloads-files")
        reply = self._run("/museum send 1")
        self.assertEqual(len(self.gateway.files), 1)
        sent = self.gateway.files[0]
        self.assertEqual(sent["path"], str(paths[0]))
        self.assertIn("sent", str(reply))

    def test_open_impossible_fact_shows_its_digest(self) -> None:
        self._seed_impossible_facts()
        board = self._run("/museum shelf impossible-facts")
        # The board's own order decides the number — read it off the
        # board, never assume the shelf order.
        number = None
        for line in _text(board).splitlines():
            if "Quantum tunnelling in enzymes" in line:
                number = line.split(".", 1)[0].strip()
                break
        self.assertIsNotNone(number, _text(board))
        reply = self._run(f"/museum open {number}")
        text = _text(reply)
        self.assertIn("Quantum tunnelling in enzymes", text)
        self.assertIn("arXiv", text)
        self.assertIn("https://arxiv.org/abs/2401.00001", text)
        self.assertIn("Enzymes exploit tunnelling.", text)
        # A graph node has no file: no send button.
        data = [d for _label, d in _buttons(reply)]
        self.assertNotIn(f"museum send {number}", data)


class MuseumFontTest(unittest.TestCase):
    def test_museum_has_its_own_font(self) -> None:
        from nomorals.social.chat.design import (
            DEFAULT_FONTS,
            SETTLED_FONTS,
            SURFACE_FONTS,
            fonts_for,
        )

        self.assertIn("museum", SURFACE_FONTS)
        self.assertEqual(len(SURFACE_FONTS["museum"]), 5)
        self.assertNotEqual(fonts_for("museum"), SETTLED_FONTS)
        self.assertNotEqual(fonts_for("museum"), DEFAULT_FONTS)
