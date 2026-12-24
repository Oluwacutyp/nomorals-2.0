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

Wave 63 compaction applied the same rule to the repo root: 98
root ``*MINING*.md`` research notes (1,133,746 bytes of 109 root
.md files / 1,272,693 bytes) were deleted, their distilled facts
already inline in the citing code, full text preserved in git
history and indexed in docs/MINING_INDEX.md with per-file
recovery commands. The 11 living root docs stayed. This gate now
also bans root mining files outright and budgets root markdown,
so research notes land in the living department doc instead.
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

# Living root docs after wave 63 compaction: 11 files, 138,947
# bytes. Same headroom logic as docs/ above.
MAX_ROOT_MD_FILES = 16
MAX_ROOT_MD_BYTES = 200_000

#: Root mining notes are banned outright (wave 63): the 98 deleted
#: notes are indexed in docs/MINING_INDEX.md and recoverable from
#: git history; new research folds into the living department doc.
ROOT_MINING_NAME = re.compile(r"MINING.*\.md$", re.IGNORECASE)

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
    "MINING_INDEX.md",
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

    def test_no_root_mining_and_root_md_within_budget(self):
        md = sorted(REPO.glob("*.md"))
        offenders = [p.name for p in md
                     if ROOT_MINING_NAME.search(p.name)]
        self.assertEqual(
            offenders, [],
            "root mining notes belong in git history, indexed in "
            "docs/MINING_INDEX.md: " + ", ".join(offenders))
        total = sum(p.stat().st_size for p in md)
        self.assertLessEqual(
            len(md), MAX_ROOT_MD_FILES,
            f"root *.md count {len(md)} exceeds budget "
            f"{MAX_ROOT_MD_FILES}; fold into a living doc or "
            "raise the budget deliberately")
        self.assertLessEqual(
            total, MAX_ROOT_MD_BYTES,
            f"root *.md bytes {total:,} exceeds budget "
            f"{MAX_ROOT_MD_BYTES:,}")

    def test_pinned_living_docs_exist(self):
        missing = [name for name in PINNED_DOCS
                   if not (DOCS / name).is_file()]
        self.assertEqual(missing, [],
                         f"pinned living docs missing: {missing}")


if __name__ == "__main__":
    unittest.main()
