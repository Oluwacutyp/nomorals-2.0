"""Museum / libraries / artifacts are real surfaces, end to end.

Audit gaps pinned here (failing-first on base 3017c64):
- plural aliases /museums /libraries /artifacts parse to nothing
  (unknown slash falls into conversation);
- saved artifacts (ArtifactStore, the /artifact store) have NO
  museum shelf — the census exhibits apkforge/library/characters/
  downloads/vault/files but never the artifacts themselves, so
  /museum, museum_census and museum_library search cannot see,
  open, or send them;
- /library has list/shelf/search/send/cite but no open/read/info
  for one book;
- /artifact has info but no open verb.

Everything else audited already real: singular commands registered
+ help + catalog + owner gate, hall/shelf/open/page/send board,
library class shelves from the real Library, artifact
list/info/search/send/export from the real ArtifactStore, brain
tools museum_census/museum_find/museum_library.
"""

from __future__ import annotations

import contextlib
import tempfile
import unittest
from pathlib import Path
from typing import Any

from nomorals.agents.context import build_context
from nomorals.agents.partner_runtime import PartnerRuntime
from nomorals.core.config import load_settings
from nomorals.core.policy import CapabilitySet
from nomorals.social.chat.control import (
    caller_may_run,
    command_scope,
    parse_control,
)
from nomorals.storage.artifacts import ArtifactStore
from nomorals.storage.blob import BlobStore
from tests.test_books_library import BOOK_TEXT
from tests.test_gapfix_museum_command import _msg
from tests.test_gapfix_museum_send import _SendRecordingGateway

SCRATCH = Path.home() / "workspace" / "devon-convtxt-museum-verify"


class PluralAliasTest(unittest.TestCase):
    def test_plurals_resolve_to_singular_kinds(self) -> None:
        for plural, singular in (("museums", "museum"),
                                 ("libraries", "library"),
                                 ("artifacts", "artifact")):
            cmd = parse_control(f"/{plural} list")
            self.assertIsNotNone(cmd, plural)
            assert cmd is not None
            self.assertEqual(cmd.kind, singular)
            self.assertEqual(cmd.tail, "list")
            # owner-only exactly like the singular
            self.assertEqual(command_scope(plural), "personal")
            self.assertFalse(caller_may_run(plural, False))
            self.assertTrue(caller_may_run(plural, True))


class RealSurfacesChatTest(unittest.TestCase):
    def setUp(self) -> None:
        SCRATCH.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(
            prefix="nm-museum-real-", dir=str(SCRATCH))
        settings = load_settings(overrides={
            "home": self.tmp.name,
            "partner.platforms": "local",
            "chat.local_enabled": "true",
            "partner.owner_chats": "5478650254",
            "partner.owner_sender_ids": "5478650254",
        })
        self.ctx = build_context(settings, with_executor=False,
                                 with_router=False, with_tools=True)

        class _Router:
            def chat(self, *a: Any, **k: Any) -> Any:
                raise AssertionError("test must not call the model")

        self.ctx.router = _Router()
        # a real book on a real class shelf
        book = Path(self.tmp.name) / "dragon.txt"
        book.write_text(BOOK_TEXT, encoding="utf-8")
        ingested = self.ctx.tools.call(
            "library_ingest", capabilities=CapabilitySet.all(),
            path=str(book), title="Dragon Codex")
        self.assertTrue(ingested.ok, ingested)
        self.slug = ingested.value["slug"]
        # a real saved artifact in the /artifact store (same
        # construction the handler uses: db + blobs beside it);
        # big compressible text so the blob lands gzip-compressed —
        # a museum send must still deliver the real bytes, never
        # the .gz blob file
        db = self.ctx.db
        self.store = ArtifactStore(
            db, BlobStore(db, Path(db.path).parent / "blobs"))
        self.body = "# Q3 report\n\n" + "revenue grew. " * 600
        self.report = self.store.put_text(
            self.body, type="report", creator="analyst",
            metadata={"title": "Q3 report"})
        self.store.set_alias("latest-report", self.report.id)
        self.runtime = PartnerRuntime(
            self.ctx, gateway=_SendRecordingGateway())
        self.gateway = self.runtime.gateway

    def tearDown(self) -> None:
        with contextlib.suppress(Exception):
            self.runtime.stop()
        with contextlib.suppress(Exception):
            self.ctx.close()
        self.tmp.cleanup()

    def _run(self, text: str, *, owner: bool = True) -> Any:
        return self.runtime.handle_control(
            text, "telegram:999", message=_msg(text, owner=owner))

    def _text(self, reply: Any) -> str:
        return str(getattr(reply, "text", reply) or "")

    # ── artifacts live in the museum ─────────────────────────────
    def test_museum_census_exhibits_saved_artifacts(self) -> None:
        outcome = self.ctx.tools.call(
            "museum_census", capabilities=CapabilitySet.all())
        self.assertTrue(outcome.ok, outcome)
        value = outcome.value
        self.assertIn("artifacts", value["by_shelf"])
        cards = [c for c in value["artifacts"]
                 if c["shelf"] == "artifacts"]
        self.assertEqual([c["id"] for c in cards],
                         [f"artifact:{self.report.id}"])
        card = cards[0]
        self.assertEqual(card["title"], "Q3 report")
        self.assertTrue(card["sendable"])
        self.assertIn("report", card["tags"])
        self.assertIn("alias:latest-report", card["tags"])

    def test_museum_hall_and_shelf_show_artifacts(self) -> None:
        hall = self._text(self._run("/museum"))
        self.assertIn("artifacts", hall)
        self.assertIn("library-books", hall)
        board = self._text(self._run("/museum artifacts"))
        self.assertIn("Q3 report", board)
        opened = self._text(self._run("/museum open 1"))
        self.assertIn("Q3 report", opened)
        self.assertIn(self.report.id, opened)

    def test_museum_search_finds_artifact_by_human_name(self) -> None:
        reply = self._text(self._run("/museum search Q3"))
        self.assertIn("Q3 report", reply)
        outcome = self.ctx.tools.call(
            "museum_library", capabilities=CapabilitySet.all(),
            action="search", query="Q3")
        self.assertTrue(outcome.ok, outcome)
        ids = [c["id"] for c in outcome.value["museum_cards"]]
        self.assertIn(f"artifact:{self.report.id}", ids)

    def test_museum_send_artifact_delivers_real_bytes(self) -> None:
        reply = self._text(
            self._run(f"/museum send artifact:{self.report.id}"))
        self.assertIn("Q3 report", reply)
        # file_send tool path: gateway recorded the file; bytes are
        # the artifact body, not the gzip blob
        self.assertEqual(len(self.gateway.files), 1)
        sent = Path(self.gateway.files[0]["path"])
        self.assertEqual(sent.read_bytes(),
                         self.store.read(self.report.id))

    def test_museum_zip_artifact_refuses_in_words(self) -> None:
        reply = self._text(
            self._run(f"/museum zip artifact:{self.report.id}"))
        self.assertIn("/artifact", reply)

    # ── plural surfaces run, not just parse ──────────────────────
    def test_plural_commands_run(self) -> None:
        self.assertIn("Q3 report",
                      self._text(self._run("/artifacts list")))
        self.assertIn("Dragon Codex",
                      self._text(self._run("/libraries")))
        self.assertIn("artifacts",
                      self._text(self._run("/museums")))

    # ── open paths ───────────────────────────────────────────────
    def test_library_open_one_book(self) -> None:
        self._run(f"/library class {self.slug} fantasy")
        for verb in ("open", "read", "info"):
            reply = self._text(self._run(f"/library {verb} {self.slug}"))
            self.assertIn("Dragon Codex", reply, verb)
            self.assertIn("fantasy", reply, verb)
            self.assertIn(self.slug, reply, verb)
        outcome = self.ctx.tools.call(
            "museum_library", capabilities=CapabilitySet.all(),
            action="open", slug=self.slug)
        self.assertTrue(outcome.ok, outcome)
        self.assertEqual(outcome.value["slug"], self.slug)
        self.assertIn("fantasy", outcome.value["classes"])

    def test_library_open_unknown_book_refuses(self) -> None:
        reply = self._text(self._run("/library open no-such-book"))
        self.assertIn("no-such-book", reply)
        self.assertNotIn("Dragon Codex", reply)

    def test_artifact_open_is_info(self) -> None:
        reply = self._text(
            self._run(f"/artifact open {self.report.id}"))
        self.assertIn(self.report.id, reply)
        self.assertIn("report", reply)


if __name__ == "__main__":
    unittest.main()
