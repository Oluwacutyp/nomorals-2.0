"""Discovery operator binds seat/head/grant; advertised != ready."""

import pytest

from nomorals.agents.a2a_peer import Grant
from nomorals.agents.agent_directory import AgentDescriptor, AgentDirectory
from nomorals.agents.agent_discovery import DiscoveryError, discover_coding_peer

HEAD = "5f0d9657e75ac72053143ad6cd247b3f43b430cd"
REPO = "Oluwacutyp/nomorals-2.0"
NOW = 1000.0


def _directory(*descriptors):
    directory = AgentDirectory()
    for descriptor in descriptors:
        directory.register(descriptor)
    return directory


def _peer(agent_id="merlin", **overrides):
    fields = dict(
        agent_id=agent_id, kind="internal", capabilities={"seam_review"},
        presence="ready", last_seen_s=NOW - 10, identity_verified=True,
        source="board",
    )
    fields.update(overrides)
    return AgentDescriptor(**fields)


def _grant(holder="merlin", expires_s=NOW + 600, capabilities={"seam_review"}):
    return [Grant(grant_id="g1", issuer="owner", holder=holder,
                  authority="read_only", capabilities=capabilities,
                  expires_s=expires_s)]


def _discover(directory, **overrides):
    fields = dict(
        capability="seam_review", repo=REPO, head_sha=HEAD,
        author_id="striker", seat="seam", now_s=NOW,
        head_proofs={"merlin": {"repo": REPO, "head_sha": HEAD}},
        grants=_grant(),
    )
    fields.update(overrides)
    return discover_coding_peer(directory, **fields)


def test_ready_only_with_seat_head_and_grant_bound():
    result = _discover(_directory(_peer()))
    assert result.status == "ready"
    assert result.candidates[0]["agent_id"] == "merlin"
    assert result.candidates[0]["head_sha"] == HEAD
    assert result.to_dict()["live_allowed"] is False
    assert result.to_dict()["green"] is False


def test_author_never_discovers_themselves_for_review():
    result = _discover(
        _directory(_peer("striker")),
        head_proofs={"striker": {"repo": REPO, "head_sha": HEAD}},
        grants=_grant(holder="striker"),
    )
    assert result.status == "incomplete"
    assert ("striker", ("self_seat_refused",)) in result.exclusions


def test_never_seen_unverified_and_stale_are_incomplete():
    result = _discover(_directory(
        _peer("ghost", last_seen_s=None, identity_verified=False),
        _peer("old", last_seen_s=1.0),
    ))
    assert result.status == "incomplete"
    reasons = dict(result.exclusions)
    assert "identity_unverified" in reasons["ghost"]
    assert "stale" in reasons["old"]


def test_cross_head_proof_and_expired_grant_named():
    stale = _discover(_directory(_peer()), head_proofs={
        "merlin": {"repo": REPO, "head_sha": "0" * 40}})
    assert "head_proof_stale_head" in dict(stale.exclusions)["merlin"]
    expired = _discover(_directory(_peer()), grants=_grant(expires_s=NOW - 1))
    assert expired.status == "incomplete"
    assert any(r.startswith("grant_invalid")
               for r in dict(expired.exclusions)["merlin"])
    missing = _discover(_directory(_peer()), grants=None)
    assert "grant_missing" in dict(missing.exclusions)["merlin"]


def test_garbage_and_secret_refuse_without_echo():
    directory = _directory(_peer())
    for overrides, field in [
        ({"head_sha": "short"}, "head_sha"),
        ({"seat": "author"}, "seat"),
        ({"author_id": "bad SECRETVALUE123"}, "author_id"),
        ({"capability": "token_hunter"}, "capability"),
    ]:
        with pytest.raises(DiscoveryError) as caught:
            _discover(directory, **overrides)
        assert caught.value.code == f"bad_input:{field}"
        assert "SECRETVALUE123" not in str(caught.value)
