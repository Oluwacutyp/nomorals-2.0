import json
import os
from types import SimpleNamespace

from nomorals.immune.query import (
    format_immune_query, immune_is_write, immune_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = immune_query("status", root=root)
    assert out["ok"] and out["stats"]["antibodies_active"] == 0
    assert out["stats"]["corpus_exemplars"] > 0
    assert "revoke-only" in out["stats"]["constitution"]
    assert "capability identical" in out["stats"]["profile"]
    actions = immune_query("actions", root=root, limit=2)
    assert actions["total"] == 41 and len(actions["items"]) == 2
    assert "Immune actions" in format_immune_query(actions)
    specialists = immune_query("specialists", root=root, limit=3)
    assert specialists["total"] == 14
    assert len(specialists["items"]) == 3 and specialists["has_more"]
    caps = immune_query("capabilities", root=root)
    assert caps["specialists"] == 14
    antibodies = immune_query("antibodies", root=root, **WHO)
    assert antibodies["ok"] and antibodies["total"] == 0
    gate = immune_query("gate", root=root, **WHO)
    assert gate["ok"] and gate["gate"]["samples"] == 0
    assert "store_path" not in json.dumps(gate)
    assert not os.path.exists(tmp_path / "home")
    assert immune_is_write("scan")
    assert immune_is_write("disarm")
    assert not immune_is_write("antibodies")
    assert not immune_is_write(123)


def test_antibody_lifecycle_and_scan(tmp_path):
    root = str(tmp_path)
    made = immune_query("antibody_add", root=root,
                        pattern=r"hijack\w*",
                        reason="owner vetting", **WHO)
    assert made["ok"], made
    assert "tenant-secret" not in json.dumps(made)
    assert "alice-secret" not in json.dumps(made)
    antibody_id = made["antibody"]["id"]
    listed = immune_query("antibodies", root=root, kind="active",
                          **WHO)
    assert listed["total"] == 1
    tested = immune_query("test_pattern", root=root,
                          pattern=r"hijack\w*", **WHO)
    assert tested["ok"] and tested["fires_on_self"] is False
    scan = immune_query("scan", root=root,
                        text="a hijacker appears", **WHO)
    assert scan["ok"] and len(scan["antibody_hits"]) == 1
    fp = immune_query("mark_fp", root=root,
                      antibody_id=antibody_id,
                      reason="benign in context", **WHO)
    assert fp["ok"] and fp["antibody"]["status"] == "probation"
    promoted = immune_query("antibody_promote", root=root,
                            antibody_id=antibody_id, **WHO)
    assert promoted["ok"]
    assert promoted["antibody"]["status"] == "active"
    retired = immune_query("antibody_retire", root=root,
                           antibody_id=antibody_id,
                           reason="superseded", **WHO)
    assert retired["ok"]
    missing = immune_query("antibody_promote", root=root,
                           antibody_id="nope-nope", **WHO)
    assert not missing["ok"] and missing["error_kind"] == "not_found"
    observations = immune_query("observations", root=root, **WHO)
    assert observations["total"] >= 1


def test_thymus_rejection_and_owner_report_only(tmp_path):
    root = str(tmp_path)
    # A pattern firing on the self-corpus is rejected by name.
    rejected = immune_query("antibody_add", root=root,
                            pattern=r".*",
                            reason="match everything", **WHO)
    assert not rejected["ok"]
    assert rejected["error_kind"] == "refused"
    assert immune_query("antibodies", root=root,
                        **WHO)["total"] == 0
    arrest = immune_query("arrest", root=root,
                          process_id="owner-task", **WHO)
    assert arrest["ok"] and "report-only" in arrest["reply"]
    assert "owner-task" not in json.dumps(arrest["receipt"])


def test_police_fever_drift_casefile_session(tmp_path):
    root = str(tmp_path)
    quarantined = immune_query("quarantine", root=root,
                               artifact="suspicious blob", **WHO)
    assert quarantined["ok"] and quarantined["vault"] == 1
    assert "suspicious blob" not in json.dumps(quarantined)
    disarm = immune_query("disarm", root=root, grant_id="g-1",
                          **WHO)
    assert not disarm["ok"]
    assert disarm["error_kind"] == "unavailable"
    assert "not performed" in disarm["error"]
    assert "g-1" not in json.dumps(disarm)
    arrest = immune_query("arrest", root=root, process_id="p-1",
                          system=True, **WHO)
    assert not arrest["ok"]
    assert arrest["error_kind"] == "unavailable"
    fever = immune_query("fever_start", root=root,
                         reason="looking into a runaway",
                         seconds=60, **WHO)
    assert fever["ok"] and fever["fever"]["active"] is True
    assert immune_query("fever", root=root,
                        **WHO)["fever"]["active"] is True
    ended = immune_query("fever_end", root=root, resolved=True,
                         **WHO)
    assert ended["ok"] and ended["fever"]["resolved"] is True
    drift = immune_query("drift_add", root=root, tokens=0,
                         spawned=0, grants=0, errors=0, **WHO)
    assert drift["ok"]  # falsy-zero metrics are real data
    case = immune_query("casefile_add", root=root,
                        text="evidence note", **WHO)
    assert case["ok"] and case["casefile_id"]
    sealed = immune_query("casefile_seal", root=root,
                          casefile_id=case["casefile_id"][:8],
                          **WHO)
    assert sealed["ok"]
    receipts = immune_query("receipts", root=root, **WHO)
    assert receipts["total"] >= 3


def test_gate_probe_and_corpus_harvest(tmp_path):
    root = str(tmp_path)
    probe = immune_query("gate_probe", root=root, spawned=0,
                         growth=0, **WHO)
    assert probe["ok"] and probe["gate"]["learned"] is False
    assert probe["gate"]["action"] == "report_only"
    corpus = immune_query("corpus", root=root, **WHO)
    assert corpus["ok"] and corpus["exemplars"] > 0
    harvest = immune_query("corpus_harvest", root=root, **WHO)
    assert harvest["ok"] and harvest["harvest"]["added"] == 0
    feeds = immune_query("feeds", root=root, **WHO)
    assert feeds["ok"]
    assert "not evaluated" in feeds["feeds"]["failure_ledger"]
    pathogens = immune_query("pathogens", root=root, limit=3,
                             **WHO)
    assert pathogens["ok"] and pathogens["total"] == 9
    rungs = immune_query("rungs", root=root, **WHO)
    assert rungs["total"] == 7
    assert "revoke-only" in rungs["constitution"]


def test_validation_before_store_touch(tmp_path):
    root = str(tmp_path / "home")
    for fields in (
            {"pattern": "x", "reason": 123},
            {"pattern": "x", "reason": "r", "system": "false"},
            {"pattern": "x", "reason": "r", "workers": -1},
            {"pattern": "x", "reason": "r", "limit": "2"},
            {"pattern": "x", "reason": "r", "bogus": 1},
            {"pattern": ["bare"], "reason": "r"}):
        out = immune_query("antibody_add", root=root, **WHO,
                           **fields)
        assert not out["ok"], fields
        assert out["error_kind"] == "bad_input"
    for fields in ({"seconds": "60"},
                   {"seconds": True},
                   {"seconds": 0},
                   {"seconds": -5}):
        out = immune_query("fever_start", root=root, reason="r",
                           **WHO, **fields)
        assert not out["ok"] and out["error_kind"] == "bad_input"
    unscoped = immune_query("antibodies", root=root)
    assert not unscoped["ok"]
    assert unscoped["error_kind"] == "bad_input"
    bad_kind = immune_query("antibodies", root=root, kind="bogus",
                            **WHO)
    assert not bad_kind["ok"]
    assert not os.path.exists(tmp_path / "home")


def test_command_plain_words(tmp_path):
    root = str(tmp_path)
    immune_query("antibody_add", root=root, pattern=r"hijack\w*",
                 reason="owner vetting", **WHO)
    listed = immune_query("command", root=root,
                          text="immune antibodies list", **WHO)
    assert listed["ok"] and listed["total"] == 1
    status = immune_query("command", root=root,
                          text="immune status")
    assert status["ok"] and status["stats"]["antibodies_active"] == 1
    scan = immune_query("command", root=root,
                        text="immune scan a hijacker", **WHO)
    assert scan["ok"] and len(scan["antibody_hits"]) == 1
    junk = immune_query("command", root=root,
                        text="frobnicate everything", **WHO)
    assert not junk["ok"] and junk["error_kind"] == "bad_input"


def test_corrupt_and_symlink_store_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    (home / "data").mkdir(parents=True)
    db = home / "data" / "immune-antibodies.json"
    db.write_bytes(b"not json at all")
    out = immune_query("antibodies", root=str(home), **WHO)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert "antibodies" in out["error"]
    # Never emptied, never quarantine-renamed at this surface.
    assert db.read_bytes() == b"not json at all"
    assert not list((home / "data").glob("*.corrupt-*"))
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    out = immune_query("antibodies", root=str(link), **WHO)
    assert not out["ok"] and out["error_kind"] == "refused"
    assert str(link) not in json.dumps(out)


def test_endpoint_get_post_honesty(tmp_path, monkeypatch):
    from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    service = object.__new__(DevonEndpoints)

    def request(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = service.h_devon_immune(
        request("GET", query={"action": "specialists",
                              "limit": "2"}))
    assert status == 200
    data = json.loads(raw)
    assert data["total"] == 14 and "items" not in data
    assert "reply" not in data
    for query in ({"action": "antibodies"},
                  {"action": "scan"},
                  {"action": "status", "tenant_id": "t"},
                  {"action": "status", "pattern": "x"},
                  {"action": "status", "limit": "false"}):
        try:
            service.h_devon_immune(request("GET", query=query))
        except HttpError as exc:
            assert exc.status == 400
        else:  # pragma: no cover
            raise AssertionError(query)
    status, _ctype, raw = service.h_devon_immune(request(
        "POST", body={"action": "antibody_add",
                      "pattern": r"hijack\w*",
                      "reason": "owner vetting", **WHO}))
    assert status == 200
    assert "tenant-secret" not in raw.decode()
    assert str(tmp_path) not in raw.decode()
