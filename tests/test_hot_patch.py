"""Hot-patch organ: ticket->diagnose->patch->gate->test->shadow
->canary->live reload->health->promote/rollback, tag user."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nomorals.tools.hot_patch import (  # noqa: E402
    format_hot_patch_query, hot_patch, hot_patch_is_write)


def _run(tmp_path, **kw):
    return hot_patch(store_path=str(tmp_path / "hp.json"), **kw)


def _ticket(tmp_path, organ="septorch", user="ada", **kw):
    t = _run(tmp_path, action="ticket", user=user, organ=organ,
             symptom=kw.pop("symptom", "bulk quantity x50 blocked"),
             requirement=kw.pop("requirement", {"quantity": 50}),
             op_id=kw.pop("op_id", "t1"), **kw)
    assert t["ok"], t
    return t["ticket_id"]


def _propose(tmp_path, tid, patch=None, op_id="p1"):
    return _run(tmp_path, action="propose", ticket_id=tid,
                patch=patch or [{"param": "quantity_cap",
                                 "value": 50}], op_id=op_id)


def test_full_pipeline_live_no_restart_tagged(tmp_path):
    tid = _ticket(tmp_path)
    d = _run(tmp_path, action="diagnose", ticket_id=tid)
    assert d["param"] == "quantity_cap" and d["current"] == 10
    assert _propose(tmp_path, tid)["gate"]["radius"] == "low"
    assert _run(tmp_path, action="test", ticket_id=tid)["ok"]
    assert _run(tmp_path, action="shadow", ticket_id=tid)["ok"]
    c = _run(tmp_path, action="canary", ticket_id=tid)
    assert c["author_excluded"] is True
    r = _run(tmp_path, action="reload", ticket_id=tid,
             confirm=True, op_id="r1")
    assert r["state"] == "promoted"
    assert r["restart_required"] is False
    assert r["generation"] == 2 and r["probes"] == [True] * 3
    assert r["params"]["quantity_cap"] == 50
    assert r["tag"]["tag_user"] == "ada"
    assert r["tag"]["audience"] == "dm"
    assert r["tag"]["diff_included"] is False
    again = _run(tmp_path, action="tag", ticket_id=tid)
    assert again["deduped"] is True
    assert "no restart" in format_hot_patch_query(r)


def test_high_radius_disguised_as_typo_refused(tmp_path):
    for organ in ("registry", "policy", "auth", "money",
                  "hot_patch", "unknown_organ"):
        tid = _ticket(tmp_path, organ=organ, op_id=f"t-{organ}")
        _propose(tmp_path, tid, op_id=f"p-{organ}")
        g = _run(tmp_path, action="gate", ticket_id=tid)
        assert g["gate"]["radius"] == "high", organ
        assert g["gate"]["route"] == "pr_reviewer_ci"
        assert not _run(tmp_path, action="test",
                        ticket_id=tid)["ok"]


def test_high_param_secret_code_oversized_refused(tmp_path):
    cases = [
        [{"param": "auth_token", "value": "x"}],
        [{"param": "message", "value": "ghp_" + "a" * 24}],
        [{"param": "message", "value": "eval(1)"}],
        [{"param": "quantity_cap", "value": 99999}],
        [{"param": "quantity_cap", "value": True}],
        [{"param": "quantity_cap", "value": 50}] * 6,
        [{"param": "../registry", "value": 1}],
    ]
    for i, patch in enumerate(cases):
        tid = _ticket(tmp_path, op_id=f"t{i}")
        _propose(tmp_path, tid, patch=patch, op_id=f"p{i}")
        g = _run(tmp_path, action="gate", ticket_id=tid)
        assert g["gate"]["radius"] == "high", patch
        assert "ghp_" not in str(g)


def test_no_repro_no_promote_and_stage_order(tmp_path):
    tid = _ticket(tmp_path, requirement={"quantity": 5})
    _propose(tmp_path, tid)
    out = _run(tmp_path, action="test", ticket_id=tid)
    assert not out["ok"] and "no repro" in out["error"]
    tid2 = _ticket(tmp_path, op_id="t2")
    _propose(tmp_path, tid2, op_id="p2")
    assert not _run(tmp_path, action="canary",
                    ticket_id=tid2)["ok"]
    assert not _run(tmp_path, action="reload", ticket_id=tid2,
                    confirm=True, op_id="r2")["ok"]
    assert not _run(tmp_path, action="reload", ticket_id=tid2,
                    confirm="yes", op_id="r3")["ok"]


def test_exactly_once_op_id_fingerprint_conflict(tmp_path):
    tid = _ticket(tmp_path)
    a = _propose(tmp_path, tid, op_id="same")
    b = _propose(tmp_path, tid, op_id="same")
    assert b["deduped"] is True
    assert a["patch_hash"] == b["patch_hash"]
    c = _propose(tmp_path, tid,
                 patch=[{"param": "quantity_cap", "value": 60}],
                 op_id="same")
    assert not c["ok"] and c["error_kind"] == "conflict"


def test_rollback_manual_and_stale_rejected(tmp_path):
    tid = _ticket(tmp_path)
    _propose(tmp_path, tid)
    for stage in ("test", "shadow", "canary"):
        assert _run(tmp_path, action=stage, ticket_id=tid)["ok"]
    assert _run(tmp_path, action="reload", ticket_id=tid,
                confirm=True, op_id="r1")["ok"]
    rb = _run(tmp_path, action="rollback", ticket_id=tid,
              op_id="rb1")
    assert rb["state"] == "rolled_back"
    assert rb["params"]["quantity_cap"] == 10
    assert rb["generation"] == 1
    # denylisted patch cannot re-propose
    tid2 = _ticket(tmp_path, op_id="t2")
    out = _propose(tmp_path, tid2, op_id="p2")
    assert not out["ok"] and "denylisted" in out["error"]
    # stale rollback rejected (generation no longer live-bound)
    assert not _run(tmp_path, action="rollback", ticket_id=tid,
                    op_id="rb2")["ok"]


def test_secret_ticket_refused_not_echoed(tmp_path):
    out = _run(tmp_path, action="ticket", user="ada",
               organ="septorch",
               symptom="broken ghp_" + "b" * 24, op_id="s1")
    assert not out["ok"] and "ghp_" not in str(out)


def test_group_tag_redacted_dm_never_group(tmp_path):
    tid = _ticket(tmp_path, scope="group")
    _propose(tmp_path, tid)
    for stage in ("test", "shadow", "canary"):
        assert _run(tmp_path, action=stage, ticket_id=tid)["ok"]
    r = _run(tmp_path, action="reload", ticket_id=tid,
             confirm=True, op_id="r1")
    assert r["tag"]["audience"] == "group_redacted"
    assert r["tag"]["diff_included"] is False


def test_benchmark_chain_and_write_gate(tmp_path):
    b = _run(tmp_path, action="benchmark")
    assert b["ok"] and b["passed"] == b["total"]
    assert b["fixture"] is True and b["live"] is False
    assert b["gating_authorized"] is False
    tid = _ticket(tmp_path)
    _propose(tmp_path, tid)
    assert _run(tmp_path, action="verify_chain")["chain_ok"]
    assert hot_patch_is_write("reload")
    assert not hot_patch_is_write("health")
    st = _run(tmp_path, action="status")
    assert "registry" in st["high_radius_never_hot_patch"]
