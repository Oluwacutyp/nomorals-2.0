"""Cross-stack bridge: canonical identity + receipts across
septorch / devon_agent / gang / guild."""
import copy

from nomorals.core.cross_stack_bridge import (
    bridge_identity, bridge_receipt, verify_bridge_receipt)


def test_registry_m_is_the_cross_stack_join():
    keys = {bridge_identity(
        s, "local-1", registry_canonical="m_abc12345"
    )["bridge_key"] for s in
        ("septorch", "devon_agent", "gang", "guild")}
    assert len(keys) == 1
    ident = bridge_identity(
        "gang", "x", registry_canonical="m_abc12345")
    assert ident["basis"] == "registry_m"
    assert ident["cross_stack"] is True


def test_without_registry_stacks_stay_scoped_and_named():
    a = bridge_identity("septorch", "ada")
    b = bridge_identity("guild", "ada")
    assert a["bridge_key"] != b["bridge_key"]
    assert a["basis"] == "local_only"
    assert a["cross_stack"] is False
    assert bridge_identity(
        "septorch", "ada", basis="operator_attested"
    )["bridge_key"] == a["bridge_key"]


def test_malformed_registry_claim_and_basis_refuse():
    assert bridge_identity(
        "gang", "x", registry_canonical="ada"
    )["reason"] == "bridge_registry_canonical_bad"
    assert bridge_identity(
        "gang", "x", basis="registry_m"
    )["reason"] == "bridge_basis_bad"
    assert bridge_identity(
        "nope", "x")["reason"] == "bridge_stack_unknown"
    assert bridge_identity(
        "gang", "a b")["reason"] == "bridge_local_key_bad"


def test_receipt_verify_and_cross_stack_replay_refused():
    env = bridge_receipt(
        "septorch", "ada", "transfer", op_id="op1",
        detail={"amount_kobo": 500}, prev_hash="genesis")
    assert env["ok"] and "amount_kobo" not in str(env)
    assert verify_bridge_receipt(
        env, expect_stack="septorch")["ok"]
    assert verify_bridge_receipt(
        env, expect_stack="guild"
    )["reason"] == "bridge_cross_stack_replay"
    assert verify_bridge_receipt(
        env, expect_bridge_key="bridge:other"
    )["reason"] == "bridge_identity_mismatch"


def test_tamper_and_legacy_refuse_by_name():
    env = bridge_receipt("guild", "t|ada", "grant",
                         op_id="g1", detail={"n": 1})
    bad = copy.deepcopy(env)
    bad["detail_hash"] = "0" * 64
    assert verify_bridge_receipt(
        bad)["reason"] == "bridge_tampered"
    assert verify_bridge_receipt(
        {"op_id": "g1"}
    )["reason"] == "bridge_envelope_legacy_or_bad"
    unscoped = bridge_receipt("guild", "t|ada", "grant")
    unscoped["op_id"] = "late"
    # rehash so only the unscoped rule can refuse it
    from nomorals.core.cross_stack_bridge import _canon, _sha
    body = {k: v for k, v in unscoped.items()
            if k not in ("bridge_hash", "ok")}
    unscoped["bridge_hash"] = _sha(_canon(body))
    assert verify_bridge_receipt(
        unscoped)["reason"] == "bridge_op_unscoped"


def test_op_scope_conflict_vs_duplicate():
    e1 = bridge_receipt("gang", "ada", "war_declare",
                        op_id="w1", detail={"target": "g2"})
    e2 = bridge_receipt("gang", "ada", "war_declare",
                        op_id="w1", detail={"target": "g3"})
    seen = {"w1": e1["op_scope"]}
    assert verify_bridge_receipt(
        e1, seen_scopes=seen)["duplicate"] is True
    assert verify_bridge_receipt(
        e2, seen_scopes=seen
    )["reason"] == "bridge_op_scope_conflict"
    # same op_id, other stack/identity: different scope
    e3 = bridge_receipt("guild", "ada", "war_declare",
                        op_id="w1", detail={"target": "g2"})
    assert e3["op_scope"] != e1["op_scope"]


def test_septorch_and_devon_receipts_carry_bridge(tmp_path):
    from nomorals.tools import devon_agent, septorch
    sp = str(tmp_path / "sept.json")
    out = septorch.septorch_query(
        "join", player="Ada", actor="Ada", store_path=sp)
    assert out["ok"], out
    out = septorch.septorch_query(
        "link_status", player="Ada", store_path=sp)
    assert out["bridge"]["stack"] == "septorch"
    assert out["bridge"]["basis"] == "local_only"
    dp = str(tmp_path / "devon.json")
    out = devon_agent.devon_agent_query(
        action="remember", owner="Ada",
        text="dentist is Dr Ada", store_path=dp)
    assert out["ok"], out
    import json
    store = json.loads(open(dp).read())
    env = store["receipts"][-1]["bridge"]
    assert env["stack"] == "devon_agent"
    assert verify_bridge_receipt(
        env, expect_stack="devon_agent")["ok"]
    assert devon_agent.devon_agent_query(
        action="verify", owner="Ada", store_path=dp
    )["verified"] is True


def test_gang_and_guild_bridge_doors(tmp_path):
    from nomorals.arena.guilds import GuildHall
    from nomorals.community.group_gangs import GangRegistry

    class _Conflict:
        pass

    gang = GangRegistry(_Conflict(), tmp_path / "gang.json")
    ident = gang.bridge_identity("telegram:42")
    assert ident["ok"] and ident["stack"] == "gang"
    assert ident["basis"] == "local_only"
    # Caller-passed canonical is never trusted on its own:
    # no live stamp for this person, so it refuses by name
    # instead of minting the cross-stack join.
    reg = gang.bridge_identity(
        "telegram:42", registry_canonical="m_abc12345")
    assert reg == {"ok": False, "reason":
                   "registry_canonical_unverified"}
    env = gang.bridge_receipt(
        "telegram:42", "war_declare", op_id="w1",
        detail={"target": "g2"})
    assert verify_bridge_receipt(
        env, expect_stack="gang")["ok"]

    hall = GuildHall()
    hall._tenant("t1")["members"]["ada"] = {
        "name": "Ada", "wallet": 0, "guild_id": "",
        "standing": 0, "contributed_total": 0,
        "quests_done": 0, "cooldown_until": 0.0,
        "events": {}}
    gident = hall.bridge_identity("t1", "ada")
    assert gident["ok"] and gident["basis"] == "local_only"
    # tenant scoping: same member, other tenant, other key
    hall._tenant("t2")["members"]["ada"] = dict(
        hall._tenant("t1")["members"]["ada"])
    assert hall.bridge_identity(
        "t2", "ada")["bridge_key"] != gident["bridge_key"]
    genv = hall.bridge_receipt(
        "t1", "ada", "grant", op_id="g1", detail={"n": 5})
    assert verify_bridge_receipt(
        genv, expect_stack="guild")["ok"]
    # stored registry proof without a bound registry degrades
    hall._tenant("t1")["identity_links"]["lid:9"] = {
        "canonical": "ada", "proof": "registry:m_abc12345"}
    degraded = hall.bridge_identity("t1", "ada")
    assert degraded["basis"] == "tenant_link"
    assert degraded["cross_stack"] is False
    class _LiveRegistry:
        def canonical_live(self, canonical):
            return canonical
    hall.bind_registry(_LiveRegistry())
    joined = hall.bridge_identity("t1", "ada")
    assert joined["basis"] == "registry_m"
    assert joined["bridge_key"] == bridge_identity(
        "gang", "telegram:42",
        registry_canonical="m_abc12345")["bridge_key"]


def test_guild_link_proof_not_opt_in(tmp_path):
    from nomorals.arena.guilds import GuildHall
    hall = GuildHall()
    t = hall._tenant("t1")
    for k in ("ada", "lid:9"):
        t["members"][k] = {
            "name": k, "wallet": 0, "guild_id": "",
            "standing": 0, "contributed_total": 0,
            "quests_done": 0, "cooldown_until": 0.0,
            "events": {}}
    for bad in ("", "claim_code", "integrator_confirmed",
                "operator_attested:"):
        out = hall.link_member("t1", "ada", "lid:9", proof=bad)
        assert out["reason"] == "proof_required", (bad, out)
        assert not t["identity_links"]
    out = hall.link_member(
        "t1", "ada", "lid:9",
        proof="operator_attested:integrator-1")
    assert out["ok"], out
    assert hall.bridge_identity(
        "t1", "ada")["cross_stack"] is False


def test_link_remint_does_not_reset_attempt_cap(tmp_path):
    from nomorals.tools import septorch
    sp = str(tmp_path / "sept.json")
    assert septorch.septorch_query(
        "join", player="Ada", actor="Ada",
        store_path=sp)["ok"]
    for _ in range(5):
        begin = septorch.septorch_query(
            "link_begin", player="Ada", actor="Ada",
            target="whatsapp:123", store_path=sp)
        assert begin["ok"], begin
        out = septorch.septorch_query(
            "link_redeem", player="whatsapp:123",
            actor="whatsapp:123", target="Ada",
            query="ZZZZ-ZZZZ", store_path=sp)
        assert not out["ok"]
    begin = septorch.septorch_query(
        "link_begin", player="Ada", actor="Ada",
        target="whatsapp:123", store_path=sp)
    assert not begin["ok"]
    assert "does not" in begin["error"]


def test_verify_refuses_rehashed_inconsistency():
    from nomorals.core.cross_stack_bridge import _canon, _sha
    env = bridge_receipt(
        "gang", "ada", "grant", op_id="g1",
        detail={"n": 5}, registry_canonical="m_abc12345")
    assert verify_bridge_receipt(env)["ok"]
    for mut in (
            {"registry_canonical": "m_victim999"},
            {"basis": "local_only"},
            {"cross_stack": False},
            {"action": "BAD ACTION"},
            {"op_scope": "nothex"},
            {"detail_hash": "zz"},
            {"extra_field": "x"},
            {"authenticity": "keyed"}):
        forged = dict(env, **mut)
        body = {k: v for k, v in forged.items()
                if k not in ("bridge_hash", "ok")}
        forged["bridge_hash"] = _sha(_canon(body))
        out = verify_bridge_receipt(forged)
        assert out["ok"] is False, (mut, out)
        assert out["reason"] == "bridge_inconsistent"


def test_verify_seen_scopes_garbage_named():
    env = bridge_receipt(
        "gang", "ada", "grant", op_id="g1", detail={})
    for bad in ("g1", [("g1", "x")], {"g1": 5}, {5: "x"}):
        out = verify_bridge_receipt(env, seen_scopes=bad)
        assert out == {"ok": False,
                       "reason": "bridge_seen_scopes_bad"}, bad


def _gang_door(registry=None, stamp=""):
    from nomorals.community.group_gangs import GangRegistry
    gang = object.__new__(GangRegistry)
    gang._registry = registry
    entry = {"platforms": {"telegram": "42"}}
    if stamp:
        entry["registry_canonical"] = stamp
    data = {"gangs": {"g1": {"roster": {"ada": entry}}}}
    gang._load = lambda: data
    return gang


class _LiveRegistry:
    def canonical_live(self, canonical):
        return canonical if canonical in (
            "m_abc12345", "m_other999") else ""


def test_gang_door_never_trusts_caller_canonical():
    # No registry bound, no stamp: a caller string alone
    # must not mint the cross-stack registry_m join.
    gang = _gang_door()
    out = gang.bridge_identity(
        "ada", registry_canonical="m_victim99")
    assert out == {"ok": False, "reason":
                   "registry_canonical_unverified"}
    receipt = gang.bridge_receipt(
        "ada", "transfer", op_id="o1",
        registry_canonical="m_victim99")
    assert receipt["ok"] is False
    assert receipt["reason"] == (
        "registry_canonical_unverified")
    # Dead/unbound stamp degrades the same way.
    gang = _gang_door(stamp="m_abc12345")
    assert gang.bridge_identity(
        "ada", registry_canonical="m_abc12345"
    )["reason"] == "registry_canonical_unverified"
    # Someone else's live canonical is not this person's.
    gang = _gang_door(_LiveRegistry(), "m_abc12345")
    assert gang.bridge_identity(
        "ada", registry_canonical="m_other999"
    )["reason"] == "registry_canonical_unverified"


def test_gang_door_live_stamp_is_the_only_join():
    gang = _gang_door(_LiveRegistry(), "m_abc12345")
    ident = gang.bridge_identity(
        "ada", registry_canonical="m_abc12345")
    assert ident["ok"] and ident["basis"] == "registry_m"
    assert ident["cross_stack"] is True
    # No caller claim: the live stamp still joins.
    assert gang.bridge_identity("ada")["bridge_key"] == (
        ident["bridge_key"])
    receipt = gang.bridge_receipt(
        "ada", "transfer", op_id="o1")
    assert receipt["ok"] and verify_bridge_receipt(
        receipt, expect_stack="gang")["ok"]
    # No stamp, no claim: honest roster_claim, scoped.
    ident = _gang_door().bridge_identity("ada")
    assert ident["ok"] and ident["basis"] == "roster_claim"
    assert ident["cross_stack"] is False


def test_gang_door_garbage_canonical_bad_input_no_echo():
    gang = _gang_door(_LiveRegistry(), "m_abc12345")
    for bad in ("garbage!!", " m_abc12345", 12345,
                ["m_abc12345"], {"m": "m_abc12345"}):
        out = gang.bridge_identity(
            "ada", registry_canonical=bad)
        assert out == {"ok": False, "reason":
                       "bad_input: registry_canonical"}, bad
        assert "garbage" not in str(out)
