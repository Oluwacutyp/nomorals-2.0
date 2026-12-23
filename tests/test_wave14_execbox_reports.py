"""Wave-14 execbox artifacts: structured test-report parsers."""

from __future__ import annotations

import pytest

from nomorals.execbox.evidence import reports
from nomorals.execbox.evidence.reports import (
    merge_reports,
    parse_cargo,
    parse_coverage,
    parse_go,
    parse_junit_xml,
    parse_output,
    parse_pytest,
    parse_unittest,
)


def test_pytest_green_red_and_empty():
    green = parse_pytest("....\n4 passed in 0.12s\n")
    assert green.green and green.passed == 4
    red = parse_pytest(
        "FAILED tests/test_a.py::test_x - assert 1 == 2\n"
        "ERROR tests/test_b.py::test_y\n"
        "1 failed, 8 passed, 1 skipped, 1 error in 1.50s\n")
    assert red.verified and not red.green
    assert (red.failed, red.passed, red.skipped, red.errors) == \
        (1, 8, 1, 1)
    assert "tests/test_a.py::test_x" in red.failures
    empty = parse_pytest("no tests ran in 0.01s")
    assert empty.verified and not empty.green  # empty != green
    assert not parse_pytest("garbage").verified


def test_unittest_and_junit():
    ok = parse_unittest("...\nRan 3 tests in 0.010s\n\nOK\n")
    assert ok.green and ok.passed == 3
    bad = parse_unittest(
        "FAIL: test_x (tests.TestA)\nRan 3 tests in 0.02s\n\n"
        "FAILED (failures=1, skipped=1)\n")
    assert bad.failed == 1 and bad.skipped == 1
    assert bad.passed == 1 and bad.failures == ["test_x"]
    junit = parse_junit_xml(
        '<testsuites><testsuite tests="4" failures="1" '
        'errors="0" skipped="1" time="0.5">'
        '<testcase classname="T" name="a">'
        "<failure>boom</failure></testcase>"
        "</testsuite></testsuites>")
    assert junit.passed == 2 and junit.failed == 1
    assert junit.failures == ["T::a"]
    assert not parse_junit_xml("<broken").verified


def test_go_cargo_coverage_and_autodetect():
    go = parse_go("--- PASS: TestA (0.00s)\n--- FAIL: TestB\n"
                  "--- SKIP: TestC\nok  pkg  0.10s\n")
    assert (go.passed, go.failed, go.skipped) == (1, 1, 1)
    cargo = parse_cargo(
        "test a ... ok\ntest b ... FAILED\n"
        "test result: FAILED. 1 passed; 1 failed; 0 ignored\n")
    assert cargo.failed == 1 and cargo.failures == ["b"]
    assert parse_coverage("TOTAL 100 10 90%\n") == 90.0
    assert parse_coverage("Coverage: 87.5%") == 87.5
    assert parse_coverage("nothing") is None
    detected = parse_output(
        "2 passed in 0.10s\nTOTAL 10 1 90%\n")
    assert detected.framework == "pytest"
    assert detected.coverage_percent == 90.0
    unknown = parse_output("hello world")
    assert not unknown.verified and not unknown.green
    with pytest.raises(ValueError):
        parse_output("x", framework="nope")
    merged = merge_reports([go, cargo])
    assert merged.total == go.total + cargo.total
    assert reports.TestReport is type(go)
