"""Test-report department: structured verdicts from suite output.

Project-green criteria run pytest/unittest/npm/go/cargo/make and
read exit codes.  Exit codes say *whether*; this department says
*what*: parsers for pytest, unittest, JUnit XML, go test, cargo
test and coverage reports that turn raw output into one
structured verdict (passed/failed/errors/skipped, failing test
names, duration, coverage percent).  A report that cannot be
parsed is ``unverified`` — never silently green — and the raw
tail is kept for audit.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

__all__ = [
    "TestReport",
    "merge_reports",
    "parse_cargo",
    "parse_coverage",
    "parse_go",
    "parse_junit_xml",
    "parse_output",
    "parse_pytest",
    "parse_unittest",
]


def _record(action: str, success: bool, *, detail: str = "",
            status: Optional[str] = None) -> None:
    """Department-learning hook, fail-open, true labels."""
    try:
        from ..department import record_outcome

        record_outcome(action, success, detail=detail, status=status)
    except Exception:  # noqa: BLE001 — fail-open by contract
        pass


@dataclass
class TestReport:
    """One suite verdict: counts, failures, honest parse state."""

    framework: str
    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0
    duration_s: Optional[float] = None
    failures: list[str] = field(default_factory=list)
    coverage_percent: Optional[float] = None
    verified: bool = False
    detail: str = ""

    @property
    def total(self) -> int:
        """Total tests accounted for."""
        return self.passed + self.failed + self.errors + self.skipped

    @property
    def green(self) -> bool:
        """Verified green: parsed, tests ran, none failed/errored."""
        return (self.verified and self.total > 0
                and self.failed == 0 and self.errors == 0)

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable report."""
        return {"framework": self.framework, "passed": self.passed,
                "failed": self.failed, "errors": self.errors,
                "skipped": self.skipped, "total": self.total,
                "duration_s": self.duration_s,
                "failures": list(self.failures),
                "coverage_percent": self.coverage_percent,
                "verified": self.verified, "green": self.green,
                "detail": self.detail}


def _finish(report: TestReport) -> TestReport:
    _record("parse_test_report", report.verified,
            detail=f"{report.framework} passed={report.passed} "
                   f"failed={report.failed} "
                   f"verified={report.verified}",
            status=None if report.verified else "errored")
    return report


_PYTEST_SUMMARY = re.compile(
    r"(?:(\d+) failed)?,?\s*(?:(\d+) passed)?,?\s*"
    r"(?:(\d+) skipped)?,?\s*(?:(\d+) errors?)?"
    r"(?:,?\s*\d+ warnings?)?\s+in\s+([\d.]+)s")
_PYTEST_FAILED = re.compile(r"^FAILED\s+(\S+)", re.MULTILINE)
_PYTEST_ERROR = re.compile(r"^ERROR\s+(\S+)", re.MULTILINE)


def parse_pytest(output: str) -> TestReport:
    """Parse pytest terminal output (summary + FAILED/ERROR lines)."""
    report = TestReport(framework="pytest")
    matches = list(_PYTEST_SUMMARY.finditer(output))
    # The real summary is the last line carrying counts; progress
    # dots and warnings can produce earlier partial matches.
    best = None
    for match in matches:
        counts = [g for g in match.groups()[:4] if g]
        if counts:
            best = match
    if best is None:
        if "no tests ran" in output:
            report.verified = True
            report.detail = "no tests ran (verified empty)"
            return _finish(report)
        report.detail = "no pytest summary found"
        return _finish(report)
    failed, passed, skipped, errors, duration = best.groups()
    report.failed = int(failed or 0)
    report.passed = int(passed or 0)
    report.skipped = int(skipped or 0)
    report.errors = int(errors or 0)
    report.duration_s = float(duration)
    report.failures = _PYTEST_FAILED.findall(output) + \
        _PYTEST_ERROR.findall(output)
    report.verified = True
    return _finish(report)


_UNITTEST_RAN = re.compile(r"Ran\s+(\d+)\s+tests?\s+in\s+([\d.]+)s")
_UNITTEST_FAIL = re.compile(
    r"FAILED\s*\(([^)]*)\)")
_UNITTEST_CASE = re.compile(r"^(?:FAIL|ERROR):\s+(\S+)",
                            re.MULTILINE)


def parse_unittest(output: str) -> TestReport:
    """Parse unittest (``Ran N tests`` + OK/FAILED verdict)."""
    report = TestReport(framework="unittest")
    ran = _UNITTEST_RAN.search(output)
    if ran is None:
        report.detail = "no unittest 'Ran N tests' line"
        return _finish(report)
    total = int(ran.group(1))
    report.duration_s = float(ran.group(2))
    failed_match = _UNITTEST_FAIL.search(output)
    if failed_match:
        for part in failed_match.group(1).split(","):
            name, _, count = part.strip().partition("=")
            if name == "failures":
                report.failed = int(count or 0)
            elif name == "errors":
                report.errors = int(count or 0)
            elif name == "skipped":
                report.skipped = int(count or 0)
    elif re.search(r"^OK\b", output, re.MULTILINE):
        skipped = re.search(r"skipped=(\d+)", output)
        report.skipped = int(skipped.group(1)) if skipped else 0
    else:
        report.detail = "unittest verdict line missing"
        return _finish(report)
    report.passed = max(0, total - report.failed - report.errors
                        - report.skipped)
    report.failures = _UNITTEST_CASE.findall(output)
    report.verified = True
    return _finish(report)


def parse_junit_xml(xml_text: str) -> TestReport:
    """Parse JUnit XML (pytest --junitxml, surefire, go-junit)."""
    report = TestReport(framework="junit")
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        report.detail = f"unparseable JUnit XML: {exc}"
        return _finish(report)
    suites = [root] if root.tag == "testsuite" else \
        list(root.iter("testsuite"))
    if not suites:
        report.detail = "no testsuite element"
        return _finish(report)
    for suite in suites:
        total = int(suite.get("tests") or 0)
        failures = int(suite.get("failures") or 0)
        errors = int(suite.get("errors") or 0)
        skipped = int(suite.get("skipped") or 0)
        report.failed += failures
        report.errors += errors
        report.skipped += skipped
        report.passed += max(0, total - failures - errors - skipped)
        if suite.get("time"):
            report.duration_s = (report.duration_s or 0.0) + \
                float(suite.get("time") or 0)
        for case in suite.iter("testcase"):
            if case.find("failure") is not None or \
                    case.find("error") is not None:
                name = case.get("classname", "")
                report.failures.append(
                    f"{name}::{case.get('name', '')}".strip(":"))
    report.verified = True
    return _finish(report)


_GO_RESULT = re.compile(r"^---\s+(PASS|FAIL|SKIP):\s+(\S+)",
                        re.MULTILINE)
_GO_PACKAGE = re.compile(r"^(ok|FAIL)\s+\S+\s+([\d.]+)s",
                         re.MULTILINE)


def parse_go(output: str) -> TestReport:
    """Parse ``go test -v`` output (--- PASS/FAIL lines)."""
    report = TestReport(framework="go")
    results = _GO_RESULT.findall(output)
    packages = _GO_PACKAGE.findall(output)
    if not results and not packages:
        report.detail = "no go test results found"
        return _finish(report)
    for verdict, name in results:
        if verdict == "PASS":
            report.passed += 1
        elif verdict == "FAIL":
            report.failed += 1
            report.failures.append(name)
        else:
            report.skipped += 1
    if packages:
        report.duration_s = sum(float(d) for _, d in packages)
        if not results:
            # Package-level only: green/red without counts is
            # verified as a verdict, counts stay honest zeros.
            report.detail = "package-level verdict only"
            if any(v == "FAIL" for v, _ in packages):
                report.failed = 1
            else:
                report.passed = 1
    report.verified = True
    return _finish(report)


_CARGO_SUMMARY = re.compile(
    r"test result:\s+(ok|FAILED)\.\s+(\d+) passed;\s+(\d+) failed;"
    r"\s+(\d+) ignored")


def parse_cargo(output: str) -> TestReport:
    """Parse ``cargo test`` output (test result summaries)."""
    report = TestReport(framework="cargo")
    matches = _CARGO_SUMMARY.findall(output)
    if not matches:
        report.detail = "no cargo test result summary"
        return _finish(report)
    for _verdict, passed, failed, ignored in matches:
        report.passed += int(passed)
        report.failed += int(failed)
        report.skipped += int(ignored)
    report.failures = re.findall(r"^test\s+(\S+)\s+\.\.\.\s+FAILED",
                                 output, re.MULTILINE)
    report.verified = True
    return _finish(report)


_COVERAGE_TOTAL = re.compile(
    r"^TOTAL\s+\d+\s+\d+\s+(?:\d+\s+\d+\s+)?(\d+(?:\.\d+)?)%",
    re.MULTILINE)
_COVERAGE_GENERIC = re.compile(
    r"coverage[:\s]+(\d+(?:\.\d+)?)\s*%", re.IGNORECASE)


def parse_coverage(output: str) -> Optional[float]:
    """Coverage percent from coverage.py / generic output, or None."""
    match = _COVERAGE_TOTAL.search(output)
    if match:
        return float(match.group(1))
    match = _COVERAGE_GENERIC.search(output)
    return float(match.group(1)) if match else None


_PARSERS = {
    "pytest": parse_pytest,
    "unittest": parse_unittest,
    "junit": parse_junit_xml,
    "go": parse_go,
    "cargo": parse_cargo,
}


def parse_output(output: str, framework: str = ""
                 ) -> TestReport:
    """Parse suite output, auto-detecting the framework if needed.

    Detection order is evidence-based (JUnit XML root, cargo
    summary, go markers, unittest Ran-line, pytest summary).
    Coverage percent is folded in when present.  Unknown output
    is ``unverified`` with the tail kept in ``detail``.
    """
    if framework:
        parser = _PARSERS.get(framework)
        if parser is None:
            raise ValueError(
                f"unknown framework {framework!r}; expected one "
                f"of {sorted(_PARSERS)}")
        report = parser(output)
    elif output.lstrip().startswith("<") and "testsuite" in output:
        report = parse_junit_xml(output)
    elif "test result:" in output:
        report = parse_cargo(output)
    elif _GO_RESULT.search(output) or _GO_PACKAGE.search(output):
        report = parse_go(output)
    elif _UNITTEST_RAN.search(output):
        report = parse_unittest(output)
    elif _PYTEST_SUMMARY.search(output) or "no tests ran" in output:
        report = parse_pytest(output)
    else:
        report = TestReport(
            framework="unknown", verified=False,
            detail="unrecognised suite output; tail: "
                   + output.strip()[-200:])
        _finish(report)
    coverage = parse_coverage(output)
    if coverage is not None:
        report.coverage_percent = coverage
    return report


def merge_reports(reports: Sequence[TestReport]) -> TestReport:
    """Merge per-suite reports into one verdict (all must verify)."""
    merged = TestReport(framework="+".join(r.framework
                                           for r in reports))
    merged.verified = bool(reports) and all(r.verified
                                            for r in reports)
    for report in reports:
        merged.passed += report.passed
        merged.failed += report.failed
        merged.errors += report.errors
        merged.skipped += report.skipped
        merged.failures.extend(report.failures)
        if report.duration_s is not None:
            merged.duration_s = (merged.duration_s or 0.0) + \
                report.duration_s
    return merged
