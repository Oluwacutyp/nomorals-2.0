"""Tests for the TEN_PACKAGES expose layer (build-map recovery task).

Invariants under test:

* Expose wrappers delegate to the real modules or report honestly
  unavailable — they never fake a result.
* ROADMAP.md numbers match live counts (package count at least).
* BUILD_MAP.md either cites sources (file:line) or honestly says the
  full map is not recoverable.

All offline. No network, no real devices, no real money, no HA.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ROADMAP = ROOT / "ROADMAP.md"
BUILD_MAP = ROOT / "BUILD_MAP.md"


# ── helpers ─────────────────────────────────────────────────────────────────


def live_package_count() -> int:
    """Sub-packages under nomorals/ (dirs, excluding __pycache__)."""
    nomorals = ROOT / "nomorals"
    return sum(
        1 for p in nomorals.iterdir()
        if p.is_dir() and p.name != "__pycache__"
    )


# ── integrations/expose ─────────────────────────────────────────────────────


class TestIntegrationsExpose:
    def test_email_backends_honest(self):
        from nomorals.integrations.expose import describe_email_backends

        # M-20 (audit fix 2026-12-09, commit 73e1daf): unimplemented
        # backends are NOT advertised by default. The advertised set
        # is exactly the two backends _detect_backend can return
        # (email_integration.py:353 — "gmail_api" or "imap"); the
        # "browser" backend was named in an older docstring but no
        # code path ever returned it, and nothing replaced it — there
        # is no browser webmail implementation anywhere in the repo
        # (no _browser/_webmail code in email_integration.py, no
        # caller of describe_email_backends depends on the row).
        # The old version of this test indexed by_name["browser"] on
        # the default call, which KeyError'd after M-20; the row still
        # exists behind the explicit opt-in, marked unavailable, and
        # that honesty is what this test pins now.
        by_name = {b["name"]: b for b in describe_email_backends()}
        assert list(by_name) == ["gmail_api", "imap"]
        assert by_name["gmail_api"]["available"] is True
        assert by_name["imap"]["available"] is True
        opt_in = {b["name"]: b
                  for b in describe_email_backends(include_unimplemented=True)}
        assert opt_in["browser"]["available"] is False
        assert "no code path returns it" in opt_in["browser"]["note"]

    def test_calendar_backends_honest(self):
        from nomorals.integrations.expose import describe_calendar_backends

        # M-20 (audit fix 2026-12-09, commit 73e1daf): same as email
        # above. The advertised set is exactly "google_api" — the
        # only backend _detect_backend returns (calendar_integration.py
        # :514, "google_api" or "none"); every public method raises
        # unless the backend is "google_api". CalDAV and the browser
        # fallback were advertised in the module docstring only and
        # never implemented — no caldav import or implementation
        # exists anywhere in the repo, and nothing replaced them.
        # The old version of this test indexed by_name["caldav"] on
        # the default call, which KeyError'd after M-20; the rows
        # still exist behind the explicit opt-in, marked unavailable.
        by_name = {b["name"]: b for b in describe_calendar_backends()}
        assert list(by_name) == ["google_api"]
        assert by_name["google_api"]["available"] is True
        opt_in = {b["name"]: b for b in
                  describe_calendar_backends(include_unimplemented=True)}
        assert opt_in["caldav"]["available"] is False
        assert opt_in["browser"]["available"] is False

    def test_diff_snapshots_pure(self):
        from nomorals.integrations.expose import diff_snapshots

        out = diff_snapshots(
            {"light.kitchen": "off", "lock.front": "locked", "sensor.temp": "21"},
            {"light.kitchen": "on", "lock.front": "locked", "switch.coffee": "on"},
        )
        assert out["added"] == ["switch.coffee"]
        assert out["removed"] == ["sensor.temp"]
        assert out["changed"] == {
            "light.kitchen": {"before": "off", "after": "on"}}
        assert out["unchanged"] == ["lock.front"]

    def test_steal_score_matches_engine_formula(self):
        from nomorals.integrations.expose import steal_score_from_history

        # 30-day history, median 100_000; current 80_000; trust 0.8;
        # cross-site best 85_000.
        got = steal_score_from_history(
            [100_000, 100_000, 100_000, 100_000], 80_000,
            trust=0.8, cross_site_best=85_000)
        assert got is not None
        assert got["median_30d"] == 100_000
        assert got["savings_vs_median"] == pytest.approx(20.0)
        assert got["savings_vs_cross_site"] == pytest.approx(
            (85_000 - 80_000) / 85_000 * 100)
        # Engine formula: median*0.5 + cross*0.3 + trust*20.
        assert got["steal_score"] == pytest.approx(
            20.0 * 0.5 + got["savings_vs_cross_site"] * 0.3 + 0.8 * 20)

    def test_steal_score_none_on_empty_history(self):
        from nomorals.integrations.expose import steal_score_from_history

        assert steal_score_from_history([], 80_000) is None
        assert steal_score_from_history([0, 0], 80_000) is None

    def test_parse_automation_never_executes(self):
        from nomorals.integrations.expose import parse_automation

        devices = [
            {"entity_id": "light.kitchen", "name": "kitchen lights"},
            {"entity_id": "switch.coffee_maker", "name": "coffee"},
        ]
        desc = parse_automation(
            "every morning at 7, kitchen lights + coffee", devices=devices)
        assert desc["starter"].kind == "time"
        assert desc["starter"].at == "07:00"
        assert [a.entity_id for a in desc["actions"]] == [
            "light.kitchen", "switch.coffee_maker"]
        assert desc["requires_confirmation"] is True
        assert desc["confirmed"] is False
        assert desc["ha_automation"] is None
        assert desc["errors"] == []

    def test_parse_automation_unresolved_is_honest(self):
        from nomorals.integrations.expose import parse_automation

        desc = parse_automation("every morning at 7, kitchen lights + coffee")
        assert desc["unresolved"] == ["kitchen lights", "coffee"]
        assert any(e["code"] == "unknown_device" for e in desc["errors"])
        assert desc["confirmed"] is False

    def test_confirm_then_activate_gating(self):
        from nomorals.integrations import expose

        devices = [
            {"entity_id": "light.kitchen", "name": "kitchen lights"},
            {"entity_id": "switch.coffee_maker", "name": "coffee"},
        ]
        desc = expose.parse_automation(
            "every morning at 7, kitchen lights + coffee", devices=devices)
        confirmed = expose.confirm_automation(desc)
        assert confirmed["confirmed"] is True
        assert confirmed["activated"] is False
        assert confirmed["ha_automation_id"] == ""
        assert confirmed["ha_automation"]["trigger"] == {
            "platform": "time", "at": "07:00:00"}

        # Unconfirmed descriptors can never reach activation.
        with pytest.raises(RuntimeError, match="unconfirmed"):
            asyncio.run(expose.activate_automation(desc, integration=None))

    def test_confirm_refuses_invalid_draft(self):
        from nomorals.integrations import expose
        from nomorals.integrations.routines import RoutineBuildError

        desc = expose.parse_automation(
            "every morning at 7, kitchen lights + coffee")
        with pytest.raises(RoutineBuildError):
            expose.confirm_automation(desc)

    def test_what_changed_since_delegates(self):
        from nomorals.integrations import expose

        twin = expose.make_home_twin(":memory:")
        try:
            twin.ingest("light.kitchen", "on", ts=1_700_000_000.0)
            twin.ingest("light.kitchen", "off", ts=1_700_000_600.0)
            text = expose.what_changed_since(twin, 1_700_000_000.0)
            assert "kitchen" in text
            assert expose.what_changed_since(twin, 1_800_000_000.0) == (
                "nothing changed since then.")
        finally:
            twin.close()


# ── documents/expose ────────────────────────────────────────────────────────


#: The curated document-format set the expose layer advertises. The
#: production registry derives live from ``parsers._EXTENSIONS``, so the
#: pins below assert RELATIONSHIPS against this set (registry == curated
#: set; the capability card's count == the registry's size) instead of a
#: frozen integer — growth means adding the new format HERE, in the open.
EXPECTED_FORMATS = frozenset({
    "epub", "odt", "ods", "pdf", "docx", "xlsx", "pptx", "rtf", "json",
    "xml", "csv", "tsv", "txt", "html", "markdown", "xls",
})


class TestDocumentsExpose:
    def test_formats_exactly_the_curated_set_including_epub_odt_ods(self):
        from nomorals.documents.expose import SUPPORTED_FORMATS, list_formats

        # Any addition to or removal from the live registry fails here
        # with the drifting format named by the set diff.
        assert set(SUPPORTED_FORMATS) == EXPECTED_FORMATS
        listed = list_formats()
        assert {f["format"] for f in listed} == set(SUPPORTED_FORMATS)
        assert len(listed) == len(SUPPORTED_FORMATS)
        assert all(f["stdlib_only"] for f in listed)

    def test_read_and_convert_markdown_round_trip(self):
        from nomorals.documents.expose import (
            convert_document, read_document)

        doc = read_document(data=b"# Hello\n\nSome text.\n", filename="x.md")
        assert doc.sections
        md = convert_document(doc, "markdown")
        assert "# Hello" in md
        assert "Some text." in md

    def test_read_document_requires_exactly_one_source(self):
        from nomorals.documents.expose import read_document

        with pytest.raises(ValueError):
            read_document()
        with pytest.raises(ValueError):
            read_document(path="x.md", data=b"hi")

    def test_convert_unknown_target_raises(self):
        from nomorals.documents.expose import convert_document, read_document

        doc = read_document(data=b"hello\n", filename="x.txt")
        with pytest.raises(ValueError, match="unknown convert target"):
            convert_document(doc, "carrier-pigeon")

    def test_convert_csv_needs_table(self):
        from nomorals.documents import DocumentError
        from nomorals.documents.expose import convert_document, read_document

        doc = read_document(data=b"hello\n", filename="x.txt")
        with pytest.raises(DocumentError):
            convert_document(doc, "csv")

    def test_document_capabilities_honest(self):
        from nomorals.documents.expose import SUPPORTED_FORMATS, document_capabilities

        caps = document_capabilities()
        assert caps["format_count"] == len(SUPPORTED_FORMATS)
        assert caps["parse_stdlib_only"] is True
        assert caps["parse_offline"] is True
        assert "python-docx" in caps["optional_deps"]["docx_output"]


# ── ROADMAP numbers verified live ───────────────────────────────────────────


class TestRoadmapNumbers:
    def test_package_count_matches_live(self):
        text = ROADMAP.read_text()
        m = re.search(r"(?m)^packages:\s*(\d+)\s*$", text)
        assert m, "ROADMAP must carry a 'packages: N' verified-count line"
        assert int(m.group(1)) == live_package_count()

    def test_schema_version_matches_migrations(self):
        from nomorals.storage.migrations import MIGRATIONS, latest_version

        text = ROADMAP.read_text()
        m = re.search(r"(?m)^schema version:\s*(\d+)\s*$", text)
        assert m, "ROADMAP must carry a 'schema version: N' line"
        assert int(m.group(1)) == latest_version() == len(MIGRATIONS)

    def test_table_count_matches_fresh_migration_census(self):
        # ROADMAP's pinned count is the FRESH-migration count (its
        # own "How counted" note): a long-lived data/nomorals.db
        # carries runtime-created tables beyond the migration set,
        # so comparing the pin to that live DB fails on any host
        # where Devon has actually run (128 pinned vs 129 live).
        # The census constants are proven against a real fresh
        # migration by test_audit_fix_docs.TestSchemaPin; here the
        # ROADMAP line is proven against the census, with no
        # live-DB skip.
        from tests.registry_census import (
            REAL_TABLE_CENSUS,
            TOTAL_TABLE_CENSUS,
        )

        text = ROADMAP.read_text()
        m = re.search(
            r"(?m)^tables:\s*(\d+) real \((\d+) total incl\. FTS shadow tables\)",
            text)
        assert m, "ROADMAP must carry a 'tables: N real (M total …)' line"
        assert int(m.group(1)) == REAL_TABLE_CENSUS
        assert int(m.group(2)) == TOTAL_TABLE_CENSUS

    def test_stale_v7_claim_is_gone(self):
        text = ROADMAP.read_text()
        assert "7 forward-only checksummed migrations to 52" not in text
        assert "schema v7" not in text.lower().replace(
            "stale v7/52 claim corrected", "")


# ── BUILD_MAP honesty ───────────────────────────────────────────────────────


class TestBuildMap:
    def test_six_numbers_cited(self):
        text = BUILD_MAP.read_text()
        for number, anchor in (
                ("#46", "nomorals/learn/tutor.py"),
                ("#53", "nomorals/health/coach.py"),
                ("#76", "tests/test_contracts.py"),
                ("#80", "nomorals/legal/regulatory.py"),
                ("#83", "nomorals/matching/__init__.py"),
                ("#87", "nomorals/health/challenges.py")):
            assert number in text, f"BUILD_MAP missing {number}"
            assert anchor in text, f"BUILD_MAP missing citation {anchor}"

    def test_honest_about_unrecoverable_full_map(self):
        text = BUILD_MAP.read_text()
        assert "NOT recoverable" in text
        assert "undefined" in text.lower()
        # No invented canonical plan: the file must say no plan doc exists.
        assert "no canonical plan document exists" in text.lower()
