"""Devon opens any file sent in chat (gapfix191).

The live case: a WhatsApp chat where CHARLES THE FIRST forwarded two
.docx files and the user could not open them from the phone. Devon must
open whatever lands in a chat and say what it is about.

Fixtures are REAL artifacts, never hand-built minimal zips: the .docx
comes from the repo's own WordEditor, the .pdf from the repo's own
to_pdf writer, .txt/.csv as plain text the engine parses.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from types import SimpleNamespace
from typing import Any

from nomorals.agents.partner.brain import PartnerBrain
from nomorals.agents.partner.chat_documents import (
    ChatDocumentError,
    digest_document,
    is_document_media,
    open_chat_document,
)
from nomorals.agents.partner.runtime import PartnerRuntime
from nomorals.documents.convert import to_pdf
from nomorals.documents.expose import read_document
from nomorals.documents.word.edit import WordEditor
from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef, MediaRef

DOCX_NAME = "PROJECT PRELIMINARY PAGES.docx"
PDF_NAME = "project political economic and climate policy current.pdf"


def _real_docx_bytes() -> bytes:
    """A real Word document from the repo's own WordEditor."""
    ed = WordEditor.create(title="Project Preliminary Pages",
                           author="Charles")
    ed.add_heading("Project Preliminary Pages", level=1)
    ed.add_paragraph(
        "This project studies political economy and climate policy in "
        "Nigeria. The preliminary pages set out the background, the "
        "problem statement, and the research questions.")
    ed.add_heading("Background", level=2)
    ed.add_paragraph(
        "Climate policy shapes farming, trade and energy. The study "
        "asks how political decisions change what farmers can grow "
        "and sell.")
    ed.add_heading("Research Questions", level=2)
    ed.add_paragraph(
        "First, which policies help small farmers adapt to changing "
        "rain? Second, how do trade rules affect food prices?")
    return ed.save()


def _real_pdf_bytes() -> bytes:
    """A real PDF from the repo's own pure-Python PDF writer."""
    doc = read_document(data=_real_docx_bytes(), filename=DOCX_NAME)
    return to_pdf(doc)


def _write(tmp: str, name: str, data: bytes) -> str:
    path = os.path.join(tmp, name)
    with open(path, "wb") as fh:
        fh.write(data)
    return path


def _msg(*, text: str = "", media: list | None = None,
         meta: dict | None = None,
         chat_key: str = "whatsapp:2348012345678") -> ChatMessage:
    platform, _, chat_id = chat_key.partition(":")
    return ChatMessage(
        chat=ChatRef(platform=platform, chat_id=chat_id,
                     kind=ChatKind.DM),
        incoming=True, text=text, sender="Charles",
        sender_id=chat_id, media=list(media or []),
        meta=dict(meta or {}))


def _brain(extras: dict | None = None) -> Any:
    brain = PartnerBrain.__new__(PartnerBrain)
    brain.context = SimpleNamespace(tools=None,
                                    extras=dict(extras or {}))
    brain._last_stt_failure_reason = ""
    return brain


class IsDocumentMediaTest(unittest.TestCase):
    def test_document_and_file_kinds_count(self) -> None:
        self.assertTrue(is_document_media(
            MediaRef(path="/tmp/a.docx", kind="document",
                     mime="application/vnd.openxmlformats-officedocument"
                          ".wordprocessingml.document", name="a.docx")))
        self.assertTrue(is_document_media(
            MediaRef(path="/tmp/a.pdf", kind="file",
                     mime="application/pdf", name="a.pdf")))

    def test_image_audio_voice_video_never_count(self) -> None:
        for kind, mime in (("image", "image/jpeg"),
                           ("audio", "audio/mpeg"),
                           ("voice", "audio/ogg"),
                           ("video", "video/mp4")):
            self.assertFalse(is_document_media(
                MediaRef(path="/tmp/x", kind=kind, mime=mime, name="x")),
                kind)

    def test_mime_and_extension_backstop(self) -> None:
        self.assertTrue(is_document_media(
            MediaRef(path="/tmp/a", kind="", mime="application/pdf",
                     name="a")))
        self.assertTrue(is_document_media(
            MediaRef(path="/tmp/a", kind="", mime="",
                     name="notes.docx")))
        self.assertFalse(is_document_media(
            MediaRef(path="/tmp/a", kind="", mime="",
                     name="photo.jpg")))


class OpenChatDocumentTest(unittest.TestCase):
    def test_real_docx_opens_with_digest(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nm-fo-") as tmp:
            path = _write(tmp, DOCX_NAME, _real_docx_bytes())
            opened = open_chat_document(path=path, name=DOCX_NAME)
        self.assertEqual(opened.format, "docx")
        self.assertGreater(opened.words, 50)
        self.assertIn(DOCX_NAME, opened.digest)
        self.assertIn("climate policy", opened.digest)
        self.assertIn("Research Questions", opened.digest)
        self.assertIn("Research Questions", opened.text)

    def test_real_pdf_opens(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nm-fo-") as tmp:
            path = _write(tmp, PDF_NAME, _real_pdf_bytes())
            opened = open_chat_document(path=path, name=PDF_NAME)
        self.assertEqual(opened.format, "pdf")
        self.assertGreater(opened.words, 20)
        self.assertIn("climate policy", opened.digest)

    def test_txt_and_csv_open(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nm-fo-") as tmp:
            txt = _write(tmp, "notes.txt",
                         b"Meeting notes.\nThe market opens at nine and "
                         b"the traders gather by the gate.")
            opened = open_chat_document(path=txt, name="notes.txt")
            self.assertEqual(opened.format, "txt")
            self.assertIn("Meeting notes", opened.text)
            csv = _write(tmp, "prices.csv",
                         b"item,price\nrice,1200\nyam,800\n")
            opened = open_chat_document(path=csv, name="prices.csv")
            self.assertEqual(opened.format, "csv")
            self.assertIn("rice", opened.text)

    def test_unknown_format_is_honest(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nm-fo-") as tmp:
            path = _write(tmp, "mystery.xyz",
                          b"\x00\x01\x02\x03\x04\x05\x06\x07")
            with self.assertRaises(ChatDocumentError) as ctx:
                open_chat_document(path=path, name="mystery.xyz")
        self.assertIn("can't open", str(ctx.exception))
        self.assertIn(".xyz", str(ctx.exception))

    def test_empty_file_is_honest(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nm-fo-") as tmp:
            path = _write(tmp, "empty.docx", b"")
            with self.assertRaises(ChatDocumentError) as ctx:
                open_chat_document(path=path, name="empty.docx")
        self.assertIn("empty", str(ctx.exception))

    def test_no_size_limit(self) -> None:
        # Owner order, 2026-12-01: "No mb limits". A 21 MB text file
        # — over the old 20 MB cap — opens like any other file. (The
        # old cap test asserted the refusal; it is factually wrong
        # about the intended behaviour now, so it is replaced, not
        # kept.)
        with tempfile.TemporaryDirectory(prefix="nm-fo-") as tmp:
            path = os.path.join(tmp, "big.txt")
            with open(path, "wb") as fh:
                fh.write(b"lorem ipsum dolor sit amet. " * 800_000)
            self.assertGreater(os.path.getsize(path), 21 * 1024 * 1024)
            opened = open_chat_document(path=path, name="big.txt")
        self.assertEqual(opened.format, "txt")
        self.assertGreater(opened.words, 1_000_000)

    def test_missing_file_is_honest(self) -> None:
        with self.assertRaises(ChatDocumentError) as ctx:
            open_chat_document(path="/tmp/nm-fileopen-no-such-file.docx",
                               name="gone.docx")
        self.assertIn("couldn't read", str(ctx.exception).lower())


class DigestTest(unittest.TestCase):
    def test_digest_is_a_digest_not_a_dump(self) -> None:
        # A longer document: the digest must be much shorter than the
        # raw text, and the last paragraph must not ride along whole.
        ed = WordEditor.create(title="Project Preliminary Pages",
                               author="Charles")
        ed.add_heading("Project Preliminary Pages", level=1)
        ed.add_paragraph(
            "This project studies political economy and climate policy "
            "in Nigeria. The preliminary pages set out the background, "
            "the problem statement, and the research questions.")
        ed.add_heading("Background", level=2)
        for i in range(6):
            ed.add_paragraph(
                f"Background note {i + 1}: climate policy shapes "
                "farming, trade and energy across the regions. Rain "
                "patterns shift, markets move, and small farmers "
                "adjust what they plant each season.")
        ed.add_heading("Research Questions", level=2)
        ed.add_paragraph(
            "First, which policies help small farmers adapt to "
            "changing rain? Second, how do trade rules affect food "
            "prices?")
        doc = read_document(data=ed.save(), filename=DOCX_NAME)
        from nomorals.documents.model import full_text

        text = full_text(doc)
        digest = digest_document(doc, text, name=DOCX_NAME)
        self.assertIn(DOCX_NAME, digest)
        self.assertIn("docx document", digest)
        self.assertIn("In short:", digest)
        self.assertIn("Inside:", digest)
        self.assertLess(len(digest), len(text) // 2)
        self.assertNotIn(
            "Second, how do trade rules affect food prices?",
            digest)


class BrainDocumentNotesTest(unittest.TestCase):
    def _opened_extras(self) -> dict[str, Any]:
        with tempfile.TemporaryDirectory(prefix="nm-fo-") as tmp:
            path = _write(tmp, DOCX_NAME, _real_docx_bytes())
            opened = open_chat_document(path=path, name=DOCX_NAME)
        return {"open_document": opened.to_note_dict()}

    def test_open_document_note_replaces_bare_file_note(self) -> None:
        brain = _brain(self._opened_extras())
        with tempfile.TemporaryDirectory(prefix="nm-fo-") as tmp:
            path = _write(tmp, DOCX_NAME, _real_docx_bytes())
            media = [MediaRef(path=path, kind="document",
                              mime="application/vnd.openxmlformats"
                                   "-officedocument.wordprocessingml"
                                   ".document", name=DOCX_NAME)]
            notes = brain._media_notes(
                _msg(text="what's it about?", media=media))
        joined = " ".join(notes)
        self.assertNotIn(f"file: {DOCX_NAME}", joined)
        self.assertIn(DOCX_NAME, joined)
        self.assertIn("climate policy", joined)
        self.assertIn("never dump it raw", joined)

    def test_bare_document_asks_first_not_summary(self) -> None:
        # Owner order, 2026-12-01: a document sent with no question
        # gets "what's this?" first, like a person would — never an
        # unprompted summary.
        brain = _brain(self._opened_extras())
        with tempfile.TemporaryDirectory(prefix="nm-fo-") as tmp:
            path = _write(tmp, DOCX_NAME, _real_docx_bytes())
            media = [MediaRef(path=path, kind="document",
                              mime="application/vnd.openxmlformats"
                                   "-officedocument.wordprocessingml"
                                   ".document", name=DOCX_NAME)]
            notes = brain._media_notes(_msg(media=media))
        joined = " ".join(notes)
        self.assertIn("what's this", joined.lower())
        self.assertNotIn("climate policy", joined)

    def test_no_open_record_keeps_bare_note(self) -> None:
        brain = _brain()
        media = [MediaRef(path="/tmp/x.docx", kind="document",
                          mime="application/pdf", name="x.docx")]
        notes = brain._media_notes(_msg(media=media))
        self.assertIn("file: x.docx", " ".join(notes))

    def test_follow_up_turn_sees_open_document(self) -> None:
        brain = _brain(self._opened_extras())
        notes = brain._media_notes(
            _msg(text="what does it say about farmers?"))
        joined = " ".join(notes)
        self.assertIn(DOCX_NAME, joined)
        self.assertIn("climate policy", joined)

    def test_document_error_note_is_honest(self) -> None:
        brain = _brain({"document_error": {
            "name": "mystery.xyz",
            "reason": "I can't open mystery.xyz — I don't recognise "
                      "that format (.xyz)."}})
        notes = brain._media_notes(_msg(text="what is it about?"))
        joined = " ".join(notes)
        self.assertIn("mystery.xyz", joined)
        self.assertIn("don't recognise", joined)
        self.assertIn("never pretend I read it", joined)

    def test_missed_document_download_is_honest(self) -> None:
        brain = _brain()
        notes = brain._media_notes(_msg(meta={"media_unavailable": [
            {"kind": "document", "reason": "download_failed"}]}))
        joined = " ".join(notes)
        self.assertIn("can't open it", joined)
        self.assertIn("never pretend I read it", joined)

    def test_image_note_untouched_by_document_branch(self) -> None:
        brain = _brain(self._opened_extras())
        media = [MediaRef(path="/tmp/p.jpg", kind="image",
                          mime="image/jpeg", name="p.jpg")]
        notes = brain._media_notes(_msg(media=media))
        self.assertIn("photo", " ".join(notes).lower())


class TurnExtrasPollutionTest(unittest.TestCase):
    def test_snapshot_without_active_turn_does_not_shadow_extras(
            self) -> None:
        # Chunk-order root: a direct _process_inner drive reaches
        # the brain seam's snapshot without begin_turn. That must
        # not leave ABSENT markers on the thread shadowing the
        # next reader's shared extras (the open document went
        # invisible for every later test in the chunk).
        from nomorals.core.turn_extras import (
            end_turn, snapshot_turn_extras, turn_extra)

        end_turn()
        snapshot_turn_extras(SimpleNamespace(extras={}))
        brain = _brain({"document_error": {
            "name": "mystery.xyz", "reason": "I can't open it."}})
        self.assertEqual(
            turn_extra(brain.context, "document_error"),
            brain.context.extras["document_error"])
        parts = brain._no_model_document_parts(_msg())
        self.assertIsNotNone(parts)
        assert parts is not None
        self.assertIn("couldn't open", " ".join(parts))
        end_turn()


class NoModelDocumentPartsTest(unittest.TestCase):
    def test_no_model_serves_the_digest(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nm-fo-") as tmp:
            path = _write(tmp, DOCX_NAME, _real_docx_bytes())
            opened = open_chat_document(path=path, name=DOCX_NAME)
        brain = _brain({"open_document": opened.to_note_dict()})
        parts = brain._no_model_document_parts(
            _msg(text="what's this about?"))
        self.assertIsNotNone(parts)
        assert parts is not None
        # Human voice (owner order, 2026-12-01): no system-voice
        # "No model" disclaimer — just the answer, like a person.
        self.assertNotIn("No model", " ".join(parts))
        self.assertIn("climate policy", " ".join(parts))

    def test_no_model_asks_first_on_bare_document(self) -> None:
        # Owner order, 2026-12-01: a document sent with no question
        # gets "What's this?" first — even with no model up.
        with tempfile.TemporaryDirectory(prefix="nm-fo-") as tmp:
            path = _write(tmp, DOCX_NAME, _real_docx_bytes())
            opened = open_chat_document(path=path, name=DOCX_NAME)
        brain = _brain({"open_document": opened.to_note_dict()})
        parts = brain._no_model_document_parts(_msg())
        self.assertEqual(parts, ["What's this?"])

    def test_no_model_serves_the_open_error(self) -> None:
        brain = _brain({"document_error": {
            "name": "mystery.xyz", "reason": "I can't open it."}})
        parts = brain._no_model_document_parts(_msg())
        self.assertIsNotNone(parts)
        assert parts is not None
        self.assertIn("couldn't open", " ".join(parts))

    def test_no_document_no_parts(self) -> None:
        self.assertIsNone(_brain()._no_model_document_parts(_msg()))


class RuntimeSeamTest(unittest.TestCase):
    def _runtime(self) -> Any:
        rt = PartnerRuntime.__new__(PartnerRuntime)
        rt.context = SimpleNamespace(extras={})
        return rt

    def test_document_opens_and_stays_open_for_follow_ups(self) -> None:
        rt = self._runtime()
        with tempfile.TemporaryDirectory(prefix="nm-fo-") as tmp:
            path = _write(tmp, DOCX_NAME, _real_docx_bytes())
            media = [MediaRef(path=path, kind="document",
                              mime="application/vnd.openxmlformats"
                                   "-officedocument.wordprocessingml"
                                   ".document", name=DOCX_NAME)]
            rt._open_chat_document_for(_msg(media=media))
            self.assertIn("open_document", rt.context.extras)
            self.assertEqual(
                rt.context.extras["open_document"]["name"], DOCX_NAME)
            self.assertIn("whatsapp:2348012345678",
                          rt._open_chat_documents)
            # Follow-up, no new media: the open document is re-set.
            rt.context.extras.clear()
            rt._open_chat_document_for(
                _msg(text="what does it say about farmers?"))
            self.assertEqual(
                rt.context.extras["open_document"]["name"], DOCX_NAME)

    def test_unopenable_document_stamps_honest_error(self) -> None:
        rt = self._runtime()
        with tempfile.TemporaryDirectory(prefix="nm-fo-") as tmp:
            path = _write(tmp, "mystery.xyz",
                          b"\x00\x01\x02\x03\x04\x05\x06\x07")
            media = [MediaRef(path=path, kind="file",
                              mime="application/octet-stream",
                              name="mystery.xyz")]
            rt._open_chat_document_for(_msg(media=media))
        self.assertNotIn("open_document", rt.context.extras)
        self.assertIn("document_error", rt.context.extras)
        self.assertIn("can't open",
                      rt.context.extras["document_error"]["reason"])

    def test_new_document_replaces_old_one(self) -> None:
        rt = self._runtime()
        with tempfile.TemporaryDirectory(prefix="nm-fo-") as tmp:
            p1 = _write(tmp, DOCX_NAME, _real_docx_bytes())
            rt._open_chat_document_for(_msg(media=[MediaRef(
                path=p1, kind="document", name=DOCX_NAME)]))
            p2 = _write(tmp, "notes.txt",
                        b"Second file.\nThe rain came late this year.")
            rt._open_chat_document_for(_msg(media=[MediaRef(
                path=p2, kind="file", mime="text/plain",
                name="notes.txt")]))
            self.assertEqual(
                rt.context.extras["open_document"]["name"], "notes.txt")

    def test_images_and_plain_text_leave_no_document_state(self) -> None:
        rt = self._runtime()
        rt._open_chat_document_for(_msg(media=[MediaRef(
            path="/tmp/p.jpg", kind="image", mime="image/jpeg",
            name="p.jpg")]))
        self.assertNotIn("open_document", rt.context.extras)
        self.assertNotIn("document_error", rt.context.extras)
        rt._open_chat_document_for(_msg(text="hello there"))
        self.assertNotIn("open_document", rt.context.extras)

    def test_missing_file_never_breaks_intake(self) -> None:
        rt = self._runtime()
        rt._open_chat_document_for(_msg(media=[MediaRef(
            path="/tmp/nm-fileopen-no-such-file.docx",
            kind="document", name="gone.docx")]))
        self.assertIn("document_error", rt.context.extras)


if __name__ == "__main__":
    unittest.main()
