"""Docs budget gate (wave 62 compaction).

Owner asked what all the markdown was for: docs/ held 536 top-level
.md files (6.8 MB) plus 43.9 MB of benchmark videos, almost all of
it per-wave / caps-sweep / census / audit reports whose content is
preserved in git history. Those were deleted; the 111 living docs
(department, architecture, runbook, deploy, and code/test-pinned
contracts) stayed.

This gate keeps it that way: report-class filenames may not return,
docs/ stays within a count/byte budget sized to the living docs
with headroom, and benchmark media may not be committed under
docs/ again. A new living doc is welcome inside the budget; a new
wave report belongs in the commit message / git history, and any
contract a report establishes must be folded into the living doc
that owns it (as the probe contracts were folded into
docs/LIVE_PROOF_CAMPAIGN.md).
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DOCS = REPO / "docs"

# Living docs after compaction: 111 files, ~1.05 MB. Budgets carry
# roughly 20-30% headroom so genuine department docs can land
# without a budget edit, while a report dump cannot.
MAX_DOC_MD_FILES = 130
MAX_DOC_MD_BYTES = 1_350_000
MAX_DOCS_TOTAL_BYTES = 1_750_000

#: Report-class filenames: per-wave, caps-sweep/slice, duplicate
#: census, dated audit/sweep/mining reports. Living censuses that
#: code/tests pin (SYSTEM_MESSAGE_CENSUS, PROFILE_RUNTIME_CENSUS)
#: and standing-law audits (NO_MORAL_GATES_AUDIT,
#: EXACTLY_ONCE_AUDIT) are deliberately not matched.
REPORT_NAME = re.compile(
    r"^(?:WAVE\d+_|CAPS_SWEEP|DUPLICATE_CENSUS|audit-)"
    r"|_SWEEP\.md$"
    r"|-\d{4}-\d{2}-\d{2}\.md$"
    r"|SLICE\d+\.md$"
    r"|_mining(?:_results)?\.md$",
    re.IGNORECASE,
)

#: Benchmark media / binaries never belong in docs/ again.
MEDIA_SUFFIXES = {".mp4", ".mov", ".mkv", ".webm", ".avi",
                  ".png", ".jpg", ".jpeg", ".gif"}

#: Living docs other code/tests pin by path; deleting one must be
#: a deliberate, same-change update to its pinners.
PINNED_DOCS = (
    "SUITE_RUNTIME.md",
    "DEPENDENCIES.md",
    "LIVE_PROOF_CAMPAIGN.md",
    "SYSTEM_MESSAGE_CENSUS.md",
    "PROFILE_RUNTIME_CENSUS.md",
    "COMMUNITY_TRUTH_MATRIX.md",
    "PERSONAL_BOT_COMMANDS.md",
    "PLUGINS_SKILLS.md",
)


class TestDocsBudget(unittest.TestCase):
    def test_no_report_class_docs(self):
        offenders = sorted(
            p.name for p in DOCS.glob("*.md")
            if REPORT_NAME.search(p.name))
        self.assertEqual(
            offenders, [],
            "report-class docs belong in git history, not docs/: "
            + ", ".join(offenders))

    def test_docs_md_count_and_bytes_within_budget(self):
        md = sorted(DOCS.glob("*.md"))
        total = sum(p.stat().st_size for p in md)
        self.assertLessEqual(
            len(md), MAX_DOC_MD_FILES,
            f"docs/*.md count {len(md)} exceeds budget "
            f"{MAX_DOC_MD_FILES}; fold into a living doc or "
            "raise the budget deliberately")
        self.assertLessEqual(
            total, MAX_DOC_MD_BYTES,
            f"docs/*.md bytes {total:,} exceeds budget "
            f"{MAX_DOC_MD_BYTES:,}")

    def test_docs_total_bytes_and_no_media(self):
        files = [p for p in DOCS.rglob("*") if p.is_file()]
        total = sum(p.stat().st_size for p in files)
        self.assertLessEqual(
            total, MAX_DOCS_TOTAL_BYTES,
            f"docs/ total {total:,} bytes exceeds budget "
            f"{MAX_DOCS_TOTAL_BYTES:,}")
        media = sorted(
            str(p.relative_to(REPO)) for p in files
            if p.suffix.lower() in MEDIA_SUFFIXES)
        self.assertEqual(
            media, [],
            "benchmark media does not belong in docs/: "
            + ", ".join(media))

    def test_pinned_living_docs_exist(self):
        missing = [name for name in PINNED_DOCS
                   if not (DOCS / name).is_file()]
        self.assertEqual(missing, [],
                         f"pinned living docs missing: {missing}")


if __name__ == "__main__":
    unittest.main()
