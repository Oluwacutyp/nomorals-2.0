"""Slice 12 (census #11) — documents sweep tests.

Covers: the documents cap registry (all 11 knobs, env override,
0 = unlimited, enforcement at the real call sites), document
versioning (snapshot/list/diff/restore/prune), citation verification
(matched / unmatched / uncited / malformed / no-bibliography), the
contract-review bridge (real legal playbook, no duplicate rules),
the expose facade + CLI verbs, the Devon brain tool, and the
standing guards (no real stubs, no NotImplementedError in the
package, no unregistered documents cap constant).

Stdlib + repo only, no network.
"""

from __future__ import annotations

import ast
import io
import json
import os
import pathlib
import tempfile
import unittest
import unittest.mock
import zipfile
from types import SimpleNamespace

from nomorals.core.limits import registered_caps
from nomorals.documents import Document, Section
from nomorals.documents import versions as versions_mod
from nomorals.documents.citations import (
    format_citation_reply,
    verify_citations,
)
from nomorals.documents.contracts import (
    contract_review_available,
    diff_document_contract,
    format_contract_reply,
    review_document_contract,
)
from nomorals.documents.expose import (
    convert_file,
    document_capabilities,
    verify_document_citations,
)
from nomorals.documents.limits import (
    max_group_depth,
    max_item_depth,
    max_json_depth,
    max_ocr_pages,
    max_package_bytes,
    max_part_bytes,
    max_read_chars,
    max_sheet_cells,
    max_xml_depth,
    max_xml_elements,
    max_xml_parse_depth,
)
from nomorals.documents.versions import open_version_store

DOCS_DIR = pathlib.Path(__file__).resolve().parent.parent \
    / "nomorals" / "documents"


def _paper() -> Document:
    return Document(format="text", title="Paper", sections=[
        Section(level=1, heading="Intro",
                text="As shown before [1] and by Smith (2020), things work."),
        Section(level=1, heading="References",
                text="[1] Doe, J. A study. doi:10.1234/abc.\n"
                     "[2] Smith, J. (2020). Another study. "
                     "https://example.com/paper"),
    ])


class TestDocumentsCapsRegistry(unittest.TestCase):
    def test_all_eleven_knobs_registered(self) -> None:
        import nomorals.documents.limits  # noqa: F401 - populates registry

        keys = {spec.env_key for spec in registered_caps()
                if spec.area == "documents"}
        expected = {
            "NM_DOCUMENTS_MAX_PACKAGE_BYTES",
            "NM_DOCUMENTS_MAX_PART_BYTES",
            "NM_DOCUMENTS_MAX_XML_DEPTH",
            "NM_DOCUMENTS_MAX_XML_ELEMENTS",
            "NM_DOCUMENTS_MAX_ITEM_DEPTH",
            "NM_DOCUMENTS_MAX_GROUP_DEPTH",
            "NM_DOCUMENTS_OCR_MAX_PAGES",
            "NM_DOCUMENTS_JSON_MAX_DEPTH",
            "NM_DOCUMENTS_XML_MAX_DEPTH",
            "NM_DOCUMENTS_MAX_SHEET_CELLS",
            "NM_DOCUMENTS_READ_MAX_CHARS",
        }
        self.assertEqual(expected, keys)

    def test_defaults_reproduce_today(self) -> None:
        self.assertEqual(64 * 1024 * 1024, max_package_bytes())
        self.assertEqual(32 * 1024 * 1024, max_part_bytes())
        self.assertEqual(100, max_xml_depth())
        self.assertEqual(500_000, max_xml_elements())
        self.assertEqual(100, max_item_depth())
        self.assertEqual(100, max_group_depth())
        self.assertEqual(25, max_ocr_pages())
        self.assertEqual(1_000_000, max_sheet_cells())
        # Silent-truncation bounds default to unlimited (the fix).
        self.assertEqual(0, max_json_depth())
        self.assertEqual(0, max_xml_parse_depth())
        self.assertEqual(0, max_read_chars())

    def test_env_override_and_unlimited(self) -> None:
        with unittest.mock.patch.dict(
                os.environ,
                {"NM_DOCUMENTS_MAX_XML_ELEMENTS": "7",
                 "NM_DOCUMENTS_MAX_PACKAGE_BYTES": "0"}):
            self.assertEqual(7, max_xml_elements())
            self.assertEqual(0, max_package_bytes())

    def test_read_chars_knob(self) -> None:
        # Default is unlimited (0); the old 4,000 cut is opt-in.
        with unittest.mock.patch.dict(
                os.environ, {"NM_DOCUMENTS_READ_MAX_CHARS": "4000"}):
            self.assertEqual(4000, max_read_chars())
        with unittest.mock.patch.dict(
                os.environ, {"NM_DOCUMENTS_READ_MAX_CHARS": "0"}):
            self.assertEqual(0, max_read_chars())
        with unittest.mock.patch.dict(
                os.environ, {"NM_DOCUMENTS_READ_MAX_CHARS": "bogus"}):
            self.assertEqual(0, max_read_chars())

    def test_xml_element_cap_enforced_live(self) -> None:
        from nomorals.documents import DocumentError
        from nomorals.documents.word.ooxml import parse_xml_bounded

        xml = b"<r>" + b"<a/>" * 20 + b"</r>"
        self.assertIsNotNone(parse_xml_bounded(xml, "test"))
        with unittest.mock.patch.dict(
                os.environ, {"NM_DOCUMENTS_MAX_XML_ELEMENTS": "5"}):
            with self.assertRaises(DocumentError):
                parse_xml_bounded(xml, "test")
        # 0 = unlimited: the same XML parses.
        with unittest.mock.patch.dict(
                os.environ, {"NM_DOCUMENTS_MAX_XML_ELEMENTS": "0"}):
            self.assertIsNotNone(parse_xml_bounded(xml, "test"))

    def test_package_cap_enforced_live(self) -> None:
        from nomorals.documents import DocumentError
        from nomorals.documents.word.ooxml import read_package

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("word/document.xml", "<w:document/>")
        data = buf.getvalue()
        with unittest.mock.patch.dict(
                os.environ, {"NM_DOCUMENTS_MAX_PACKAGE_BYTES": "10"}):
            with self.assertRaises(DocumentError):
                read_package(data)
        with unittest.mock.patch.dict(
                os.environ, {"NM_DOCUMENTS_MAX_PACKAGE_BYTES": "0"}):
            self.assertIsNotNone(read_package(data))

    def test_deep_json_no_longer_silently_truncated(self) -> None:
        from nomorals.documents.parsers import parse_bytes

        nested: dict = {"leaf": "deep"}
        for _ in range(9):
            nested = {"next": nested}
        doc = parse_bytes(json.dumps(nested).encode(), filename="x.json")
        text = "\n".join(s.text for s in doc.sections)
        self.assertIn("deep", text)
        self.assertNotIn("nested too deep", text)
        # Opting back into the old cap restores the marker.
        with unittest.mock.patch.dict(
                os.environ, {"NM_DOCUMENTS_JSON_MAX_DEPTH": "6"}):
            doc = parse_bytes(json.dumps(nested).encode(),
                              filename="x.json")
            text = "\n".join(s.text for s in doc.sections)
            self.assertIn("nested too deep", text)


class TestDocumentVersions(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.home = pathlib.Path(self._tmp.name) / "home"
        self.store = open_version_store(self.home)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_snapshot_list_restore_roundtrip(self) -> None:
        v1 = self.store.snapshot(b"Hello world. Version one.",
                                 source="memo.txt", label="draft",
                                 filename="memo.txt")
        v2 = self.store.snapshot(b"Hello world. Version two, revised.",
                                 source="memo.txt", label="final",
                                 filename="memo.txt")
        listed = self.store.list("memo.txt")
        self.assertEqual([v1.id, v2.id], [v.id for v in listed])
        self.assertEqual(b"Hello world. Version one.",
                         self.store.restore("memo.txt", v1.id))
        self.assertEqual("draft", self.store.get("memo.txt", v1.id).label)
        self.assertEqual(v1.sha256,
                         self.store.get("memo.txt", v1.id).sha256)

    def test_diff_between_versions(self) -> None:
        v1 = self.store.snapshot(b"Hello world. Version one.",
                                 source="memo.txt", filename="memo.txt")
        v2 = self.store.snapshot(b"Hello world. Version two, revised.",
                                 source="memo.txt", filename="memo.txt")
        comparison = self.store.diff("memo.txt", v1.id, v2.id)
        self.assertTrue(comparison.text_changed)

    def test_prune_keep_all_by_default(self) -> None:
        for i in range(3):
            self.store.snapshot(f"version {i}".encode(), source="m.txt",
                                filename="m.txt")
        self.assertEqual(0, self.store.prune("m.txt"))
        self.assertEqual(3, len(self.store.list("m.txt")))
        self.assertEqual(2, self.store.prune("m.txt", keep=1))
        self.assertEqual(1, len(self.store.list("m.txt")))

    def test_snapshot_document_object(self) -> None:
        doc = Document(format="text", title="T", sections=[
            Section(level=1, heading="H", text="body text")])
        version = self.store.snapshot(doc, source="note", label="first")
        self.assertEqual("T", version.title)
        restored = self.store.get("note", version.id)
        self.assertIsNotNone(restored.document)
        assert restored.document is not None
        self.assertEqual("body text",
                         restored.document.sections[0].text)

    def test_unknown_version_is_honest_error(self) -> None:
        from nomorals.documents import DocumentError

        with self.assertRaises(DocumentError):
            self.store.get("nope.txt", "v1-deadbeef")

    def test_format_reply(self) -> None:
        self.store.snapshot(b"one", source="m.txt", filename="m.txt")
        reply = versions_mod.format_versions_reply(
            "m.txt", self.store.list("m.txt"))
        self.assertIn("1 version(s)", reply)


class TestCitationVerification(unittest.TestCase):
    def test_clean_paper_scores_100(self) -> None:
        report = verify_citations(_paper())
        self.assertTrue(report.ok)
        self.assertEqual(100, report.score)
        self.assertEqual([], report.unmatched_citations)
        self.assertEqual([], report.uncited_entries)

    def test_unmatched_and_uncited(self) -> None:
        doc = Document(format="text", title="Paper", sections=[
            Section(level=1, heading="Intro",
                    text="See [1] and [9]; also Jones (2019)."),
            Section(level=1, heading="References",
                    text="[1] Doe, J. A study.\n"
                         "[2] Smith, J. (2020). Never cited."),
        ])
        report = verify_citations(doc)
        self.assertFalse(report.ok)
        self.assertEqual({"9", "jones2019"},
                         {c.key for c in report.unmatched_citations})
        self.assertEqual(["2"], [e.key for e in report.uncited_entries])
        self.assertIn("[9]", format_citation_reply(report))

    def test_numbered_entry_answers_to_author_year_too(self) -> None:
        report = verify_citations(_paper())
        self.assertEqual([], report.unmatched_citations)

    def test_no_bibliography_is_honest_failure(self) -> None:
        doc = Document(format="text", title="Paper", sections=[
            Section(level=1, heading="Intro", text="See [1].")])
        report = verify_citations(doc)
        self.assertFalse(report.ok)
        self.assertIn("no References", report.error)
        self.assertEqual(0, report.score)

    def test_malformed_doi_and_url(self) -> None:
        doc = Document(format="text", title="Paper", sections=[
            Section(level=1, heading="Intro", text="See [1]."),
            Section(level=1, heading="References",
                    text="[1] Doe, J. A study. doi:10.12/x. "
                         "https://exa mple.com/paper"),
        ])
        report = verify_citations(doc)
        self.assertFalse(report.ok)
        self.assertEqual(["10.12/x"], report.malformed_dois)

    def test_footnote_style(self) -> None:
        # Slice 45: footnote definitions are keyed entries now — the
        # slice-12 version of this test pinned the gap (the reference
        # was unmatched because its definition had no key). A
        # definition under a References heading resolves exactly like
        # one at the end of the document.
        doc = Document(format="text", title="Paper", sections=[
            Section(level=1, heading="Intro",
                    text="A claim[^note] needs a source."),
            Section(level=1, heading="References",
                    text="[^note]: Doe, J. A study."),
        ])
        report = verify_citations(doc)
        self.assertTrue(report.ok)
        self.assertEqual(100, report.score)
        self.assertEqual([], report.unmatched_citations)
        self.assertEqual([], report.uncited_entries)
        self.assertEqual(["note"], [e.key for e in report.entries])

    def test_footnote_definition_resolves_both_ways(self) -> None:
        # Forward: each reference resolves to its definition, and the
        # definition's own ``[^key]`` line is not itself a citation.
        doc = Document(format="text", title="Paper", sections=[
            Section(level=1, heading="Intro",
                    text="A claim[^note] needs a source. "
                         "Another claim[^1] too."),
            Section(level=1, heading="Notes",
                    text="[^note]: Doe, J. A study of things.\n"
                         "[^1]: Smith, J. (2020). Another study."),
        ])
        report = verify_citations(doc)
        self.assertTrue(report.ok)
        self.assertEqual(100, report.score)
        self.assertEqual({"note", "1"},
                         {c.key for c in report.citations})
        self.assertEqual({"note", "1"},
                         {e.key for e in report.entries})
        self.assertEqual(2, len(report.citations))
        # Back: a definition nothing cites is reported uncited, and a
        # reference with no definition is reported unmatched.
        orphan = Document(format="text", title="Paper", sections=[
            Section(level=1, heading="Intro",
                    text="A claim[^note] needs a source."),
            Section(level=1, heading="Notes",
                    text="[^note]: Doe, J. A study.\n"
                         "[^orphan]: Roe, J. Never cited."),
        ])
        orphan_report = verify_citations(orphan)
        self.assertFalse(orphan_report.ok)
        self.assertEqual(["orphan"],
                         [e.key for e in orphan_report.uncited_entries])
        self.assertEqual([], orphan_report.unmatched_citations)
        dangling = Document(format="text", title="Paper", sections=[
            Section(level=1, heading="Intro",
                    text="A claim[^ghost] has no definition."),
            Section(level=1, heading="Notes",
                    text="[^note]: Doe, J. A study."),
        ])
        dangling_report = verify_citations(dangling)
        self.assertFalse(dangling_report.ok)
        self.assertEqual(["ghost"],
                         [c.key
                          for c in dangling_report.unmatched_citations])
        # Keys match case-insensitively, both directions.
        mixed = Document(format="text", title="Paper", sections=[
            Section(level=1, heading="Intro",
                    text="A claim[^Note] needs a source."),
            Section(level=1, heading="Notes",
                    text="[^NOTE]: Doe, J. A study."),
        ])
        self.assertTrue(verify_citations(mixed).ok)

    def test_footnote_only_document_has_a_bibliography(self) -> None:
        # No References section at all: the footnote definitions ARE
        # the bibliography, so verification proceeds instead of
        # failing with "no References".
        doc = Document(format="text", title="Paper", sections=[
            Section(level=1, heading="Intro",
                    text="A claim[^note] needs a source."),
            Section(level=1, heading="Notes",
                    text="[^note]: Doe, J. A study."),
        ])
        report = verify_citations(doc)
        self.assertTrue(report.ok)
        self.assertEqual("", report.error)

    def test_narrative_author_year_false_positives_dropped(self) -> None:
        # Bare ``Name (Year)`` in ordinary prose is not a citation:
        # a mission date, a retirement year, a product release, an
        # event year.
        doc = Document(format="text", title="Prose", sections=[
            Section(level=1, heading="Body",
                    text="The Mars (2020) mission was a triumph. "
                         "Smith (2020) retired after forty years. "
                         "Windows (2020) shipped in May. "
                         "Apollo (2020) landed its crew safely."),
            Section(level=1, heading="References",
                    text="[1] Doe, J. A real study."),
        ])
        report = verify_citations(doc)
        self.assertEqual([], report.citations)
        self.assertEqual([], report.unmatched_citations)
        self.assertEqual(["1"], [e.key for e in report.uncited_entries])

    def test_narrative_true_citations_still_detect(self) -> None:
        # The same shape IS a citation when it resolves to the
        # bibliography, sits in citation context, or shares its
        # sentence with another citation; the parenthetical form is
        # unaffected by the narrowing.
        doc = Document(format="text", title="Paper", sections=[
            Section(level=1, heading="Intro",
                    text="As shown by Smith (2020), things work. "
                         "Smith (2020) argues the method is sound. "
                         "According to Jones (2019), it also holds. "
                         "See [1] and Doe (2018). Later (Brown, 2017) "
                         "agrees."),
            Section(level=1, heading="References",
                    text="[1] Doe, J. A study.\n"
                         "[2] Smith, J. (2020). Another study.\n"
                         "[3] Jones, J. (2019). Yet another.\n"
                         "[4] Doe, J. (2018). A fourth.\n"
                         "[5] Brown, J. (2017). A fifth."),
        ])
        report = verify_citations(doc)
        self.assertTrue(report.ok)
        self.assertEqual({"1", "smith2020", "jones2019", "doe2018",
                          "brown2017"},
                         {c.key for c in report.citations})

    def test_expose_entry_point(self) -> None:
        report = verify_document_citations(_paper())
        self.assertTrue(report.ok)
        caps = document_capabilities()
        self.assertIn("citations", caps)
        self.assertIn("versions", caps)
        self.assertIn("contract_review", caps)


class TestContractBridge(unittest.TestCase):
    LEASE = ("This tenancy agreement: the tenant shall pay rent monthly. "
             "The landlord may increase rent with notice. This agreement "
             "renews automatically.")

    def test_bridge_uses_real_legal_playbook(self) -> None:
        self.assertTrue(contract_review_available())
        review = review_document_contract(self.LEASE.encode(),
                                          filename="lease.txt")
        self.assertEqual("tenancy", review.contract_type)
        self.assertGreater(len(review.findings), 0)
        self.assertIn("B", review.grade)
        rendered = format_contract_reply(review, style="compact",
                                         title="lease.txt")
        self.assertIn("lease.txt", rendered)
        self.assertIn("Grade", rendered)

    def test_bridge_diff_uses_legal_compare(self) -> None:
        # Amending the lease changes the findings: the diff reports
        # scores/grades both ways plus new/resolved/carried lists.
        # (Adding clauses can *lower* the score — a new clause can
        # trip a new rule — so the test asserts the diff is real, not
        # that the new version scores higher.)
        fixed = (self.LEASE + " The landlord must repair the property "
                 "within 14 days of notice. This agreement is governed "
                 "by the laws of England.")
        diff = diff_document_contract(self.LEASE.encode(), fixed.encode())
        self.assertEqual(81, diff.old_score)
        self.assertIsInstance(diff.new_score, int)
        self.assertNotEqual(diff.old_grade, "")
        self.assertNotEqual(diff.new_grade, "")
        self.assertIsInstance(diff.new_findings, list)
        self.assertIsInstance(diff.resolved_findings, list)
        self.assertIsInstance(diff.carried_findings, list)
        self.assertIn("→", diff.summary())

    def test_no_rules_live_in_documents(self) -> None:
        # No rule, playbook table, or grade lives in documents/: the
        # bridge only parses and delegates to legal.review_contract.
        contracts_path = DOCS_DIR / "contracts.py"
        body = contracts_path.read_text()
        for forbidden in ("_PLAYBOOKS", "class Rule", "def _t_", "def _e_",
                          "def _f_", "def _u_", "_grade(", "extract_clauses"):
            self.assertNotIn(forbidden, body)
        self.assertIn("from ..legal.contracts import review_contract",
                      body)


class TestExposeAndCli(unittest.TestCase):
    def test_convert_file_one_call(self) -> None:
        out = convert_file(b"# Title\n\nHello.", "markdown",
                           filename="note.md")
        self.assertIn("Hello", out)
        self.assertIn("Title", out)

    def test_cli_versions_citations_contract(self) -> None:
        from nomorals.cmdline.commands.doc import _cmd_doc

        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(tmp, "home")
            memo = os.path.join(tmp, "memo.txt")
            pathlib.Path(memo).write_text("Hello world. Version one.")
            base = dict(json=False, out="", label="", keep=0, home=home,
                        type="auto", style="full", to="", dir="",
                        limit=10, sentences=5, lang="eng", dpi=200,
                        ranges="", pages="", order="", degrees=0, box="",
                        text="", position="bottom-center", password="",
                        level="1b", rect="")
            args = SimpleNamespace(task=["versions", "snapshot", memo],
                                   **base)
            self.assertEqual(0, _cmd_doc(args, None))
            args = SimpleNamespace(task=["versions", "list", memo], **base)
            self.assertEqual(0, _cmd_doc(args, None))
            args = SimpleNamespace(task=["citations", memo], **base)
            self.assertEqual(1, _cmd_doc(args, None))  # no bibliography
            lease = os.path.join(tmp, "lease.txt")
            pathlib.Path(lease).write_text(TestContractBridge.LEASE)
            args = SimpleNamespace(task=["contract", lease], **base)
            self.assertEqual(0, _cmd_doc(args, None))


class TestDocumentsTool(unittest.TestCase):
    def _tool(self) -> Any:
        from nomorals.tools.documents import register
        from nomorals.tools.registry import ToolRegistry

        registry = ToolRegistry()
        register(registry)
        spec = registry.get("documents")
        self.assertIsNotNone(spec)
        assert spec is not None
        return spec.fn

    def test_tool_read_convert_citations_contract_versions(self) -> None:
        tool = self._tool()
        with tempfile.TemporaryDirectory() as tmp:
            memo = os.path.join(tmp, "memo.txt")
            pathlib.Path(memo).write_text("Hello world. Version one.")
            read = tool(action="read", source=memo)
            self.assertIn("Hello world", read["text"])
            converted = tool(action="convert", source=memo, target="text")
            self.assertIn("Hello world", converted["text"])
            cited = tool(action="citations", source=memo)
            self.assertFalse(cited["ok"])
            lease = os.path.join(tmp, "lease.txt")
            pathlib.Path(lease).write_text(TestContractBridge.LEASE)
            review = tool(action="contract", source=lease)
            self.assertEqual("tenancy", review["contract_type"])
            snap = tool(action="versions", subaction="snapshot",
                        source=memo, label="draft", home=tmp)
            self.assertTrue(snap["id"].startswith("v1-"))
            listed = tool(action="versions", subaction="list",
                          source=str(pathlib.Path(memo).resolve()),
                          home=tmp)
            self.assertEqual(1, len(listed["versions"]))

    def test_tool_read_full_text_by_default_knob_restores_cap(self) -> None:
        tool = self._tool()
        with tempfile.TemporaryDirectory() as tmp:
            memo = os.path.join(tmp, "long.txt")
            body = ("word " * 2000).strip()  # ~9,999 chars
            pathlib.Path(memo).write_text(body)
            read = tool(action="read", source=memo)
            self.assertEqual(read["chars"], len(read["text"]))
            self.assertGreater(len(read["text"]), 4000)
            self.assertFalse(read["truncated"])
            # Opting back into the old 4,000 cut restores it, and the
            # reply says so.
            with unittest.mock.patch.dict(
                    os.environ, {"NM_DOCUMENTS_READ_MAX_CHARS": "4000"}):
                capped = tool(action="read", source=memo)
                self.assertEqual(4000, len(capped["text"]))
                self.assertTrue(capped["truncated"])
                self.assertEqual(read["chars"], capped["chars"])

    def test_tool_unknown_action_is_honest(self) -> None:
        tool = self._tool()
        with self.assertRaises(ValueError):
            tool(action="teleport")


class TestDocumentsStandingGuards(unittest.TestCase):
    def test_no_real_stubs_in_package(self) -> None:
        """AST scan: no pass-only / ellipsis-only function bodies and no
        raise NotImplementedError anywhere in nomorals/documents/.

        (The census '21 stub hits' were the word 'placeholder' in the
        PPTX domain, a TODO-matching regex in requirements.py, and a
        docstring — none of them stubs.)
        """
        bad: list[str] = []
        for path in sorted(DOCS_DIR.rglob("*.py")):
            tree = ast.parse(path.read_text(errors="replace"))
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    body = node.body
                    if len(body) == 1 and isinstance(body[0], ast.Pass):
                        bad.append(f"{path}:{node.lineno} pass-only "
                                   f"{node.name}")
                    elif (len(body) == 1
                            and isinstance(body[0], ast.Expr)
                            and isinstance(body[0].value, ast.Constant)
                            and body[0].value.value is Ellipsis):
                        bad.append(f"{path}:{node.lineno} ellipsis "
                                   f"{node.name}")
                if isinstance(node, ast.Raise) and isinstance(
                        node.exc, ast.Call) and isinstance(
                        node.exc.func, ast.Name) and node.exc.func.id == (
                        "NotImplementedError"):
                    bad.append(f"{path}:{node.lineno} NotImplementedError")
        self.assertEqual([], bad)

    def test_no_unregistered_cap_constant(self) -> None:
        """Every MAX_*/_*_CAP-style constant in the package is either a
        file-format constant or a documented-default alias whose live
        value comes from documents/limits.py."""
        import re

        import nomorals.documents.limits  # noqa: F401 - populates registry

        keys = {spec.env_key for spec in registered_caps()
                if spec.area == "documents"}
        self.assertTrue(keys)
        pattern = re.compile(
            r"^(MAX_[A-Z_]+|_MAX_[A-Z_]+|_DEFAULT_MAX_[A-Z_]+)\s*=")
        allowed_files = {
            "word/ooxml.py",  # MAX_* kept as documented defaults
            "indd/model.py",  # MAX_ITEM/GROUP_DEPTH documented defaults
            "ocr.py",  # _DEFAULT_MAX_PAGES documented default
        }
        offenders: list[str] = []
        for path in sorted(DOCS_DIR.rglob("*.py")):
            if path.name == "limits.py":
                continue
            rel = str(path.relative_to(DOCS_DIR))
            if rel in allowed_files:
                continue
            for lineno, line in enumerate(
                    path.read_text(errors="replace").splitlines(), 1):
                match = pattern.match(line.strip())
                if not match:
                    continue
                name = match.group(1)
                if name in ("SEGMENT_MAX",):  # file-format constant
                    continue
                if rel == "sheets/fuzz.py" and name in (
                        "_MAX_ROW", "_MAX_COL"):
                    # Fuzz-grid dimensions (random test-data bounds),
                    # not a user-facing cap.
                    continue
                offenders.append(f"{rel}:{lineno}:{name}")
        self.assertEqual([], offenders)


if __name__ == "__main__":
    unittest.main()
