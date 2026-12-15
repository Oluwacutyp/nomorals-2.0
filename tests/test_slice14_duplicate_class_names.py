"""Slice 14 pins: triage of the remaining duplicate class names.

Verified against the code on this branch (probes, not name search):

* Re-measured live: 341 duplicate names on the slice-13 base (326 still
  marked ``known-duplicate-unreviewed`` in the allow-list, plus the one
  drift case ``Citation`` that slices 9-13 had introduced). Zero files
  imported any name from 2+ homes — no live same-scope collision.
* Unified (one canonical class, the other homes re-export it):
  ``BisectError`` (agents/bisect), ``NotEnoughData`` (llm/specialists —
  the only raiser), ``ProfileError`` (browser/profiles),
  ``_BudgetExhausted`` (research/pipeline — the documented spelling),
  ``ProbeResult`` (media/stems — ace_step's extra ``variant`` field
  folded into the canonical), ``TestResult`` (agents/betdesk/lab),
  ``_NoRedirect`` (tools/network).
* Renamed (same name, different job; compat alias kept):
  legal ``Citation`` -> ``ResearchCitation`` (documents keeps the bare
  name for the in-text citation marker), stream ``TokenError`` ->
  ``StreamTokenError`` (community keeps the bare name for the currency
  token rules), edit-loop ``TestResult`` -> ``TestRunResult`` (the desk
  lab keeps the bare name for the statistical test result), camwall
  ``_NoRedirect`` -> ``_CamWallNoRedirect`` (it RAISES CamWallError
  instead of silently refusing).
* Left distinct (recorded in the allow-list with an evidence note each):
  the other 332 live duplicates — per-domain model types with different
  fields/bases, the diverged VITS/RVC vendored forks, the betdesk /
  marketdesk signal types (different verdict shapes), and the
  ``Failure`` x58 per-domain ledgers (slice 7 verdict stands). No
  ``known-duplicate-unreviewed`` entry remains.
"""
import ast
import json
import sys
from collections import defaultdict
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ALLOWLIST = ROOT / "tests" / "data" / "duplicate_class_names_allowlist.json"
EXCLUDED = ("nomorals/builders/templates/", "nomorals/skills/library/")


def scan_duplicates(root=ROOT):
    """{class name: sorted [relative file, ...]} for names defined in >=2 files."""
    found = defaultdict(list)
    for path in sorted((root / "nomorals").rglob("*.py")):
        rel = str(path.relative_to(root))
        if any(ex in rel.replace("\\", "/") for ex in EXCLUDED):
            continue
        try:
            tree = ast.parse(path.read_text(errors="ignore"))
        except SyntaxError:
            continue
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                found[node.name].append(rel)
    return {k: sorted(v) for k, v in found.items() if len(v) >= 2}


# Names slice 14 resolved entirely: after unification/rename they are
# defined exactly once (compat aliases are assignments, not class defs),
# so they no longer appear in the duplicate scan at all.
RESOLVED_NAMES = [
    "Citation", "BisectError", "NotEnoughData", "ProfileError",
    "TokenError", "_BudgetExhausted", "TestResult", "_NoRedirect",
]


def test_slice14_resolved_names_no_longer_duplicated():
    current = scan_duplicates()
    still = [n for n in RESOLVED_NAMES if n in current]
    assert not still, (
        f"names slice 14 resolved are still duplicated: {still} "
        f"({ {n: current[n] for n in still} })"
    )


def test_triage_complete_no_unreviewed_entries_left():
    data = json.loads(ALLOWLIST.read_text())
    unreviewed = sorted(
        n for n, e in data.items() if e["verdict"] == "known-duplicate-unreviewed"
    )
    assert not unreviewed, (
        f"allow-list entries still unreviewed: {unreviewed}"
    )
    # every live duplicate is allow-listed, and every entry is live
    current = scan_duplicates()
    assert set(data) == set(current), (
        f"allow-list/live mismatch: missing={sorted(set(current) - set(data))} "
        f"stale={sorted(set(data) - set(current))}"
    )


# ---------------------------------------------------------------- unifications
def test_bisect_error_is_one_class():
    from nomorals.agents.apkforge.bisect import BisectError as ApkError
    from nomorals.agents.bisect import BisectError

    assert ApkError is BisectError
    with pytest.raises(BisectError):
        raise ApkError("nope")


def test_not_enough_data_is_one_class():
    from nomorals.llm.prompt_compiler import NotEnoughData as PcError
    from nomorals.llm.specialists import NotEnoughData

    assert PcError is NotEnoughData
    with pytest.raises(NotEnoughData):
        raise PcError("too few rows")


def test_profile_error_is_one_class():
    from nomorals.browser.devon_browser import ProfileError as DbError
    from nomorals.browser.profiles import ProfileError

    assert DbError is ProfileError
    assert issubclass(ProfileError, ValueError)
    with pytest.raises(ProfileError):
        raise DbError("bad profile")


def test_budget_exhausted_is_one_class():
    from nomorals.agents.reasoning import _BudgetExhausted as ReasoningSentinel
    from nomorals.research.pipeline import _BudgetExhausted

    assert ReasoningSentinel is _BudgetExhausted
    assert issubclass(_BudgetExhausted, Exception)
    with pytest.raises(_BudgetExhausted):
        raise ReasoningSentinel("budget gone")


def test_probe_result_is_one_class_with_variant():
    from nomorals.media.ace_step import ProbeResult as AceProbe
    from nomorals.media.stems import ProbeResult
    from nomorals.media.vocals import ProbeResult as VocalProbe
    from nomorals.builders.run import ProbeResult as ServerProbe

    assert AceProbe is ProbeResult
    assert VocalProbe is ProbeResult
    # the distinct one: a live-server probe outcome, not a media probe
    assert ServerProbe is not ProbeResult
    # ace_step's extra field survived the fold-in
    ace = ProbeResult(available=True, profile="pc", variant="turbo")
    assert ace.variant == "turbo"
    assert ProbeResult(available=False).variant == ""


def test_lab_test_result_is_one_class():
    from nomorals.agents.betdesk.lab import TestResult
    from nomorals.agents.marketdesk.lab import TestResult as MarketResult

    assert MarketResult is TestResult
    t = TestResult("trend", statistic=2.5, p_value=0.01)
    assert t.ran
    assert TestResult("trend", skipped="too few").ran is False


def test_no_redirect_is_one_class():
    from nomorals.tools.network import _NoRedirect
    from nomorals.tools.osint import _NoRedirect as OsintNoRedirect

    assert OsintNoRedirect is _NoRedirect
    assert _NoRedirect().redirect_request(None, None, 302, "", {}, "") is None


# ---------------------------------------------------------------- renames
def test_research_citation_renamed_with_alias():
    from nomorals.documents.citations import Citation as DocCitation
    from nomorals.legal.research import Citation as LegalAlias
    from nomorals.legal.research import ResearchCitation

    assert LegalAlias is ResearchCitation
    assert ResearchCitation is not DocCitation
    c = ResearchCitation(doc_id="d1", title="T", section="S", snippet="x")
    assert c.label() == "T — S"
    assert ResearchCitation("d", "T", "", "s").label() == "T"


def test_stream_token_error_renamed_with_alias():
    from nomorals.community.token_economy import TokenError as CommunityError
    from nomorals.stream.phone_client import StreamTokenError
    from nomorals.stream.phone_client import TokenError as StreamAlias
    from nomorals.stream.phone_client import TokenExpired, TokenInvalid

    assert StreamAlias is StreamTokenError
    assert StreamTokenError is not CommunityError
    assert issubclass(TokenExpired, StreamTokenError)
    assert issubclass(TokenInvalid, StreamTokenError)
    with pytest.raises(StreamTokenError):
        raise TokenInvalid("bad token")


def test_test_run_result_renamed_with_alias():
    from nomorals.agents.betdesk.lab import TestResult as LabResult
    from nomorals.tools.edit_loop import TestResult as LoopAlias
    from nomorals.tools.edit_loop import TestRunResult

    assert LoopAlias is TestRunResult
    assert TestRunResult is not LabResult
    r = TestRunResult(passed=True, output="ok")
    assert r.to_dict()["passed"] is True


def test_camwall_no_redirect_renamed():
    from nomorals.media.camwall.fetch import _CamWallNoRedirect
    from nomorals.media.camwall.errors import CamWallError
    from nomorals.tools.network import _NoRedirect

    assert _CamWallNoRedirect is not _NoRedirect
    with pytest.raises(CamWallError):
        _CamWallNoRedirect().redirect_request(
            None, None, 302, "", {}, "https://elsewhere.example/")


# ---------------------------------------------------------------- guard
def test_guard_catches_a_new_unlisted_duplicate(tmp_path):
    """The regrowth guard must flag a duplicate planted in a fresh tree."""
    pkg = tmp_path / "nomorals"
    (pkg / "alpha").mkdir(parents=True)
    (pkg / "beta").mkdir(parents=True)
    (pkg / "alpha" / "one.py").write_text("class FreshThing:\n    pass\n")
    (pkg / "beta" / "two.py").write_text("class FreshThing:\n    pass\n")
    found = scan_duplicates(root=tmp_path)
    assert found == {
        "FreshThing": [
            "nomorals/alpha/one.py",
            "nomorals/beta/two.py",
        ]
    }
    allowed = json.loads(ALLOWLIST.read_text())
    assert "FreshThing" not in allowed  # would fail the guard as unlisted
