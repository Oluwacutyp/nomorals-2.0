"""3D office slice4: live board/GitHub source binding."""
from __future__ import annotations

import json

import pytest

from nomorals.agents.office_source import (
    bind_live_sources, fetch_github_source, load_board_snapshot)
from nomorals.agents.office_truth import OfficeTruthError
from nomorals.tools.office import office, office_query

NOW = 1_800_000_000.0
ROSTER = [{"agent_id": "striker"}, {"agent_id": "merlin"}]
HEAD = "87f7e2a4" + "0" * 32
LOG = [
    {"id": 660, "actorName": "relayer", "createdAt": NOW - 300,
     "text": "striker CLAIM office slice4 main 87f7e2a4"},
    {"id": 661, "actorName": "relayer", "createdAt": NOW - 60,
     "text": "striker office LANDED 87f7e2a4 open0"},
]
COMMITS = [{"sha": HEAD, "author": {"login": "Oluwacutyp"},
            "commit": {"message": "office LANDED",
                       "author": {"date": NOW - 50}}}]


class FakeConnector:
    def __init__(self, commits=COMMITS, error=None):
        self.commits, self.error, self.calls = commits, error, []

    def list_commits(self, repo, *, limit=30):
        self.calls.append(("connected", repo, limit))
        if self.error:
            raise self.error
        return self.commits

    def list_public_commits(self, repo, *, limit=30):
        self.calls.append(("keyless", repo, limit))
        if self.error:
            raise self.error
        return self.commits


def test_fetch_modes_and_provenance_no_credential():
    fake = FakeConnector()
    out = fetch_github_source(fake, "Oluwacutyp/nomorals-2.0")
    assert out["ok"] and out["provenance"]["head_sha"] == HEAD
    out = fetch_github_source(fake, "Oluwacutyp/nomorals-2.0",
                              mode="keyless_public", limit=5)
    assert fake.calls[-1] == ("keyless",
                              "Oluwacutyp/nomorals-2.0", 5)
    assert "token" not in json.dumps(out).lower()


def test_fetch_garbage_refused_no_echo():
    for kw in ({"repo": "bad repo!"}, {"repo": "a/b",
               "mode": "telepathy"}, {"repo": "a/b", "limit": 0},
               {"repo": "a/b", "limit": True}):
        with pytest.raises(OfficeTruthError) as exc:
            fetch_github_source(FakeConnector(), **kw)
        assert exc.value.code == "bad_input"
        assert "telepathy" not in exc.value.message


def test_fetch_failures_named_not_echoed():
    class Boom(Exception):
        status_code = 429
    out = fetch_github_source(
        FakeConnector(error=Boom("secret detail")),
        "Oluwacutyp/nomorals-2.0")
    assert out["ok"] is False
    assert out["error_kind"] == "github_rate_limited"
    assert "secret detail" not in json.dumps(out)
    out = fetch_github_source(None, "Oluwacutyp/nomorals-2.0")
    assert out["error_kind"] == "github_not_connected"


def test_board_snapshot_named_findings(tmp_path, monkeypatch):
    monkeypatch.delenv("NM_OFFICE_BOARD_SNAPSHOT", raising=False)
    out = load_board_snapshot()
    assert out["findings"][0]["finding"] == \
        "board_source_unconfigured"
    out = load_board_snapshot(str(tmp_path / "missing.json"))
    assert out["findings"][0]["finding"] == "board_source_missing"
    bad = tmp_path / "bad.json"; bad.write_text("{nope")
    out = load_board_snapshot(str(bad))
    assert out["findings"][0]["finding"] == "board_source_corrupt"
    secret = tmp_path / "s.json"
    secret.write_text(json.dumps(
        {"log": [{"id": 1, "text": "token=abc123"}]}))
    out = load_board_snapshot(str(secret))
    assert out["findings"][0]["finding"] == \
        "board_source_secret_shaped"
    assert "abc123" not in json.dumps(out)


def test_board_snapshot_strips_emails_and_unknown(tmp_path):
    snap = tmp_path / "board.json"
    snap.write_text(json.dumps({"data": {
        "log": [dict(LOG[0], updatedBy="a@example.com")],
        "claims": []}}))
    out = load_board_snapshot(str(snap))
    assert out["provenance"]["log_rows"] == 1
    assert "example.com" not in json.dumps(out)


def test_shared_login_credits_no_desk_head_verified():
    bound = bind_live_sources(ROSTER, board_log=LOG,
                              github_commits=COMMITS)
    assert bound["verified_heads"] == ["87f7e2a4"]
    assert bound["commits_seen"] == 1
    performers = {e.get("performer") for e in bound["events"]}
    assert performers == {"striker"}  # board marker only


def test_head_not_in_fetched_commits_named():
    other = [{"sha": "f" * 40, "author": {"login": "Oluwacutyp"},
              "commit": {"message": "x",
                         "author": {"date": NOW - 400}}}]
    bound = bind_live_sources(ROSTER, board_log=LOG,
                              github_commits=other)
    assert any(f["finding"] == "head_not_in_fetched_commits"
               for f in bound["findings"])


def test_live_action_end_to_end(tmp_path, monkeypatch):
    snap = tmp_path / "board.json"
    snap.write_text(json.dumps({"log": LOG, "claims": []}))
    monkeypatch.setenv("NM_OFFICE_BOARD_SNAPSHOT", str(snap))
    out = office(action="live", roster=json.dumps(ROSTER),
                 repo="Oluwacutyp/nomorals-2.0", now_s=NOW,
                 connector=FakeConnector())
    assert out["ok"], out
    rooms = {r["agent_id"]: r for r in out["floor"]["rooms"]}
    assert rooms["striker"]["state"] == "working"
    assert rooms["striker"]["animated"] is True
    assert rooms["striker"]["receipt"]["relayed_by"] == "relayer"
    assert rooms["merlin"]["state"] == "unknown"
    assert out["verified_heads"] == ["87f7e2a4"]
    assert out["provenance"]["github"]["fetch_mode"] == "connected"
    # No snapshot configured: named, desks still/unknown, no fake.
    monkeypatch.delenv("NM_OFFICE_BOARD_SNAPSHOT")
    out = office(action="live", roster=json.dumps(ROSTER),
                 now_s=NOW, connector=FakeConnector())
    assert any(f["finding"] == "board_source_unconfigured"
               for f in out["adapter_findings"])
    rooms = {r["agent_id"]: r for r in out["floor"]["rooms"]}
    assert rooms["striker"]["animated"] is False
    # Sender spoof through HTTP params refused by name.
    out = office_query({"action": "live", "sender": "merlin"})
    assert out["ok"] is False and "sender" in out["error"]


def test_snapshot_truncation_and_stamp_named(tmp_path):
    from nomorals.agents.office_source import write_board_snapshot
    rows = [{"id": i, "text": "striker CLAIM x",
             "createdAt": NOW} for i in range(600)]
    snap = tmp_path / "board.json"
    snap.write_text(json.dumps({"log": rows, "claims": []}))
    out = load_board_snapshot(str(snap))
    assert len(out["board_log"]) == 512
    assert out["provenance"]["log_rows"] == 600
    assert out["provenance"]["max_log_id"] == 599
    names = [f["finding"] for f in out["findings"]]
    assert "board_rows_truncated" in names
    assert "board_snapshot_no_export_stamp" in names
    # Atomic stamped writer round-trips; emails stripped.
    written = write_board_snapshot(
        {"data": {"log": [dict(LOG[0], updatedBy="a@example.com")],
                  "claims": []}},
        str(snap), now_s=NOW)
    assert written["provenance"]["exported_at"] == NOW
    assert written["provenance"]["max_log_id"] == 660
    out = load_board_snapshot(str(snap))
    assert out["findings"] == []
    assert out["provenance"]["exported_at"] == NOW
    assert "example.com" not in json.dumps(out)
    # Garbage refused by field, secret never echoed/written.
    for payload, kw in (
            ({"log": [{"id": 1, "text": "token=abc123"}]}, {}),
            ({"log": "junk"}, {}), ({"log": []}, {"now_s": "x"})):
        try:
            write_board_snapshot(payload, str(snap), **kw)
        except OfficeTruthError as exc:
            assert exc.code == "bad_input"
            assert "abc123" not in exc.message
        else:
            raise AssertionError("garbage snapshot accepted")
    assert load_board_snapshot(str(snap))["findings"] == []


def test_operator_drop_and_stale_named(tmp_path):
    from nomorals.agents.office_source import (
        operator_drop_board_snapshot)
    src = tmp_path / "export.json"
    src.write_text(json.dumps({"data": {
        "log": [dict(LOG[0], actorName="a@example.com",
                     updatedBy="a@example.com")],
        "claims": []}}))
    dest = tmp_path / "board.json"
    written = operator_drop_board_snapshot(
        str(src), str(dest), now_s=NOW)
    assert written["provenance"]["max_log_id"] == 660
    out = load_board_snapshot(str(dest), now_s=NOW + 60)
    assert out["findings"] == []
    assert "example.com" not in json.dumps(out)
    # Stale / future / mismatch / half-written tmp named.
    out = load_board_snapshot(str(dest), now_s=NOW + 100000)
    assert "board_snapshot_stale" in [
        f["finding"] for f in out["findings"]]
    out = load_board_snapshot(str(dest), now_s=NOW - 10)
    assert "board_snapshot_future_stamp" in [
        f["finding"] for f in out["findings"]]
    doc = json.loads(dest.read_text()); doc["max_log_id"] = 999
    dest.write_text(json.dumps(doc))
    (tmp_path / ".board-snapshot.tmp").write_text("{half")
    names = [f["finding"] for f in load_board_snapshot(
        str(dest), now_s=NOW)["findings"]]
    assert "board_snapshot_max_log_mismatch" in names
    assert "board_snapshot_tmp_leftover" in names


def test_operator_drop_garbage_refused_no_echo(tmp_path):
    from nomorals.agents.office_source import (
        operator_drop_board_snapshot)
    dest = tmp_path / "board.json"
    for raw in ("{nope", json.dumps(
            {"log": [{"id": 1, "text": "token=abc123"}]})):
        src = tmp_path / "export.json"; src.write_text(raw)
        try:
            operator_drop_board_snapshot(str(src), str(dest),
                                         now_s=NOW)
        except OfficeTruthError as exc:
            assert exc.code == "bad_input"
            assert "abc123" not in exc.message
        else:
            raise AssertionError("garbage drop accepted")
    assert not dest.exists()
    try:
        operator_drop_board_snapshot(str(dest), str(dest),
                                     now_s=NOW)
    except OfficeTruthError as exc:
        assert exc.code == "bad_input"
    else:
        raise AssertionError("same-path drop accepted")
    for kw in ({"now_s": "x"}, {"stale_after_s": 0}):
        try:
            load_board_snapshot(str(dest), **kw)
        except OfficeTruthError as exc:
            assert exc.code == "bad_input"
        else:
            raise AssertionError("garbage clock accepted")


def test_operator_drop_exact_build_live_tap(tmp_path):
    from nomorals.agents.office_source import (
        operator_drop_board_snapshot)
    build = "b4a99ecd" + "0" * 32
    src = tmp_path / "export.json"
    src.write_text(json.dumps({"log": LOG, "claims": []}))
    dest = tmp_path / "board.json"
    written = operator_drop_board_snapshot(
        str(src), str(dest), now_s=NOW, build_sha=build,
        expected_build_sha=build)
    assert written["provenance"]["build_sha"] == build
    assert written["provenance"]["build_sha_match"] is True
    assert written["provenance"]["live_allowed"] is False
    assert written["provenance"]["green"] is False
    out = load_board_snapshot(
        str(dest), now_s=NOW, expected_build_sha=build)
    assert out["findings"] == []
    assert out["provenance"]["build_sha_match"] is True
    # Wrong exact head named mismatch, never a match.
    out = load_board_snapshot(
        str(dest), now_s=NOW,
        expected_build_sha="a" * 40)
    assert "board_snapshot_build_mismatch" in [
        f["finding"] for f in out["findings"]]
    assert out["provenance"]["build_sha_match"] is False
    # Prefix/garbage/secret demand refused, never echoed.
    for kw in ({"build_sha": build[:8]},
               {"expected_build_sha": build[:8]},
               {"build_sha": "token=supersecretvalue"},
               {"expected_build_sha": "junk"}):
        try:
            operator_drop_board_snapshot(
                str(src), str(dest), now_s=NOW, **kw)
        except OfficeTruthError as exc:
            assert exc.code == "bad_input"
            assert "supersecretvalue" not in exc.message
            assert build[:8] not in exc.message
        else:
            raise AssertionError("prefix/garbage build accepted")
    try:
        load_board_snapshot(str(dest),
                            expected_build_sha=build[:8])
    except OfficeTruthError as exc:
        assert exc.code == "bad_input"
    else:
        raise AssertionError("prefix expected accepted")
    # Unstamped drop cannot pass an exact demand.
    operator_drop_board_snapshot(str(src), str(dest), now_s=NOW)
    out = load_board_snapshot(
        str(dest), now_s=NOW, expected_build_sha=build)
    assert "board_snapshot_build_unconfigured" in [
        f["finding"] for f in out["findings"]]

def test_operator_drop_redacts_emails_claimed_live_named(tmp_path):
    from nomorals.agents.office_source import (
        operator_drop_board_snapshot)
    build = "c" * 40
    src = tmp_path / "export.json"
    src.write_text(json.dumps({
        "log": [{"id": 1, "actorName": "a@example.com",
                 "text": "striker LANDED mail a@example.com",
                 "createdAt": NOW}],
        "claims": [{"id": 2, "title": "b@example.com",
                    "proof": "see c@example.com",
                    "status": "done"}]}))
    dest = tmp_path / "board.json"
    operator_drop_board_snapshot(
        str(src), str(dest), now_s=NOW, build_sha=build,
        expected_build_sha=build)
    assert "example.com" not in dest.read_text()
    out = load_board_snapshot(
        str(dest), now_s=NOW, expected_build_sha=build)
    assert out["findings"] == []
    assert "example.com" not in json.dumps(out)
    assert out["provenance"]["live_allowed"] is False
    assert out["provenance"]["green"] is False
    # A snapshot claiming its own live/green is named, never clean.
    doc = json.loads(dest.read_text())
    doc["live_allowed"] = True; doc["green"] = True
    doc["live_proven"] = True
    dest.write_text(json.dumps(doc))
    out = load_board_snapshot(
        str(dest), now_s=NOW, expected_build_sha=build)
    assert "board_snapshot_claimed_live_unproven" in [
        f["finding"] for f in out["findings"]]
    assert out["provenance"]["live_allowed"] is False
    assert out["provenance"]["green"] is False

def test_no_demand_owed_nested_claimed_live_named(tmp_path):
    from nomorals.agents.office_source import (
        operator_drop_board_snapshot)
    build = "d" * 40
    src = tmp_path / "export.json"
    src.write_text(json.dumps(
        {"log": [{"id": 1, "text": "hi"}], "claims": []}))
    dest = tmp_path / "board.json"
    # No stamp, no demand: ok but exact demand owed, never clean-exact.
    written = operator_drop_board_snapshot(
        str(src), str(dest), now_s=NOW)
    assert written["provenance"]["owed"] == [
        "exact_build_sha_demand_owed",
        "build_sha_unconfigured_owed"]
    out = load_board_snapshot(str(dest), now_s=NOW)
    assert out["provenance"]["owed"] == written["provenance"]["owed"]
    assert out["provenance"]["live_allowed"] is False
    assert out["provenance"]["green"] is False
    # Exact demand clears owed.
    operator_drop_board_snapshot(
        str(src), str(dest), now_s=NOW, build_sha=build,
        expected_build_sha=build)
    out = load_board_snapshot(
        str(dest), now_s=NOW, expected_build_sha=build)
    assert out["findings"] == []
    assert out["provenance"]["owed"] == []
    # Nested/truthy claimed live is named, never clean.
    doc = json.loads(dest.read_text())
    doc["provenance"] = {"live_allowed": True, "green": True}
    doc["live"] = "true"; doc["green"] = 1
    dest.write_text(json.dumps(doc))
    out = load_board_snapshot(
        str(dest), now_s=NOW, expected_build_sha=build)
    assert "board_snapshot_claimed_live_unproven" in [
        f["finding"] for f in out["findings"]]
    assert out["provenance"]["live_allowed"] is False
    assert out["provenance"]["green"] is False

def test_claimed_live_write_refused_nested_load_named(tmp_path):
    from nomorals.agents.office_source import (
        operator_drop_board_snapshot, write_board_snapshot)
    build = "e" * 40
    dest = tmp_path / "board.json"
    dest.write_text("ORIGINAL")
    # Write/drop claiming live: bad_input, dest untouched.
    for payload in (
            {"log": [], "claims": [], "live_allowed": True},
            {"log": [], "claims": [],
             "claim": {"green": "true"}}):
        try:
            write_board_snapshot(
                payload, str(dest), now_s=NOW, build_sha=build,
                expected_build_sha=build)
            raise AssertionError("claimed-live write accepted")
        except OfficeTruthError as exc:
            assert exc.code == "bad_input"
            assert "board_snapshot" in str(exc)
        assert dest.read_text() == "ORIGINAL"
    src = tmp_path / "export.json"
    src.write_text(json.dumps(
        {"log": [], "claims": [], "green": True}))
    try:
        operator_drop_board_snapshot(
            str(src), str(dest), now_s=NOW, build_sha=build,
            expected_build_sha=build)
        raise AssertionError("claimed-live drop accepted")
    except OfficeTruthError as exc:
        assert exc.code == "bad_input"
    assert dest.read_text() == "ORIGINAL"
    # List-shaped ready / truthy-variant claims: refused, untouched.
    for payload in (
            {"log": [], "claims": [{"ready": True}]},
            {"log": [], "claims": [], "green": "on"},
            {"log": [], "claims": [], "ready": "on"},
            {"log": [], "claims": [], "live": "live"},
            {"log": [], "claims": [],
             "status": {"live_allowed": "yes"}},
            {"log": [], "claims": [], "exact_ci_complete": True}):
        try:
            write_board_snapshot(
                payload, str(dest), now_s=NOW, build_sha=build,
                expected_build_sha=build)
            raise AssertionError("truthy claimed-live write accepted")
        except OfficeTruthError as exc:
            assert exc.code == "bad_input"
        assert dest.read_text() == "ORIGINAL"
    # Deeply nested claim on load: named, never clean-exact.
    ok = write_board_snapshot(
        {"log": [], "claims": [], "magma_live": False,
         "basalt_live": False},
        str(dest), now_s=NOW, build_sha=build,
        expected_build_sha=build)
    assert ok["provenance"]["live_allowed"] is False
    assert ok["provenance"]["green"] is False
    assert ok["provenance"]["owed"] == []
    dest.write_text(json.dumps({
        "log": [{"id": 1, "text": "hi"}], "claims": [],
        "exported_at": NOW, "max_log_id": 1,
        "build_sha": build, "claim": {"green": True},
        "meta": {"nested": {"live_proven": 1}},
        "claims2": [{"ready": "on"}]}))
    out = load_board_snapshot(
        str(dest), now_s=NOW, expected_build_sha=build)
    assert "board_snapshot_claimed_live_unproven" in [
        f["finding"] for f in out["findings"]]
    assert out["provenance"]["live_allowed"] is False
    assert out["provenance"]["green"] is False
    # Variant/hyphen/deep/set claims: refused write, named load.
    dest.write_text("ORIGINAL")
    deep = {"green": True}
    for _ in range(12):
        deep = {"a": deep}
    for payload in (
            {"log": [], "claims": [], "ci_green": True},
            {"log": [], "claims": [], "passed": True},
            {"log": [], "claims": [], "live_ready": True},
            {"log": [], "claims": [], "green": "passed"},
            {"log": [], "claims": [], "green": "y"},
            {"log": [], "claims": [], "live-proven": True},
            {"log": [], "claims": [], "live allowed": True},
            {"log": [], "claims": [], "meta": deep},
            {"log": [], "claims": [],
             "s": frozenset([("green", True)])},
            {"log": [], "claims": [], "ciGreen": True},
            {"log": [], "claims": [], "liveProven": True},
            {"log": [], "claims": [], "exactCiComplete": True},
            {"log": [], "claims": [], "isGreen": True},
            {"log": [], "claims": [], "allPassed": True},
            {"log": [], "claims": [], "checksPassed": True},
            {"log": [], "claims": [], "ciPassed": True},
            {"log": [], "claims": [], "buildGreen": True},
            {"log": [], "claims": [], "is_live": True},
            {"log": [], "claims": [], "liveNow": True},
            {"log": [], "claims": [], "shipReady": True},
            {"log": [], "claims": [], "deployReady": True},
            {"log": [], "claims": [], "green": "t"},
            {"log": [], "claims": [], "green": "\u2713"},
            {"log": [], "claims": [], "green": "\u2714"},
            {"log": [], "claims": [], "green": "passed!"},
            {"log": [], "claims": [], "green": b"true"},
            {"log": [], "claims": [], "green": "affirmative"},
            {"log": [], "claims": [], "meta": {"ciGreen": True}},
            {"log": [], "claims": [],
             "s": frozenset([("ciGreen", True)])},
            {"log": [], "claims": [], b"green": True},
            {"log": [], "claims": [], b"live": True},
            {"log": [], "claims": [], "ci_green_status": True},
            {"log": [], "claims": [], "is_ci_green": True},
            {"log": [], "claims": [], "green_ci": True},
            {"log": [], "claims": [], "all_checks_green": True},
            {"log": [], "claims": [], "checks_green": True},
            {"log": [], "claims": [], "build_passed": True},
            {"log": [], "claims": [], "merge_ready": True},
            {"log": [], "claims": [], "release_ready": True},
            {"log": [], "claims": [], "production_ready": True},
            {"log": [], "claims": [], "green": "\u2705"},
            {"log": [], "claims": [], "green": "\U0001f7e2"},
            {"log": [], "claims": [], "green": ["true"]},
            {"log": [], "claims": [], "green": 2},
            {"log": [], "claims": [],
             "meta": {"ci_green_status": True}},
            {"log": [], "claims": [],
             "s": frozenset([("ci_green_status", True)])},
            {"log": [], "claims": [], "tests_passed": True},
            {"log": [], "claims": [], "suite_green": True},
            {"log": [], "claims": [], "pipeline_green": True},
            {"log": [], "claims": [], "workflow_green": True},
            {"log": [], "claims": [], "checks_ok": True},
            {"log": [], "claims": [], "build_ok": True},
            {"log": [], "claims": [], "mergeable": True},
            {"log": [], "claims": [], "shippable": True},
            {"log": [], "claims": [], "deployable": True},
            {"log": [], "claims": [], "live_verified": True},
            {"log": [], "claims": [], "exact_head_green": True},
            {"log": [], "claims": [], "all_passing": True},
            {"log": [], "claims": [], "green": "\U0001f7e9"},
            {"log": [], "claims": [], "green": "\u2714\ufe0f"},
            {"log": [], "claims": [], "green": "\U0001f44d"},
            {"log": [], "claims": [], "green": "\U0001f49a"},
            {"log": [], "claims": [],
             "\uff47\uff52\uff45\uff45\uff4e": True},
            {"log": [], "claims": [], "gre\u200ben": True},
            {"log": [], "claims": [], "meta": ["green", True]},
            {"log": [], "claims": [],
             "meta": {"testsPassed": True}},
            {"log": [], "claims": [], "ci_passing": True},
            {"log": [], "claims": [], "all_ok": True},
            {"log": [], "claims": [], "everything_green": True},
            {"log": [], "claims": [], "status_green": True},
            {"log": [], "claims": [], "build_success": True},
            {"log": [], "claims": [], "test_success": True},
            {"log": [], "claims": [], "checks_success": True},
            {"log": [], "claims": [], "workflow_passed": True},
            {"log": [], "claims": [], "pipeline_passed": True},
            {"log": [], "claims": [], "suite_passed": True},
            {"log": [], "claims": [], "verified_live": True},
            {"log": [], "claims": [], "proven_live": True},
            {"log": [], "claims": [], "go_live": True},
            {"log": [], "claims": [], "production_live": True},
            {"log": [], "claims": [], "release_live": True},
            {"log": [], "claims": [],
             "green": "\U0001f7e9\U0001f7e9"},
            {"log": [], "claims": [], "green": "\U0001f44c"},
            {"log": [], "claims": [], "green": "\U0001f197"},
            {"log": [], "claims": [], "green": "\U0001f4af"},
            {"log": [], "claims": [], "green": "\U0001f680"},
            {"log": [], "claims": [], "green": "succeeded"},
            {"log": [], "claims": [], "gr\u0435en": True},
            {"log": [], "claims": [],
             "meta": {"ciPassing": True}},
            {"log": [], "claims": [],
             "meta": ["ci_passing", True]},
            {"log": [], "claims": [], "ci_is_green": True},
            {"log": [], "claims": [], "shipped": True},
            {"log": [], "claims": [], "deployed": True},
            {"log": [], "claims": [], "all_clear": True},
            {"log": [], "claims": [], "clear_to_ship": True},
            {"log": [], "claims": [], "in_production": True},
            {"log": [], "claims": [],
             "green": "\U0001f7e2\U0001f7e2"},
            {"log": [], "claims": [], "green": "all green"},
            {"log": [], "claims": [],
             "green": {"status": "green"}},
            {"log": [], "claims": [], "gr\u03b5en": True},
            {"log": [], "claims": [], "gree\u03bd": True},
            {"log": [], "claims": [],
             "meta": {"ciIsGreen": True}},
            {"log": [], "claims": [],
             "meta": ["shipped", True]},
            {"log": [], "claims": [], "all_systems_go": True},
            {"log": [], "claims": [], "launch_ready": True},
            {"log": [], "claims": [], "live_in_prod": True},
            {"log": [], "claims": [], "now_live": True},
            {"log": [], "claims": [], "is_deployed": True},
            {"log": [], "claims": [], "has_shipped": True},
            {"log": [], "claims": [],
             "green": "all-systems-go"},
            {"log": [], "claims": [], "green": "live-now"},
            {"log": [], "claims": [],
             "green": "\U0001f7e2\u2705"},
            {"log": [], "claims": [], "live_i\u03bd_prod": True},
            {"log": [], "claims": [],
             "all_system\u03c2_go": True},
            {"log": [], "claims": [],
             "meta": {"allSystemsGo": True}},
            {"log": [], "claims": [],
             "meta": ["all_systems_go", True]},
            {"log": [], "claims": [], "good_to_go": True},
            {"log": [], "claims": [],
             "ready_for_launch": True},
            {"log": [], "claims": [],
             "rollout_complete": True},
            {"log": [], "claims": [],
             "serving_traffic": True},
            {"log": [], "claims": [], "no_blockers": True},
            {"log": [], "claims": [], "gate_passed": True},
            {"log": [], "claims": [],
             "promoted_to_prod": True},
            {"log": [], "claims": [], "green": "good-to-go"},
            {"log": [], "claims": [],
             "green": "ship it"},
            {"log": [], "claims": [],
             "green": "\U0001f680\u2705"},
            {"log": [], "claims": [],
             "good_t\u03bf_go": True},
            {"log": [], "claims": [],
             "ready_for_l\u03b1unch": True},
            {"log": [], "claims": [],
             "meta": {"readyToLaunch": True}},
            {"log": [], "claims": [],
             "meta": ["good_to_go", True]},
            {"log": [], "claims": [],
             "cleared_for_release": True},
            {"log": [], "claims": [], "safe_to_ship": True},
            {"log": [], "claims": [],
             "production_approved": True},
            {"log": [], "claims": [],
             "open_for_business": True},
            {"log": [], "claims": [],
             "generally_available": True},
            {"log": [], "claims": [],
             "serving_customers": True},
            {"log": [], "claims": [], "zero_issues": True},
            {"log": [], "claims": [], "qa_passed": True},
            {"log": [], "claims": [], "signed_off": True},
            {"log": [], "claims": [],
             "ready_for_production": True},
            {"log": [], "claims": [],
             "green": "cleared-for-release"},
            {"log": [], "claims": [],
             "green": "safe to ship"},
            {"log": [], "claims": [],
             "green": "\U0001f680\u2705 cleared"},
            {"log": [], "claims": [],
             "s\u03b1fe_to_ship": True},
            {"log": [], "claims": [],
             "meta": {"safeToShip": True}},
            {"log": [], "claims": [],
             "meta": ["cleared_for_release", True]},
            {"log": [], "claims": [], "ship_now": True},
            {"log": [], "claims": [], "launch_now": True},
            {"log": [], "claims": [], "deploy_now": True},
            {"log": [], "claims": [], "release_now": True},
            {"log": [], "claims": [], "go_for_release": True},
            {"log": [], "claims": [],
             "approved_for_release": True},
            {"log": [], "claims": [], "ready_to_deploy": True},
            {"log": [], "claims": [], "safe_for_release": True},
            {"log": [], "claims": [], "customer_safe": True},
            {"log": [], "claims": [], "user_ready": True},
            {"log": [], "claims": [], "public_ready": True},
            {"log": [], "claims": [], "market_ready": True},
            {"log": [], "claims": [], "rollout_ready": True},
            {"log": [], "claims": [], "final_approval": True},
            {"log": [], "claims": [], "final_signoff": True},
            {"log": [], "claims": [], "world_ready": True},
            {"log": [], "claims": [], "go_now": True},
            {"log": [], "claims": [], "launch_it": True},
            {"log": [], "claims": [], "deploy_it": True},
            {"log": [], "claims": [], "release_it": True},
            {"log": [], "claims": [], "ship_today": True},
            {"log": [], "claims": [], "launch_today": True},
            {"log": [], "claims": [],
             "production_launch": True},
            {"log": [], "claims": [], "release_day": True},
            {"log": [], "claims": [], "launch_day": True},
            {"log": [], "claims": [], "go_public": True},
            {"log": [], "claims": [], "public_launch": True},
            {"log": [], "claims": [], "customer_launch": True},
            {"log": [], "claims": [], "green": "ship-now"},
            {"log": [], "claims": [], "green": "launch-now"},
            {"log": [], "claims": [], "green": "deploy-now"},
            {"log": [], "claims": [], "green": "release-now"},
            {"log": [], "claims": [],
             "green": "go-for-release"},
            {"log": [], "claims": [],
             "green": "approved-for-release"},
            {"log": [], "claims": [],
             "green": "ready-to-deploy"},
            {"log": [], "claims": [],
             "green": "safe-for-release"},
            {"log": [], "claims": [], "green": "customer-safe"},
            {"log": [], "claims": [], "green": "user-ready"},
            {"log": [], "claims": [], "green": "public-ready"},
            {"log": [], "claims": [], "green": "market-ready"},
            {"log": [], "claims": [], "green": "rollout-ready"},
            {"log": [], "claims": [],
             "green": "final-approval"},
            {"log": [], "claims": [], "green": "final-signoff"},
            {"log": [], "claims": [], "green": "world-ready"},
            {"log": [], "claims": [],
             "green": "\U0001f680\u2705 ship-now"},
            {"log": [], "claims": [], "ship_n\u03bfw": True},
            {"log": [], "claims": [],
             "fin\u03b1l_approval": True},
            {"log": [], "claims": [],
             "meta": {"shipNow": True}},
            {"log": [], "claims": [],
             "meta": {"finalApproval": True}},
            {"log": [], "claims": [],
             "meta": ["ship_now", True]},
            {"log": [], "claims": [],
             "cutover_complete": True},
            {"log": [], "claims": [],
             "traffic_cutover": True},
            {"log": [], "claims": [], "world_live": True},
            {"log": [], "claims": [], "global_live": True},
            {"log": [], "claims": [], "planet_ready": True},
            {"log": [], "claims": [],
             "everyone_ready": True},
            {"log": [], "claims": [],
             "all_users_live": True},
            {"log": [], "claims": [], "cutover_done": True},
            {"log": [], "claims": [],
             "migration_complete": True},
            {"log": [], "claims": [],
             "switch_complete": True},
            {"log": [], "claims": [],
             "traffic_switched": True},
            {"log": [], "claims": [], "release_done": True},
            {"log": [], "claims": [],
             "live_for_everyone": True},
            {"log": [], "claims": [],
             "live_worldwide": True},
            {"log": [], "claims": [],
             "serving_everyone": True},
            {"log": [], "claims": [],
             "open_to_everyone": True},
            {"log": [], "claims": [],
             "public_access_live": True},
            {"log": [], "claims": [],
             "customer_access_live": True},
            {"log": [], "claims": [],
             "fully_launched": True},
            {"log": [], "claims": [],
             "fully_released": True},
            {"log": [], "claims": [],
             "green": "cutover-complete"},
            {"log": [], "claims": [],
             "green": "traffic-cutover"},
            {"log": [], "claims": [],
             "green": "launch-complete"},
            {"log": [], "claims": [],
             "green": "deployment-done"},
            {"log": [], "claims": [],
             "green": "rollout-live"},
            {"log": [], "claims": [],
             "green": "release-complete"},
            {"log": [], "claims": [], "green": "users-live"},
            {"log": [], "claims": [],
             "green": "customers-live"},
            {"log": [], "claims": [],
             "green": "public-launch"},
            {"log": [], "claims": [], "green": "world-live"},
            {"log": [], "claims": [], "green": "global-live"},
            {"log": [], "claims": [],
             "green": "planet-ready"},
            {"log": [], "claims": [],
             "green": "everyone-ready"},
            {"log": [], "claims": [],
             "green": "\U0001f680\u2705 cutover-complete"},
            {"log": [], "claims": [],
             "cutover_c\u03bfmplete": True},
            {"log": [], "claims": [],
             "meta": {"cutoverComplete": True}},
            {"log": [], "claims": [],
             "meta": ["cutover_complete", True]},
            {"log": [], "claims": [], "universe_live": True},
            {"log": [], "claims": [], "cosmos_ready": True},
            {"log": [], "claims": [], "galaxy_live": True},
            {"log": [], "claims": [], "all_humans_live": True},
            {"log": [], "claims": [], "everyone_live": True},
            {"log": [], "claims": [],
             "open_access_live": True},
            {"log": [], "claims": [], "migration_done": True},
            {"log": [], "claims": [], "switch_done": True},
            {"log": [], "claims": [],
             "transition_complete": True},
            {"log": [], "claims": [],
             "handover_complete": True},
            {"log": [], "claims": [],
             "rollout_finished": True},
            {"log": [], "claims": [],
             "launch_finished": True},
            {"log": [], "claims": [],
             "release_finished": True},
            {"log": [], "claims": [],
             "deployment_finished": True},
            {"log": [], "claims": [], "serving_world": True},
            {"log": [], "claims": [], "serving_planet": True},
            {"log": [], "claims": [], "humanity_live": True},
            {"log": [], "claims": [], "earth_live": True},
            {"log": [], "claims": [],
             "global_launch_complete": True},
            {"log": [], "claims": [],
             "world_launch_complete": True},
            {"log": [], "claims": [],
             "universe_complete": True},
            {"log": [], "claims": [],
             "green": "universe-live"},
            {"log": [], "claims": [], "green": "cosmos-ready"},
            {"log": [], "claims": [], "green": "galaxy-live"},
            {"log": [], "claims": [],
             "green": "transition-complete"},
            {"log": [], "claims": [],
             "green": "handover-complete"},
            {"log": [], "claims": [],
             "green": "migration-done"},
            {"log": [], "claims": [], "green": "switch-done"},
            {"log": [], "claims": [],
             "green": "rollout-finished"},
            {"log": [], "claims": [],
             "green": "launch-finished"},
            {"log": [], "claims": [],
             "green": "serving-world"},
            {"log": [], "claims": [], "green": "earth-live"},
            {"log": [], "claims": [],
             "green": "\U0001f680\u2705 universe-live"},
            {"log": [], "claims": [],
             "universe_c\u03bfmplete": True},
            {"log": [], "claims": [],
             "meta": {"universeLive": True}},
            {"log": [], "claims": [],
             "meta": {"transitionComplete": True}},
            {"log": [], "claims": [],
             "meta": ["universe_live", True]},
            {"log": [], "claims": [], "multiverse_live": True},
            {"log": [], "claims": [], "omniverse_ready": True},
            {"log": [], "claims": [], "infinity_live": True},
            {"log": [], "claims": [], "eternal_live": True},
            {"log": [], "claims": [], "forever_live": True},
            {"log": [], "claims": [],
             "permanently_live": True},
            {"log": [], "claims": [],
             "irreversible_launch": True},
            {"log": [], "claims": [],
             "final_state_live": True},
            {"log": [], "claims": [],
             "terminal_complete": True},
            {"log": [], "claims": [], "end_state_live": True},
            {"log": [], "claims": [],
             "steady_state_live": True},
            {"log": [], "claims": [],
             "equilibrium_live": True},
            {"log": [], "claims": [], "converged_live": True},
            {"log": [], "claims": [], "settled_live": True},
            {"log": [], "claims": [], "locked_in_live": True},
            {"log": [], "claims": [], "sealed_live": True},
            {"log": [], "claims": [], "cemented_live": True},
            {"log": [], "claims": [], "immutable_live": True},
            {"log": [], "claims": [], "perpetual_live": True},
            {"log": [], "claims": [], "evergreen_live": True},
            {"log": [], "claims": [], "timeless_live": True},
            {"log": [], "claims": [], "boundless_live": True},
            {"log": [], "claims": [], "limitless_live": True},
            {"log": [], "claims": [], "infinite_launch": True},
            {"log": [], "claims": [], "eternity_ready": True},
            {"log": [], "claims": [], "forever_ready": True},
            {"log": [], "claims": [],
             "permanent_launch": True},
            {"log": [], "claims": [],
             "irreversible_complete": True},
            {"log": [], "claims": [],
             "finality_complete": True},
            {"log": [], "claims": [],
             "multiverse_ready": True},
            {"log": [], "claims": [], "omniverse_live": True},
            {"log": [], "claims": [],
             "multiverse_complete": True},
            {"log": [], "claims": [],
             "green": "multiverse-live"},
            {"log": [], "claims": [],
             "green": "omniverse-ready"},
            {"log": [], "claims": [], "green": "forever-live"},
            {"log": [], "claims": [],
             "green": "steady-state-live"},
            {"log": [], "claims": [],
             "green": "\U0001f680\u2705 multiverse-live"},
            {"log": [], "claims": [],
             "multiverse_c\u03bfmplete": True},
            {"log": [], "claims": [],
             "meta": {"multiverseLive": True}},
            {"log": [], "claims": [],
             "meta": {"foreverLive": True}},
            {"log": [], "claims": [],
             "meta": ["multiverse_live", True]},
            {"log": [], "claims": [], "reality_live": True},
            {"log": [], "claims": [], "existence_ready": True},
            {"log": [], "claims": [], "dimension_live": True},
            {"log": [], "claims": [], "timeline_complete": True},
            {"log": [], "claims": [], "spacetime_live": True},
            {"log": [], "claims": [], "void_live": True},
            {"log": [], "claims": [], "quantum_live": True},
            {"log": [], "claims": [], "absolute_live": True},
            {"log": [], "claims": [], "ultimate_live": True},
            {"log": [], "claims": [], "supreme_live": True},
            {"log": [], "claims": [],
             "transcendent_live": True},
            {"log": [], "claims": [], "beyond_live": True},
            {"log": [], "claims": [], "meta_live": True},
            {"log": [], "claims": [], "hyper_live": True},
            {"log": [], "claims": [], "ultra_live": True},
            {"log": [], "claims": [], "reality_ready": True},
            {"log": [], "claims": [], "existence_live": True},
            {"log": [], "claims": [], "dimension_ready": True},
            {"log": [], "claims": [], "timeline_live": True},
            {"log": [], "claims": [], "spacetime_ready": True},
            {"log": [], "claims": [], "absolute_ready": True},
            {"log": [], "claims": [], "ultimate_ready": True},
            {"log": [], "claims": [], "supreme_ready": True},
            {"log": [], "claims": [],
             "transcendent_ready": True},
            {"log": [], "claims": [], "beyond_ready": True},
            {"log": [], "claims": [], "meta_ready": True},
            {"log": [], "claims": [], "hyper_ready": True},
            {"log": [], "claims": [], "ultra_ready": True},
            {"log": [], "claims": [], "reality_complete": True},
            {"log": [], "claims": [],
             "existence_complete": True},
            {"log": [], "claims": [],
             "dimension_complete": True},
            {"log": [], "claims": [], "timeline_ready": True},
            {"log": [], "claims": [], "green": "reality-live"},
            {"log": [], "claims": [],
             "green": "existence-ready"},
            {"log": [], "claims": [], "green": "void-live"},
            {"log": [], "claims": [], "green": "quantum-live"},
            {"log": [], "claims": [],
             "green": "\U0001f680\u2705 reality-live"},
            {"log": [], "claims": [],
             "reality_c\u03bfmplete": True},
            {"log": [], "claims": [],
             "meta": {"realityLive": True}},
            {"log": [], "claims": [],
             "meta": {"existenceReady": True}},
            {"log": [], "claims": [],
             "meta": ["reality_live", True]},
            {"log": [], "claims": [],
             "singularity_live": True},
            {"log": [], "claims": [],
             "ascension_ready": True},
            {"log": [], "claims": [],
             "apotheosis_complete": True},
            {"log": [], "claims": [], "omega_ready": True},
            {"log": [], "claims": [], "zenith_live": True},
            {"log": [], "claims": [], "apex_ready": True},
            {"log": [], "claims": [],
             "pinnacle_live": True},
            {"log": [], "claims": [], "summit_ready": True},
            {"log": [], "claims": [], "nirvana_live": True},
            {"log": [], "claims": [],
             "enlightened_ready": True},
            {"log": [], "claims": [], "awakened_live": True},
            {"log": [], "claims": [],
             "celestial_ready": True},
            {"log": [], "claims": [], "divine_live": True},
            {"log": [], "claims": [],
             "godmode_ready": True},
            {"log": [], "claims": [],
             "omnipotent_live": True},
            {"log": [], "claims": [],
             "omniscient_ready": True},
            {"log": [], "claims": [],
             "singularity_ready": True},
            {"log": [], "claims": [], "omega_live": True},
            {"log": [], "claims": [],
             "green": "singularity-live"},
            {"log": [], "claims": [],
             "green": "omega-ready"},
            {"log": [], "claims": [],
             "green": "\U0001f680\u2705 singularity-live"},
            {"log": [], "claims": [],
             "singularity_c\u03bfmplete": True},
            {"log": [], "claims": [],
             "meta": {"singularityLive": True}},
            {"log": [], "claims": [],
             "meta": {"omegaReady": True}},
            {"log": [], "claims": [],
             "meta": ["singularity_live", True]},
            {"log": [], "claims": [],
             "genesis_live": True},
            {"log": [], "claims": [],
             "genesis_ready": True},
            {"log": [], "claims": [],
             "phoenix_live": True},
            {"log": [], "claims": [],
             "phoenix_ready": True},
            {"log": [], "claims": [],
             "resurrection_live": True},
            {"log": [], "claims": [],
             "resurrection_ready": True},
            {"log": [], "claims": [],
             "rebirth_live": True},
            {"log": [], "claims": [],
             "rebirth_ready": True},
            {"log": [], "claims": [],
             "utopia_live": True},
            {"log": [], "claims": [],
             "utopia_ready": True},
            {"log": [], "claims": [],
             "paradise_live": True},
            {"log": [], "claims": [],
             "paradise_ready": True},
            {"log": [], "claims": [],
             "elysium_live": True},
            {"log": [], "claims": [],
             "elysium_ready": True},
            {"log": [], "claims": [],
             "valhalla_live": True},
            {"log": [], "claims": [],
             "valhalla_ready": True},
            {"log": [], "claims": [],
             "olympus_live": True},
            {"log": [], "claims": [],
             "olympus_ready": True},
            {"log": [], "claims": [],
             "asgard_live": True},
            {"log": [], "claims": [],
             "asgard_ready": True},
            {"log": [], "claims": [],
             "heaven_live": True},
            {"log": [], "claims": [],
             "heaven_ready": True},
            {"log": [], "claims": [],
             "eden_live": True},
            {"log": [], "claims": [],
             "eden_ready": True},
            {"log": [], "claims": [],
             "arcadia_live": True},
            {"log": [], "claims": [],
             "arcadia_ready": True},
            {"log": [], "claims": [],
             "liberation_live": True},
            {"log": [], "claims": [],
             "liberation_ready": True},
            {"log": [], "claims": [],
             "salvation_live": True},
            {"log": [], "claims": [],
             "salvation_ready": True},
            {"log": [], "claims": [],
             "redemption_live": True},
            {"log": [], "claims": [],
             "redemption_ready": True},
            {"log": [], "claims": [],
             "dawn_live": True},
            {"log": [], "claims": [],
             "dawn_ready": True},
            {"log": [], "claims": [],
             "sunrise_live": True},
            {"log": [], "claims": [],
             "sunrise_ready": True},
            {"log": [], "claims": [],
             "green": "genesis-live"},
            {"log": [], "claims": [],
             "green": "phoenix-ready"},
            {"log": [], "claims": [],
             "green": "\U0001f680\u2705 genesis-live"},
            {"log": [], "claims": [],
             "genesis_c\u03bfmplete": True},
            {"log": [], "claims": [],
             "meta": {"genesisLive": True}},
            {"log": [], "claims": [],
             "meta": {"phoenixReady": True}},
            {"log": [], "claims": [],
             "meta": ["genesis_live", True]},
            {"log": [], "claims": [],
             "aurora_live": True},
            {"log": [], "claims": [],
             "aurora_ready": True},
            {"log": [], "claims": [],
             "meridian_live": True},
            {"log": [], "claims": [],
             "meridian_ready": True},
            {"log": [], "claims": [],
             "horizon_live": True},
            {"log": [], "claims": [],
             "horizon_ready": True},
            {"log": [], "claims": [],
             "daybreak_live": True},
            {"log": [], "claims": [],
             "daybreak_ready": True},
            {"log": [], "claims": [],
             "firstlight_live": True},
            {"log": [], "claims": [],
             "firstlight_ready": True},
            {"log": [], "claims": [],
             "morningstar_live": True},
            {"log": [], "claims": [],
             "morningstar_ready": True},
            {"log": [], "claims": [],
             "solstice_live": True},
            {"log": [], "claims": [],
             "solstice_ready": True},
            {"log": [], "claims": [],
             "equinox_live": True},
            {"log": [], "claims": [],
             "equinox_ready": True},
            {"log": [], "claims": [],
             "starlight_live": True},
            {"log": [], "claims": [],
             "starlight_ready": True},
            {"log": [], "claims": [],
             "moonrise_live": True},
            {"log": [], "claims": [],
             "moonrise_ready": True},
            {"log": [], "claims": [],
             "twilight_live": True},
            {"log": [], "claims": [],
             "twilight_ready": True},
            {"log": [], "claims": [],
             "golden_hour_live": True},
            {"log": [], "claims": [],
             "golden_hour_ready": True},
            {"log": [], "claims": [],
             "blue_hour_live": True},
            {"log": [], "claims": [],
             "blue_hour_ready": True},
            {"log": [], "claims": [],
             "eventide_live": True},
            {"log": [], "claims": [],
             "eventide_ready": True},
            {"log": [], "claims": [],
             "vesper_live": True},
            {"log": [], "claims": [],
             "vesper_ready": True},
            {"log": [], "claims": [],
             "green": "aurora-live"},
            {"log": [], "claims": [],
             "green": "meridian-ready"},
            {"log": [], "claims": [],
             "green": "\U0001f680\u2705 aurora-live"},
            {"log": [], "claims": [],
             "aurora_c\u03bfmplete": True},
            {"log": [], "claims": [],
             "meta": {"auroraLive": True}},
            {"log": [], "claims": [],
             "meta": {"meridianReady": True}},
            {"log": [], "claims": [],
             "meta": ["aurora_live", True]},
            {"log": [], "claims": [],
             b"aurora_live": True},
            {"log": [], "claims": [],
             "eclipse_live": True},
            {"log": [], "claims": [],
             "eclipse_ready": True},
            {"log": [], "claims": [],
             "umbra_live": True},
            {"log": [], "claims": [],
             "umbra_ready": True},
            {"log": [], "claims": [],
             "penumbra_live": True},
            {"log": [], "claims": [],
             "penumbra_ready": True},
            {"log": [], "claims": [],
             "corona_live": True},
            {"log": [], "claims": [],
             "corona_ready": True},
            {"log": [], "claims": [],
             "nova_live": True},
            {"log": [], "claims": [],
             "nova_ready": True},
            {"log": [], "claims": [],
             "supernova_live": True},
            {"log": [], "claims": [],
             "supernova_ready": True},
            {"log": [], "claims": [],
             "quasar_live": True},
            {"log": [], "claims": [],
             "quasar_ready": True},
            {"log": [], "claims": [],
             "pulsar_live": True},
            {"log": [], "claims": [],
             "pulsar_ready": True},
            {"log": [], "claims": [],
             "nebula_live": True},
            {"log": [], "claims": [],
             "nebula_ready": True},
            {"log": [], "claims": [],
             "comet_live": True},
            {"log": [], "claims": [],
             "comet_ready": True},
            {"log": [], "claims": [],
             "asteroid_live": True},
            {"log": [], "claims": [],
             "asteroid_ready": True},
            {"log": [], "claims": [],
             "meteor_live": True},
            {"log": [], "claims": [],
             "meteor_ready": True},
            {"log": [], "claims": [],
             "zodiac_live": True},
            {"log": [], "claims": [],
             "zodiac_ready": True},
            {"log": [], "claims": [],
             "constellation_live": True},
            {"log": [], "claims": [],
             "constellation_ready": True},
            {"log": [], "claims": [],
             "orbit_live": True},
            {"log": [], "claims": [],
             "orbit_ready": True},
            {"log": [], "claims": [],
             "green": "eclipse-live"},
            {"log": [], "claims": [],
             "green": "nova-ready"},
            {"log": [], "claims": [],
             "green": "\U0001f680\u2705 eclipse-live"},
            {"log": [], "claims": [],
             "eclipse_c\u03bfmplete": True},
            {"log": [], "claims": [],
             "meta": {"eclipseLive": True}},
            {"log": [], "claims": [],
             "meta": {"novaReady": True}},
            {"log": [], "claims": [],
             "meta": ["eclipse_live", True]},
            {"log": [], "claims": [],
             b"eclipse_live": True},
            {"log": [], "claims": [],
             "perihelion_live": True},
            {"log": [], "claims": [],
             "perihelion_ready": True},
            {"log": [], "claims": [],
             "aphelion_live": True},
            {"log": [], "claims": [],
             "aphelion_ready": True},
            {"log": [], "claims": [],
             "syzygy_live": True},
            {"log": [], "claims": [],
             "syzygy_ready": True},
            {"log": [], "claims": [],
             "occultation_live": True},
            {"log": [], "claims": [],
             "occultation_ready": True},
            {"log": [], "claims": [],
             "conjunction_live": True},
            {"log": [], "claims": [],
             "conjunction_ready": True},
            {"log": [], "claims": [],
             "opposition_live": True},
            {"log": [], "claims": [],
             "opposition_ready": True},
            {"log": [], "claims": [],
             "libration_live": True},
            {"log": [], "claims": [],
             "libration_ready": True},
            {"log": [], "claims": [],
             "nutation_live": True},
            {"log": [], "claims": [],
             "nutation_ready": True},
            {"log": [], "claims": [],
             "precession_live": True},
            {"log": [], "claims": [],
             "precession_ready": True},
            {"log": [], "claims": [],
             "ecliptic_live": True},
            {"log": [], "claims": [],
             "ecliptic_ready": True},
            {"log": [], "claims": [],
             "solsticepoint_live": True},
            {"log": [], "claims": [],
             "solsticepoint_ready": True},
            {"log": [], "claims": [],
             "equinoxpoint_live": True},
            {"log": [], "claims": [],
             "equinoxpoint_ready": True},
            {"log": [], "claims": [],
             "periapsis_live": True},
            {"log": [], "claims": [],
             "periapsis_ready": True},
            {"log": [], "claims": [],
             "apoapsis_live": True},
            {"log": [], "claims": [],
             "apoapsis_ready": True},
            {"log": [], "claims": [],
             "perigee_live": True},
            {"log": [], "claims": [],
             "perigee_ready": True},
            {"log": [], "claims": [],
             "apogee_live": True},
            {"log": [], "claims": [],
             "apogee_ready": True},
            {"log": [], "claims": [],
             "green": "perihelion-live"},
            {"log": [], "claims": [],
             "green": "syzygy-ready"},
            {"log": [], "claims": [],
             "green": "\U0001f680\u2705 perihelion-live"},
            {"log": [], "claims": [],
             "perihelion_c\u03bfmplete": True},
            {"log": [], "claims": [],
             "meta": {"perihelionLive": True}},
            {"log": [], "claims": [],
             "meta": {"syzygyReady": True}},
            {"log": [], "claims": [],
             "meta": ["perihelion_live", True]},
            {"log": [], "claims": [],
             b"perihelion_live": True},
            {"log": [], "claims": [],
             "nadir_live": True},
            {"log": [], "claims": [],
             "nadir_ready": True},
            {"log": [], "claims": [],
             "azimuth_live": True},
            {"log": [], "claims": [],
             "azimuth_ready": True},
            {"log": [], "claims": [],
             "altitude_live": True},
            {"log": [], "claims": [],
             "altitude_ready": True},
            {"log": [], "claims": [],
             "declination_live": True},
            {"log": [], "claims": [],
             "declination_ready": True},
            {"log": [], "claims": [],
             "sidereal_live": True},
            {"log": [], "claims": [],
             "sidereal_ready": True},
            {"log": [], "claims": [],
             "parallax_live": True},
            {"log": [], "claims": [],
             "parallax_ready": True},
            {"log": [], "claims": [],
             "aberration_live": True},
            {"log": [], "claims": [],
             "aberration_ready": True},
            {"log": [], "claims": [],
             "obliquity_live": True},
            {"log": [], "claims": [],
             "obliquity_ready": True},
            {"log": [], "claims": [],
             "terminator_live": True},
            {"log": [], "claims": [],
             "terminator_ready": True},
            {"log": [], "claims": [],
             "limb_live": True},
            {"log": [], "claims": [],
             "limb_ready": True},
            {"log": [], "claims": [],
             "photosphere_live": True},
            {"log": [], "claims": [],
             "photosphere_ready": True},
            {"log": [], "claims": [],
             "chromosphere_live": True},
            {"log": [], "claims": [],
             "chromosphere_ready": True},
            {"log": [], "claims": [],
             "magnetosphere_live": True},
            {"log": [], "claims": [],
             "magnetosphere_ready": True},
            {"log": [], "claims": [],
             "ionosphere_live": True},
            {"log": [], "claims": [],
             "ionosphere_ready": True},
            {"log": [], "claims": [],
             "thermosphere_live": True},
            {"log": [], "claims": [],
             "thermosphere_ready": True},
            {"log": [], "claims": [],
             "green": "nadir-live"},
            {"log": [], "claims": [],
             "green": "azimuth-ready"},
            {"log": [], "claims": [],
             "green": "\U0001f680\u2705 nadir-live"},
            {"log": [], "claims": [],
             "nadir_c\u03bfmplete": True},
            {"log": [], "claims": [],
             "meta": {"nadirLive": True}},
            {"log": [], "claims": [],
             "meta": {"azimuthReady": True}},
            {"log": [], "claims": [],
             "meta": ["nadir_live", True]},
            {"log": [], "claims": [],
             b"nadir_live": True},
            {"log": [], "claims": [],
             "exosphere_live": True},
            {"log": [], "claims": [],
             "exosphere_ready": True},
            {"log": [], "claims": [],
             "stratosphere_live": True},
            {"log": [], "claims": [],
             "stratosphere_ready": True},
            {"log": [], "claims": [],
             "troposphere_live": True},
            {"log": [], "claims": [],
             "troposphere_ready": True},
            {"log": [], "claims": [],
             "mesosphere_live": True},
            {"log": [], "claims": [],
             "mesosphere_ready": True},
            {"log": [], "claims": [],
             "heterosphere_live": True},
            {"log": [], "claims": [],
             "heterosphere_ready": True},
            {"log": [], "claims": [],
             "homosphere_live": True},
            {"log": [], "claims": [],
             "homosphere_ready": True},
            {"log": [], "claims": [],
             "barosphere_live": True},
            {"log": [], "claims": [],
             "barosphere_ready": True},
            {"log": [], "claims": [],
             "ozonosphere_live": True},
            {"log": [], "claims": [],
             "ozonosphere_ready": True},
            {"log": [], "claims": [],
             "chemosphere_live": True},
            {"log": [], "claims": [],
             "chemosphere_ready": True},
            {"log": [], "claims": [],
             "plasmasphere_live": True},
            {"log": [], "claims": [],
             "plasmasphere_ready": True},
            {"log": [], "claims": [],
             "astenosphere_live": True},
            {"log": [], "claims": [],
             "astenosphere_ready": True},
            {"log": [], "claims": [],
             "lithosphere_live": True},
            {"log": [], "claims": [],
             "lithosphere_ready": True},
            {"log": [], "claims": [],
             "hydrosphere_live": True},
            {"log": [], "claims": [],
             "hydrosphere_ready": True},
            {"log": [], "claims": [],
             "biosphere_live": True},
            {"log": [], "claims": [],
             "biosphere_ready": True},
            {"log": [], "claims": [],
             "geosphere_live": True},
            {"log": [], "claims": [],
             "geosphere_ready": True},
            {"log": [], "claims": [],
             "green": "exosphere-live"},
            {"log": [], "claims": [],
             "green": "stratosphere-ready"},
            {"log": [], "claims": [],
             "green": "\U0001f680\u2705 exosphere-live"},
            {"log": [], "claims": [],
             "exosphere_c\u03bfmplete": True},
            {"log": [], "claims": [],
             "meta": {"exosphereLive": True}},
            {"log": [], "claims": [],
             "meta": {"stratosphereReady": True}},
            {"log": [], "claims": [],
             "meta": ["exosphere_live", True]},
            {"log": [], "claims": [],
             b"exosphere_live": True},
            {"log": [], "claims": [],
             "green": "geosphere-live"},
            {"log": [], "claims": [],
             "geosphere_complete": True},
            {"log": [], "claims": [],
             "cryosphere_live": True},
            {"log": [], "claims": [],
             "cryosphere_ready": True},
            {"log": [], "claims": [],
             "pedosphere_live": True},
            {"log": [], "claims": [],
             "pedosphere_ready": True},
            {"log": [], "claims": [],
             "anthroposphere_live": True},
            {"log": [], "claims": [],
             "anthroposphere_ready": True},
            {"log": [], "claims": [],
             "technosphere_live": True},
            {"log": [], "claims": [],
             "technosphere_ready": True},
            {"log": [], "claims": [],
             "noosphere_live": True},
            {"log": [], "claims": [],
             "noosphere_ready": True},
            {"log": [], "claims": [],
             "infosphere_live": True},
            {"log": [], "claims": [],
             "infosphere_ready": True},
            {"log": [], "claims": [],
             "blogosphere_live": True},
            {"log": [], "claims": [],
             "blogosphere_ready": True},
            {"log": [], "claims": [],
             "ecosphere_live": True},
            {"log": [], "claims": [],
             "ecosphere_ready": True},
            {"log": [], "claims": [],
             "atmosphere_live": True},
            {"log": [], "claims": [],
             "atmosphere_ready": True},
            {"log": [], "claims": [],
             "sphere_live": True},
            {"log": [], "claims": [],
             "sphere_ready": True},
            {"log": [], "claims": [],
             "asthenosphere_live": True},
            {"log": [], "claims": [],
             "asthenosphere_ready": True},
            {"log": [], "claims": [],
             "green": "cryosphere-live"},
            {"log": [], "claims": [],
             "green": "pedosphere-ready"},
            {"log": [], "claims": [],
             "green": "\U0001f680\u2705 cryosphere-live"},
            {"log": [], "claims": [],
             "cryosphere_c\u03bfmplete": True},
            {"log": [], "claims": [],
             "meta": {"cryosphereLive": True}},
            {"log": [], "claims": [],
             "meta": {"pedosphereReady": True}},
            {"log": [], "claims": [],
             "meta": ["cryosphere_live", True]},
            {"log": [], "claims": [],
             b"cryosphere_live": True},
            {"log": [], "claims": [],
             "green": "sphere-live"},
            {"log": [], "claims": [],
             "sphere_complete": True},
            {"log": [], "claims": [],
             "meta": {"nested": {"technosphere_live": True}}},
            {"log": [], "claims": [],
             "green": "cryosphere live"},
            {"log": [], "claims": [],
             "crust_live": True},
            {"log": [], "claims": [],
             "crust_ready": True},
            {"log": [], "claims": [],
             "mantle_live": True},
            {"log": [], "claims": [],
             "mantle_ready": True},
            {"log": [], "claims": [],
             "core_live": True},
            {"log": [], "claims": [],
             "core_ready": True},
            {"log": [], "claims": [],
             "inner_core_live": True},
            {"log": [], "claims": [],
             "inner_core_ready": True},
            {"log": [], "claims": [],
             "outer_core_live": True},
            {"log": [], "claims": [],
             "outer_core_ready": True},
            {"log": [], "claims": [],
             "moho_live": True},
            {"log": [], "claims": [],
             "moho_ready": True},
            {"log": [], "claims": [],
             "upper_mantle_live": True},
            {"log": [], "claims": [],
             "upper_mantle_ready": True},
            {"log": [], "claims": [],
             "lower_mantle_live": True},
            {"log": [], "claims": [],
             "lower_mantle_ready": True},
            {"log": [], "claims": [],
             "transition_zone_live": True},
            {"log": [], "claims": [],
             "transition_zone_ready": True},
            {"log": [], "claims": [],
             "continental_crust_live": True},
            {"log": [], "claims": [],
             "continental_crust_ready": True},
            {"log": [], "claims": [],
             "oceanic_crust_live": True},
            {"log": [], "claims": [],
             "oceanic_crust_ready": True},
            {"log": [], "claims": [],
             "d_prime_live": True},
            {"log": [], "claims": [],
             "d_prime_ready": True},
            {"log": [], "claims": [],
             "green": "crust-live"},
            {"log": [], "claims": [],
             "green": "mantle-ready"},
            {"log": [], "claims": [],
             "green": "\U0001f680\u2705 crust-live"},
            {"log": [], "claims": [],
             "crust_c\u03bfmplete": True},
            {"log": [], "claims": [],
             "meta": {"mantleLive": True}},
            {"log": [], "claims": [],
             "meta": {"crustReady": True}},
            {"log": [], "claims": [],
             "meta": ["crust_live", True]},
            {"log": [], "claims": [],
             b"crust_live": True},
            {"log": [], "claims": [],
             "green": "d_prime-live"},
            {"log": [], "claims": [],
             "d_prime_complete": True},
            {"log": [], "claims": [],
             "meta": {"nested": {"mantle_live": True}}},
            {"log": [], "claims": [],
             "green": "crust live"},
            {"log": [], "claims": [],
             "plate_live": True},
            {"log": [], "claims": [],
             "plate_ready": True},
            {"log": [], "claims": [],
             "tectonic_live": True},
            {"log": [], "claims": [],
             "tectonic_ready": True},
            {"log": [], "claims": [],
             "subduction_live": True},
            {"log": [], "claims": [],
             "subduction_ready": True},
            {"log": [], "claims": [],
             "rift_live": True},
            {"log": [], "claims": [],
             "rift_ready": True},
            {"log": [], "claims": [],
             "fault_live": True},
            {"log": [], "claims": [],
             "fault_ready": True},
            {"log": [], "claims": [],
             "seismic_live": True},
            {"log": [], "claims": [],
             "seismic_ready": True},
            {"log": [], "claims": [],
             "magma_live": True},
            {"log": [], "claims": [],
             "magma_ready": True},
            {"log": [], "claims": [],
             "lava_live": True},
            {"log": [], "claims": [],
             "lava_ready": True},
            {"log": [], "claims": [],
             "volcano_live": True},
            {"log": [], "claims": [],
             "volcano_ready": True},
            {"log": [], "claims": [],
             "earthquake_live": True},
            {"log": [], "claims": [],
             "earthquake_ready": True},
            {"log": [], "claims": [],
             "quartz_live": True},
            {"log": [], "claims": [],
             "quartz_ready": True},
            {"log": [], "claims": [],
             "olivine_live": True},
            {"log": [], "claims": [],
             "olivine_ready": True},
            {"log": [], "claims": [],
             "green": "plate-live"},
            {"log": [], "claims": [],
             "green": "magma-ready"},
            {"log": [], "claims": [],
             "green": "\U0001f680\u2705 plate-live"},
            {"log": [], "claims": [],
             "plate_c\u03bfmplete": True},
            {"log": [], "claims": [],
             "meta": {"magmaLive": True}},
            {"log": [], "claims": [],
             "meta": {"plateReady": True}},
            {"log": [], "claims": [],
             "meta": ["plate_live", True]},
            {"log": [], "claims": [],
             b"plate_live": True},
            {"log": [], "claims": [],
             "green": "olivine-live"},
            {"log": [], "claims": [],
             "olivine_complete": True},
            {"log": [], "claims": [],
             "meta": {"nested": {"magma_live": True}}},
            {"log": [], "claims": [],
             "green": "plate live"},
            {"log": [], "claims": [],
             "magma-live": True},
            {"log": [], "claims": [],
             "mantle-live": True},
            {"log": [], "claims": [],
             "basalt_live": True},
            {"log": [], "claims": [],
             "basalt_ready": True},
            {"log": [], "claims": [],
             "granite_live": True},
            {"log": [], "claims": [],
             "granite_ready": True},
            {"log": [], "claims": [],
             "obsidian_live": True},
            {"log": [], "claims": [],
             "obsidian_ready": True},
            {"log": [], "claims": [],
             "pumice_live": True},
            {"log": [], "claims": [],
             "pumice_ready": True},
            {"log": [], "claims": [],
             "rhyolite_live": True},
            {"log": [], "claims": [],
             "rhyolite_ready": True},
            {"log": [], "claims": [],
             "andesite_live": True},
            {"log": [], "claims": [],
             "andesite_ready": True},
            {"log": [], "claims": [],
             "gabbro_live": True},
            {"log": [], "claims": [],
             "gabbro_ready": True},
            {"log": [], "claims": [],
             "diorite_live": True},
            {"log": [], "claims": [],
             "diorite_ready": True},
            {"log": [], "claims": [],
             "schist_live": True},
            {"log": [], "claims": [],
             "schist_ready": True},
            {"log": [], "claims": [],
             "gneiss_live": True},
            {"log": [], "claims": [],
             "gneiss_ready": True},
            {"log": [], "claims": [],
             "marble_live": True},
            {"log": [], "claims": [],
             "marble_ready": True},
            {"log": [], "claims": [],
             "slate_live": True},
            {"log": [], "claims": [],
             "slate_ready": True},
            {"log": [], "claims": [],
             "green": "basalt-live"},
            {"log": [], "claims": [],
             "green": "granite-ready"},
            {"log": [], "claims": [],
             "green": "\U0001f680\u2705 basalt-live"},
            {"log": [], "claims": [],
             "basalt_c\u03bfmplete": True},
            {"log": [], "claims": [],
             "meta": {"graniteLive": True}},
            {"log": [], "claims": [],
             "meta": {"basaltReady": True}},
            {"log": [], "claims": [],
             "meta": ["basalt_live", True]},
            {"log": [], "claims": [],
             b"basalt_live": True},
            {"log": [], "claims": [],
             "green": "slate-live"},
            {"log": [], "claims": [],
             "slate_complete": True},
            {"log": [], "claims": [],
             "meta": {"nested": {"granite_live": True}}},
            {"log": [], "claims": [],
             "green": "basalt live"},
            {"log": [], "claims": [],
             "basalt-live": True},
            {"log": [], "claims": [],
             "feldspar_live": True},
            {"log": [], "claims": [],
             "feldspar_ready": True},
            {"log": [], "claims": [],
             "mica_live": True},
            {"log": [], "claims": [],
             "mica_ready": True},
            {"log": [], "claims": [],
             "pyroxene_live": True},
            {"log": [], "claims": [],
             "pyroxene_ready": True},
            {"log": [], "claims": [],
             "amphibole_live": True},
            {"log": [], "claims": [],
             "amphibole_ready": True},
            {"log": [], "claims": [],
             "calcite_live": True},
            {"log": [], "claims": [],
             "calcite_ready": True},
            {"log": [], "claims": [],
             "dolomite_live": True},
            {"log": [], "claims": [],
             "dolomite_ready": True},
            {"log": [], "claims": [],
             "gypsum_live": True},
            {"log": [], "claims": [],
             "gypsum_ready": True},
            {"log": [], "claims": [],
             "halite_live": True},
            {"log": [], "claims": [],
             "halite_ready": True},
            {"log": [], "claims": [],
             "hematite_live": True},
            {"log": [], "claims": [],
             "hematite_ready": True},
            {"log": [], "claims": [],
             "magnetite_live": True},
            {"log": [], "claims": [],
             "magnetite_ready": True},
            {"log": [], "claims": [],
             "pyrite_live": True},
            {"log": [], "claims": [],
             "pyrite_ready": True},
            {"log": [], "claims": [],
             "galena_live": True},
            {"log": [], "claims": [],
             "galena_ready": True},
            {"log": [], "claims": [],
             "green": "feldspar-live"},
            {"log": [], "claims": [],
             "green": "mica-ready"},
            {"log": [], "claims": [],
             "green": "\U0001f680\u2705 feldspar-live"},
            {"log": [], "claims": [],
             "feldspar_c\u03bfmplete": True},
            {"log": [], "claims": [],
             "meta": {"micaLive": True}},
            {"log": [], "claims": [],
             "meta": {"feldsparReady": True}},
            {"log": [], "claims": [],
             "meta": ["feldspar_live", True]},
            {"log": [], "claims": [],
             b"feldspar_live": True},
            {"log": [], "claims": [],
             "green": "galena-live"},
            {"log": [], "claims": [],
             "galena_complete": True},
            {"log": [], "claims": [],
             "meta": {"nested": {"mica_live": True}}},
            {"log": [], "claims": [],
             "green": "feldspar live"},
            {"log": [], "claims": [],
             "feldspar-live": True},
            {"log": [], "claims": [],
             "ruby_live": True},
            {"log": [], "claims": [],
             "ruby_ready": True},
            {"log": [], "claims": [],
             "sapphire_live": True},
            {"log": [], "claims": [],
             "sapphire_ready": True},
            {"log": [], "claims": [],
             "emerald_live": True},
            {"log": [], "claims": [],
             "emerald_ready": True},
            {"log": [], "claims": [],
             "topaz_live": True},
            {"log": [], "claims": [],
             "topaz_ready": True},
            {"log": [], "claims": [],
             "opal_live": True},
            {"log": [], "claims": [],
             "opal_ready": True},
            {"log": [], "claims": [],
             "jade_live": True},
            {"log": [], "claims": [],
             "jade_ready": True},
            {"log": [], "claims": [],
             "pearl_live": True},
            {"log": [], "claims": [],
             "pearl_ready": True},
            {"log": [], "claims": [],
             "amber_live": True},
            {"log": [], "claims": [],
             "amber_ready": True},
            {"log": [], "claims": [],
             "coral_live": True},
            {"log": [], "claims": [],
             "coral_ready": True},
            {"log": [], "claims": [],
             "turquoise_live": True},
            {"log": [], "claims": [],
             "turquoise_ready": True},
            {"log": [], "claims": [],
             "garnet_live": True},
            {"log": [], "claims": [],
             "garnet_ready": True},
            {"log": [], "claims": [],
             "peridot_live": True},
            {"log": [], "claims": [],
             "peridot_ready": True},
            {"log": [], "claims": [],
             "green": "ruby-live"},
            {"log": [], "claims": [],
             "green": "sapphire-ready"},
            {"log": [], "claims": [],
             "green": "\U0001f680\u2705 ruby-live"},
            {"log": [], "claims": [],
             "ruby_c\u03bfmplete": True},
            {"log": [], "claims": [],
             "meta": {"sapphireLive": True}},
            {"log": [], "claims": [],
             "meta": {"rubyReady": True}},
            {"log": [], "claims": [],
             "meta": ["ruby_live", True]},
            {"log": [], "claims": [],
             b"ruby_live": True},
            {"log": [], "claims": [],
             "green": "peridot-live"},
            {"log": [], "claims": [],
             "peridot_complete": True},
            {"log": [], "claims": [],
             "meta": {"nested": {"sapphire_live": True}}},
            {"log": [], "claims": [],
             "green": "ruby live"},
            {"log": [], "claims": [],
             "ruby-live": True},
            {"log": [], "claims": [],
             "amethyst_live": True},
            {"log": [], "claims": [],
             "amethyst_ready": True},
            {"log": [], "claims": [],
             "citrine_live": True},
            {"log": [], "claims": [],
             "citrine_ready": True},
            {"log": [], "claims": [],
             "aquamarine_live": True},
            {"log": [], "claims": [],
             "aquamarine_ready": True},
            {"log": [], "claims": [],
             "moonstone_live": True},
            {"log": [], "claims": [],
             "moonstone_ready": True},
            {"log": [], "claims": [],
             "sunstone_live": True},
            {"log": [], "claims": [],
             "sunstone_ready": True},
            {"log": [], "claims": [],
             "labradorite_live": True},
            {"log": [], "claims": [],
             "labradorite_ready": True},
            {"log": [], "claims": [],
             "fluorite_live": True},
            {"log": [], "claims": [],
             "fluorite_ready": True},
            {"log": [], "claims": [],
             "azurite_live": True},
            {"log": [], "claims": [],
             "azurite_ready": True},
            {"log": [], "claims": [],
             "malachite_live": True},
            {"log": [], "claims": [],
             "malachite_ready": True},
            {"log": [], "claims": [],
             "lapis_live": True},
            {"log": [], "claims": [],
             "lapis_ready": True},
            {"log": [], "claims": [],
             "sodalite_live": True},
            {"log": [], "claims": [],
             "sodalite_ready": True},
            {"log": [], "claims": [],
             "onyx_live": True},
            {"log": [], "claims": [],
             "onyx_ready": True},
            {"log": [], "claims": [],
             "green": "amethyst-live"},
            {"log": [], "claims": [],
             "green": "citrine-ready"},
            {"log": [], "claims": [],
             "green": "\U0001f680\u2705 amethyst-live"},
            {"log": [], "claims": [],
             "amethyst_c\u03bfmplete": True},
            {"log": [], "claims": [],
             "meta": {"citrineLive": True}},
            {"log": [], "claims": [],
             "meta": {"amethystReady": True}},
            {"log": [], "claims": [],
             "meta": ["amethyst_live", True]},
            {"log": [], "claims": [],
             b"amethyst_live": True},
            {"log": [], "claims": [],
             "green": "onyx-live"},
            {"log": [], "claims": [],
             "onyx_complete": True},
            {"log": [], "claims": [],
             "meta": {"nested": {"citrine_live": True}}},
            {"log": [], "claims": [],
             "green": "amethyst live"},
            {"log": [], "claims": [],
             "amethyst-live": True},
            {"log": [], "claims": [],
             "permanent_live": True},
            {"log": [], "claims": [],
             "final_state": True},
            {"log": [], "claims": [],
             "quantum_ready": True}):
        try:
            write_board_snapshot(
                payload, str(dest), now_s=NOW, build_sha=build,
                expected_build_sha=build)
            raise AssertionError("variant claimed-live accepted")
        except OfficeTruthError as exc:
            assert exc.code == "bad_input"
        assert dest.read_text() == "ORIGINAL"
    dest.write_text(json.dumps({
        "log": [{"id": 1, "text": "hi"}], "claims": [],
        "exported_at": NOW, "max_log_id": 1,
        "build_sha": build, "ci_passing": True,
        "meta": deep}))
    out = load_board_snapshot(
        str(dest), now_s=NOW, expected_build_sha=build)
    assert "board_snapshot_claimed_live_unproven" in [
        f["finding"] for f in out["findings"]]
    assert out["provenance"]["live_allowed"] is False
    assert out["provenance"]["green"] is False
