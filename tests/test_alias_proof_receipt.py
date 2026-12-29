"""Registry m_ proof verification, guild receipt op-scoping +
stored-key rewrite, gang hq/armory/police alias hooks."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from nomorals.arena.guilds import GuildHall
from nomorals.community.group_gangs import GangRegistry
from nomorals.community.member_registry import MemberRegistry

NOW = 1_800_000_000.0
G = "telegram:-100123"


def _registry(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    reg.observe_join(G, platform="telegram", user_id="11",
                     name="Ada", phone="15550102030", at=NOW)
    reg.observe_join("whatsapp:120363@g.us", platform="whatsapp",
                     user_id="777@lid", name="Ada", at=NOW)
    reg.join_surfaces("telegram", "11", "whatsapp", "777@lid",
                      reason="claim code")
    return reg


def test_registry_proof_verifies_and_forgery_refuses(tmp_path):
    reg = _registry(tmp_path)
    proof = reg.proof_for("telegram", "11")
    assert proof.startswith("registry:m_")
    ok = reg.verify_canonical_proof(
        proof, [("telegram", "11"), ("whatsapp", "777@lid")])
    assert ok["ok"] is True
    assert reg.verify_canonical_proof(
        "registry:m_deadbeefdeadbeef",
        [("telegram", "11")])["reason"] == "proof_unknown"
    assert reg.verify_canonical_proof(
        proof, [("telegram", "99")])["reason"] == \
        "proof_surface_mismatch"
    assert reg.proof_for("telegram", "99") == ""


def test_guild_registry_proof_link(tmp_path):
    reg = _registry(tmp_path)
    hall = GuildHall(registry=reg)
    hall.grant("t", "telegram:11", 1000, name="Ada", now=NOW)
    # forged registry proof refuses, nothing linked
    bad = hall.link_member("t", "telegram:11", "lid:777",
                           proof="registry:m_deadbeefdeadbeef")
    assert bad["ok"] is False
    assert bad["reason"] == "proof_unknown"
    # unverifiable claim (no registry bound) refuses too
    bare = GuildHall()
    bare.grant("t", "telegram:11", 10, now=NOW)
    assert bare.link_member(
        "t", "telegram:11", "lid:777",
        proof=reg.proof_for("telegram", "11"))["reason"] == \
        "proof_unverifiable"
    out = hall.link_member(
        "t", "telegram:11", "lid:777",
        proof=reg.proof_for("telegram", "11"))
    assert out["ok"] is True
    hall.grant("t", "lid:777", 50, now=NOW)
    assert hall.balance("t", "telegram:11")["wallet"] == 1050


def test_guild_receipt_op_scoping():
    hall = GuildHall()
    a = hall.grant("t", "telegram:11", 100, op_id="op1", now=NOW)
    assert a["ok"] is True
    # same op+member replays exactly once
    dup = hall.grant("t", "telegram:11", 100, op_id="op1",
                     now=NOW)
    assert dup["duplicate"] is True
    assert hall.balance("t", "telegram:11")["wallet"] == 100
    # same op_id, other member: conflict, no replay, no mint
    other = hall.grant("t", "telegram:22", 100, op_id="op1",
                       now=NOW)
    assert other["ok"] is False
    assert other["reason"] == "op_id_scope_conflict"
    assert hall.balance("t", "telegram:22")["wallet"] == 0
    # same op_id, other operation: conflict
    hall.grant("t", "telegram:11", 500, now=NOW)
    founded = hall.found("t", "telegram:11", op_id="op1",
                               now=NOW)
    assert founded["ok"] is False
    assert founded["reason"] == "op_id_scope_conflict"


def test_guild_stored_key_rewrite_at_link():
    hall = GuildHall()
    hall.grant("t", "15550102030", 1000, name="Ada", now=NOW)
    t = hall.state["tenants"]["t"]
    t["sessions"]["lid:777"] = ["guild_home"]
    t["guilds"]["g1"] = {"id": "g1", "members": ["lid:777"],
                         "officers": ["lid:777"],
                         "leader": "lid:777", "treasury": 0}
    out = hall.link_member("t", "15550102030", "lid:777",
                           proof="operator_attested:integrator")
    assert out["ok"] is True
    assert "lid:777" not in t["sessions"]
    assert "15550102030" in t["sessions"]
    assert t["guilds"]["g1"]["members"] == ["15550102030"]
    assert t["guilds"]["g1"]["leader"] == "15550102030"
    assert "session" in out["rewritten"]


class _Conflict:
    def __init__(self):
        self.states = {}

    def _load_state(self, group):
        return self.states.setdefault(group, {
            "gangs": {}, "loadouts": {}, "police": {},
            "journal": []})

    def _save_state(self, group, state):
        self.states[group] = state

    def _journal(self, state, kind, now, **kw):
        state.setdefault("journal", []).append(
            {"kind": kind, **kw})

    def wanted_stars(self, group, member, state=None, now=None,
                     focus=1.0):
        return 0, 0.0, {}

    def open_bounties(self, group, state=None):
        return []

    def owner_mark(self, group, member, state=None, now=None):
        return None


def _gang(tmp_path):
    path = tmp_path / "gangs.json"
    path.write_text(json.dumps({
        "gangs": {"g1": {
            "id": "g1", "name": "Crew",
            "founder": "telegram:11", "hq_group": None,
            "chapters": {"telegram:-100": {"gang": "lg1"}},
            "roster": {
                "telegram:11": {
                    "role": "leader",
                    "platforms": {"telegram": "11",
                                  "whatsapp": "1555"}},
                "telegram:22": {
                    "role": "member",
                    "platforms": {"telegram": "22"}}}}},
        "by_name": {}, "flagship_id": None, "claims": {},
        "war_decls": {}, "war_awards": {}, "police_focus": {},
        "journal": []}))
    conflict = _Conflict()
    state = conflict._load_state("telegram:-100")
    state["gangs"]["lg1"] = {
        "id": "lg1", "global": "g1", "leader": "11",
        "officers": [], "members": ["11", "22"],
        "treasury": 5000, "armory": []}
    state["loadouts"]["11"] = [{"item": "sword"}]
    return GangRegistry(conflict=conflict, path=path), conflict


def test_gang_hq_armory_alias_hooks(tmp_path):
    reg, conflict = _gang(tmp_path)
    # leader via whatsapp alias designates HQ
    out = reg.hq_designate("g1", "telegram:-100",
                           by_person="whatsapp:1555", now=NOW)
    assert out["ok"] is True
    # vault deposit via person alias local mapping
    out = reg.hq_vault_deposit("g1", local_id="whatsapp:1555",
                               amount=100, now=NOW)
    assert out["ok"] is True and out["vault"] == 100
    # armory store: alias person + alias local, pair-checked
    out = reg.hq_armory_store(
        "g1", "telegram:-100", person="whatsapp:1555",
        local_id="telegram:11", item_id="sword", now=NOW)
    assert out["ok"] is True
    # mismatched pair refuses (22's loadout via 11's person)
    out = reg.hq_armory_draw(
        "g1", "telegram:-100", person="whatsapp:1555",
        local_id="telegram:22", item_id="sword", now=NOW)
    assert out["ok"] is False
    assert out["reason"] == "identity_mismatch"
    out = reg.hq_armory_draw(
        "g1", "telegram:-100", person="whatsapp:1555",
        local_id="11", item_id="sword", now=NOW)
    assert out["ok"] is True


def test_gang_police_alias_hooks(tmp_path):
    reg, conflict = _gang(tmp_path)
    out = reg.police_set_stars(
        "telegram:-100", "telegram:22", 3,
        by_person="whatsapp:1555", now=NOW)
    assert out["ok"] is True
    state = conflict.states["telegram:-100"]
    marks = state["police"]["owner_marks"]
    assert marks["22"]["stars"] == 3
    assert marks["22"]["by"] == "telegram:11"
    view = reg.police_view("telegram:-100", "telegram:22",
                           now=NOW)
    assert view["member"] == "22"
    out = reg.police_pardon("telegram:-100", "telegram:22",
                            by_person="whatsapp:1555", now=NOW)
    assert out["ok"] is True
    assert marks["22"]["stars"] == 0


def test_breaker_regressions(tmp_path):
    reg = _registry(tmp_path)
    hall = GuildHall(registry=reg)
    hall.grant("t", "telegram:11", 100, op_id="op1", now=NOW)
    # proof spelling evasion refused
    assert hall.link_member(
        "t", "telegram:11", "telegram:22",
        proof=" Registry:m_deadbeefdeadbeef")["ok"] is False
    # legacy unscoped receipt fails closed
    del hall.state["tenants"]["t"]["receipt_scopes"]["op1"]
    assert hall.grant("t", "telegram:22", 999, op_id="op1",
                      now=NOW)["reason"] == "op_id_scope_unknown"
    # same op/member, different amount: conflict not replay
    hall.grant("t", "telegram:11", 100, op_id="op2", now=NOW)
    assert hall.grant("t", "telegram:11", 100000, op_id="op2",
                      now=NOW)["reason"] == \
        "op_id_scope_conflict"
    assert hall.balance("t", "telegram:11")["wallet"] == 200
