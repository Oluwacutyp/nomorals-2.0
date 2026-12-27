"""3D office slice3: registry/HTTP door + board/GitHub adapter."""
from __future__ import annotations

import json

import pytest

from nomorals.agents.office_feed import adapt_feed, board_events
from nomorals.agents.office_truth import OfficeTruthError
from nomorals.tools.office import office, office_query

NOW = 1_800_000_000.0
ROSTER = [{"agent_id": "striker"}, {"agent_id": "merlin"}]
LOG = [
    {"id": 660, "actorName": "annabellemaddy649@gmail.com",
     "createdAt": NOW - 300,
     "text": "striker CLAIM office slice3 main 87f7e2a4"},
    {"id": 661, "actorName": "annabellemaddy649@gmail.com",
     "createdAt": NOW - 60,
     "text": "striker office LANDED 87f7e2a4 open0"},
]


def _floor(**kw):
    out = office(action="floor", roster=json.dumps(ROSTER),
                 board_log=json.dumps(LOG), now_s=NOW, **kw)
    assert out["ok"], out
    return out


def test_board_feed_proven_desk_animated_relayer_separate():
    out = _floor()
    rooms = {r["agent_id"]: r for r in out["floor"]["rooms"]}
    assert rooms["striker"]["state"] == "working"
    assert rooms["striker"]["animated"] is True
    assert rooms["striker"]["receipt"]["relayed_by"] == \
        "annabellemaddy649@gmail.com"
    assert rooms["striker"]["receipt"]["performer"] == "striker"
    assert rooms["merlin"]["state"] == "unknown"
    assert rooms["merlin"]["animated"] is False


def test_asserted_busy_line_manufactures_no_proof():
    log = [{"id": 1, "createdAt": NOW - 10,
            "text": "merlin is busy working hard"}]
    out = office(action="floor", roster=json.dumps(ROSTER),
                 board_log=json.dumps(log), now_s=NOW)
    rooms = {r["agent_id"]: r for r in out["floor"]["rooms"]}
    assert rooms["merlin"]["animated"] is False
    assert rooms["merlin"]["state"] == "unknown"
    assert out["adapter_findings"]


def test_sender_spoof_refused_by_name_no_echo():
    log = [dict(LOG[0], performer="merlin")]
    out = office(action="floor", roster=json.dumps(ROSTER),
                 board_log=json.dumps(log), now_s=NOW)
    assert out["ok"] is False
    assert out["error_kind"] == "bad_input"
    assert "performer" in out["error"]
    out = office_query({"action": "floor", "sender": "merlin"})
    assert out["ok"] is False and "sender" in out["error"]


def test_github_commit_mapped_login_only():
    commits = [{"sha": "87f7e2a4" + "0" * 32,
                "author": {"login": "Oluwacutyp"},
                "commit": {"message": "office LANDED",
                           "author": {"date": NOW - 30}}}]
    out = office(action="floor", roster=json.dumps(ROSTER),
                 board_log=json.dumps(LOG[:1]),
                 github_commits=json.dumps(commits),
                 login_map=json.dumps({"Oluwacutyp": "striker"}),
                 now_s=NOW)
    rooms = {r["agent_id"]: r for r in out["floor"]["rooms"]}
    assert rooms["striker"]["state"] == "working"
    out = office(action="floor", roster=json.dumps(ROSTER),
                 github_commits=json.dumps(commits),
                 login_map=json.dumps({"someone": "merlin"}),
                 now_s=NOW)
    assert {"head_sha": commits[0]["sha"],
            "finding": "unmapped_login"} in out["adapter_findings"]
    rooms = {r["agent_id"]: r for r in out["floor"]["rooms"]}
    assert rooms["striker"]["animated"] is False


def test_walk_inspect_html_and_empty_named():
    out = office(action="walk", roster=json.dumps(ROSTER),
                 board_log=json.dumps(LOG), agent_id="striker",
                 now_s=NOW)
    assert out["walk"]["state"] == "working"
    assert [p["at"] for p in out["walk"]["path"]][0] == "corridor"
    out = office(action="inspect", roster=json.dumps(ROSTER),
                 agent_id="merlin", now_s=NOW)
    assert out["inspect"]["state"] == "unknown"
    assert {"finding": "no_feed_evidence"} in \
        out["adapter_findings"]
    out = office(action="html", roster=json.dumps(ROSTER),
                 board_log=json.dumps(LOG), now_s=NOW)
    assert out["animated_desks"] == ["striker"]
    assert "desk animated" in out["html"]


def test_garbage_and_secret_refused_no_echo():
    out = office(action="floor", board_log="{not json")
    assert out["ok"] is False and out["field"] == "board_log"
    log = [{"id": 1, "createdAt": NOW,
            "text": "striker CLAIM api_key=supersecretvalue "
                    "87f7e2a4"}]
    out = office(action="floor", roster=json.dumps(ROSTER),
                 board_log=json.dumps(log), now_s=NOW)
    assert out["ok"] is False
    assert "supersecretvalue" not in json.dumps(out)
    with pytest.raises(OfficeTruthError):
        board_events(ROSTER, [{"id": "x", "createdAt": NOW,
                               "text": "striker CLAIM 87f7e2a4"}])
    adapted = adapt_feed(ROSTER)
    assert adapted["events"] == []
    assert {"finding": "no_feed_evidence"} in adapted["findings"]


def test_status_and_unknown_action():
    assert office(action="status")["ok"] is True
    out = office(action="teleport")
    assert out["ok"] is False and out["field"] == "action"
    out = office_query({"action": "floor", "bogus": "1"})
    assert out["ok"] is False and "bogus" in out["error"]
