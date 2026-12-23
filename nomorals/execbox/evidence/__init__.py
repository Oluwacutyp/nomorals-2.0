"""Evidence department of execbox: journal, reports, cache.

The corporation around execution: :class:`RunJournal` durable
run history with replay specs and per-language truth, test-report
parsers (pytest / unittest / JUnit / go / cargo / coverage) that
turn suite output into structured green/red verdicts (unparseable
is unverified, never green), and the content-addressed
:class:`ArtifactCache` compile cache (LRU + TTL + hit-rate
metrics, fail-open to a miss).  Outcomes record into department
learning; health/QA/standalone proof in
``nomorals.execbox.department`` cover this package.
"""

from .cache import CACHE_SCHEMA, ArtifactCache, cache_key
from .journal import (
    JOURNAL_SCHEMA,
    RunJournal,
    aggregate_runs,
    code_hash,
    replay_spec,
)
from .reports import (
    TestReport,
    merge_reports,
    parse_cargo,
    parse_coverage,
    parse_go,
    parse_junit_xml,
    parse_output,
    parse_pytest,
    parse_unittest,
)

__all__ = [
    "CACHE_SCHEMA",
    "JOURNAL_SCHEMA",
    "ArtifactCache",
    "RunJournal",
    "TestReport",
    "aggregate_runs",
    "cache_key",
    "code_hash",
    "merge_reports",
    "parse_cargo",
    "parse_coverage",
    "parse_go",
    "parse_junit_xml",
    "parse_output",
    "parse_pytest",
    "parse_unittest",
    "replay_spec",
]
