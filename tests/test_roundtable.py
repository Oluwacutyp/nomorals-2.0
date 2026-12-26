import pytest
from nomorals.agents.roundtable import RoundtableError, board_decisions, convene, run_round

DIR = [
    {"agent_id": "merlin", "authority": "operate", "capabilities": ["seam_review"], "presence": "present"},
    {"agent_id": "vrede", "authority": "operate", "capabilities": ["surface_review"], "presence": "present"},
    {"agent_id": "anu", "authority": "read_only", "capabilities": ["claim"], "presence": "present"},
    {"agent_id": "striker", "authority": "operate", "capabilities": ["breaker"], "presence": "present"},
]
REQ = {"topic": "merge order", "format": "voice_note_roundtable",
       "owner_decided_format": True, "agenda": ["merge order", "live proof"],
       "authority_ceiling": "operate"}


def test_convene_four():
    s = convene(REQ, DIR, now_s=1.0)
    assert s["verdict"] == "convened" and s["turn_order"] == ["merlin", "vrede", "anu", "striker"]
    assert s["live_call_claimed"] is False and s["session_id"].startswith("rt-")


def test_owner_must_decide_format():
    s = convene({**REQ, "owner_decided_format": False}, DIR, now_s=1.0)
    assert s["verdict"] == "pending_owner_format"


def test_live_call_named_unavailable_not_claimed():
    s = convene({**REQ, "format": "live_call"}, DIR, now_s=1.0)
    assert s["verdict"] == "format_unavailable" and s["alternatives"]


def test_above_ceiling_excluded_named_not_narrowed():
    d = DIR + [{"agent_id": "boss", "authority": "owner", "capabilities": [], "presence": "present"}]
    s = convene(REQ, d, now_s=1.0)
    assert "boss" not in s["turn_order"]
    assert any(e["reason"] == "above_authority_ceiling" for e in s["excluded"])


def test_absent_and_missing_invitee_named():
    d = [dict(x, presence="gone") if x["agent_id"] == "anu" else x for x in DIR]
    s = convene({**REQ, "invitees": ["merlin", "vrede", "anu", "ghost"]}, d, now_s=1.0)
    reasons = {e["agent_id"]: e["reason"] for e in s["excluded"]}
    assert reasons["anu"] == "not_present" and reasons["ghost"] == "not_in_directory"


def test_cannot_convene_explains():
    s = convene(REQ, DIR[:1], now_s=1.0)
    assert s["verdict"] == "cannot_convene" and s["seated"] == ["merlin"]


def test_garbage_typed():
    with pytest.raises(RoundtableError):
        convene({**REQ, "agenda": []}, DIR, now_s=1.0)
    with pytest.raises(RoundtableError):
        convene("nope", DIR, now_s=1.0)
    with pytest.raises(RoundtableError):
        convene({**REQ, "authority_ceiling": "owner"}, DIR, now_s=1.0)


def test_round_turn_order_and_voice_transcript():
    s = convene(REQ, DIR, now_s=1.0)
    r = run_round(s, [
        {"speaker": "striker", "agenda_item": "merge order", "kind": "voice_note",
         "audio_ref": "a.ogg", "transcript": "61 first"},
        {"speaker": "merlin", "agenda_item": "merge order", "text": "agree"},
        {"speaker": "merlin", "agenda_item": "merge order", "text": "again"},
        {"speaker": "ghost", "agenda_item": "merge order", "text": "boo"},
        {"speaker": "vrede", "agenda_item": "off", "text": "x"},
    ])
    assert [a["speaker"] for a in r["accepted"]] == ["merlin", "striker"]
    assert {x["reason"] for x in r["refused"]} == {"duplicate_in_round", "unknown_speaker", "off_agenda"}
    assert r["silent"] == ["vrede", "anu"] and r["verdict"] == "round_incomplete"


def test_voice_note_missing_transcript_named_not_invented():
    s = convene(REQ, DIR, now_s=1.0)
    r = run_round(s, [{"speaker": "merlin", "agenda_item": "live proof",
                       "kind": "voice_note", "audio_ref": "b.ogg"}])
    assert r["accepted"][0]["transcript_missing"] is True
    assert r["accepted"][0]["transcript"] is None


def test_board_decisions_quorum_dissent():
    s = convene(REQ, DIR, now_s=1.0)
    b = board_decisions(s, [
        {"title": "61 first", "votes": {"merlin": "support", "vrede": "support",
                                        "striker": "support", "anu": "oppose"}},
        {"title": "skip CI", "votes": {"merlin": "support"}},
    ])
    assert b["decided"] == 1 and b["no_decision"] == 1
    assert b["board_entries"][0]["dissent"] == ["anu"]
    assert b["board_entries"][1]["quorum"] == 3
    assert all(e["board_id"].startswith("dec-") for e in b["board_entries"])


def test_required_capability_filter():
    s = convene({**REQ, "required_capability": "seam_review"}, DIR, now_s=1.0)
    assert s["verdict"] == "cannot_convene"
    assert any(e["reason"] == "missing_capability" for e in s["excluded"])
