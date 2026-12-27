"""Runtime bind_registry wiring + restamp unknown-at-redeem.

Env-configured shared registry binds at register/construction
in every stack; links redeemed while the host surface was
unknown gain their verified m_ stamp via link_restamp /
restamp_person / restamp_member once the surface registers —
host-actor proof of control, stamp only from the registered
surface row, conflicts refuse by name.
"""
import json
import os


def _reg(tmp_path):
    from nomorals.community.member_registry import MemberRegistry
    return MemberRegistry(path=tmp_path / "reg.db")


def test_shared_registry_env_gated(tmp_path, monkeypatch=None):
    from nomorals.community import member_registry as mr
    old = os.environ.pop("NM_MEMBER_REGISTRY_DB", None)
    old2 = os.environ.pop("NM_BIND_MEMBER_REGISTRY", None)
    mr._SHARED_REGISTRY = None
    try:
        assert mr.shared_member_registry() is None
        os.environ["NM_MEMBER_REGISTRY_DB"] = str(
            tmp_path / "shared.db")
        a = mr.shared_member_registry()
        assert a is not None
        assert mr.shared_member_registry() is a
    finally:
        mr._SHARED_REGISTRY = None
        os.environ.pop("NM_MEMBER_REGISTRY_DB", None)
        if old is not None:
            os.environ["NM_MEMBER_REGISTRY_DB"] = old
        if old2 is not None:
            os.environ["NM_BIND_MEMBER_REGISTRY"] = old2


def test_septorch_restamp_unknown_at_redeem(tmp_path):
    from nomorals.tools import septorch
    reg = _reg(tmp_path)
    septorch._REGISTRY = None
    assert septorch.bind_registry(reg)
    sp = str(tmp_path / "sept.json")
    q = septorch.septorch_query
    assert q("join", player="Ada", actor="Ada",
             store_path=sp)["ok"]
    begin = q("link_begin", player="Ada", actor="Ada",
              target="wa:2348012345678", store_path=sp)
    out = q("link_redeem", player="wa:2348012345678",
            actor="wa:2348012345678", target="Ada",
            query=begin["code"], store_path=sp)
    assert out["ok"] and out["registry_canonical"] == "", out
    # restamp before registration refuses by name
    early = q("link_restamp", player="wa:2348012345678",
              actor="wa:2348012345678", store_path=sp)
    assert not early["ok"]
    # someone else cannot restamp Ada's link
    reg.register_member(
        "whatsapp:g1", platform="wa",
        user_id="2348012345678@s.whatsapp.net", name="Ada")
    forged = q("link_restamp", player="wa:2348012345678",
               actor="wa:9999999999", store_path=sp)
    assert not forged["ok"]
    group = q("link_restamp", player="wa:2348012345678",
              actor="wa:2348012345678", scope="group",
              store_path=sp)
    assert not group["ok"]
    done = q("link_restamp", player="wa:2348012345678",
             actor="wa:2348012345678", store_path=sp)
    assert done["ok"], done
    assert done["registry_canonical"].startswith("m_")
    assert done["bridge"]["cross_stack"] is True
    again = q("link_restamp", player="wa:2348012345678",
              actor="wa:2348012345678", store_path=sp)
    assert again["ok"] and again["deduped"] is True
    status = q("link_status", player="Ada", store_path=sp)
    assert status["bridge"]["bridge_key"] == \
        done["bridge"]["bridge_key"]
    septorch._REGISTRY = None


def test_devon_restamp_unknown_at_redeem(tmp_path):
    from nomorals.tools import devon_agent
    reg = _reg(tmp_path)
    devon_agent._REGISTRY = None
    assert devon_agent.bind_registry(reg)
    dp = str(tmp_path / "devon.json")
    q = devon_agent.devon_agent_query
    assert q(action="remember", owner="Ada",
             text="dentist is Dr Ada", store_path=dp)["ok"]
    begin = q(action="link_begin", owner="Ada",
              target="tg:42", store_path=dp)
    out = q(action="link_redeem", owner="tg:42", target="Ada",
            query=begin["code"], store_path=dp)
    assert out["ok"] and out["registry_canonical"] == "", out
    early = q(action="link_restamp", owner="tg:42",
              store_path=dp)
    assert not early["ok"]
    reg.register_member("telegram:g2", platform="telegram",
                        user_id="42", name="Ada TG")
    done = q(action="link_restamp", owner="tg:42",
             store_path=dp)
    assert done["ok"], done
    assert done["registry_canonical"].startswith("m_")
    again = q(action="link_restamp", owner="tg:42",
              store_path=dp)
    assert again["ok"] and again["deduped"] is True
    # legacy owner (not host actor) cannot restamp
    forged = q(action="link_restamp", owner="Ada",
               store_path=dp)
    assert not forged["ok"]
    devon_agent._REGISTRY = None


def test_gang_guild_restamp_and_shared_ctor(tmp_path):
    from nomorals.arena.guilds import GuildHall
    from nomorals.community import member_registry as mr
    reg = _reg(tmp_path)
    # guild: operator-attested link, then both surfaces
    # register -> restamp upgrades proof to registry:m_
    hall = GuildHall(registry=reg)
    hall._tenant("t1")["members"] = {
        "2348012345678": {}, "telegram:42": {}}
    linked = hall.link_member(
        "t1", "2348012345678", "telegram:42",
        proof="operator_attested:ada")
    assert linked["ok"], linked
    early = hall.restamp_member("t1", "2348012345678")
    assert not early["ok"]
    reg.register_member(
        "whatsapp:g1", platform="wa",
        user_id="2348012345678@s.whatsapp.net", name="Ada")
    # same person on telegram: merge surfaces via registry
    reg.register_member("telegram:g2", platform="telegram",
                        user_id="42", name="Ada TG")
    # two canonicals until merged: restamp must refuse
    split = hall.restamp_member("t1", "2348012345678")
    assert not split["ok"]
    # gang restamp: roster bound before registration
    from nomorals.community.group_gangs import GangRegistry

    class _Conflict:
        def join_gang(self, group_key, local_id, name, now=0):
            return {"ok": True}

    gang = GangRegistry(_Conflict(), tmp_path / "gang.json",
                        registry=reg)
    data = {"gangs": {"g1": {
        "id": "g1", "name": "Crew", "roster": {
            "telegram:99": {
                "platforms": {"telegram": "99"},
                "name": "Bola"}},
        "chapters": {}}},
        "by_name": {}, "flagship_id": None, "claims": {},
        "war_decls": {}, "war_awards": {},
        "police_focus": {}, "journal": []}
    (tmp_path / "gang.json").write_text(json.dumps(data))
    assert not gang.restamp_person(
        "telegram:99", now=1.0)["ok"]
    reg.register_member("telegram:g9", platform="telegram",
                        user_id="99", name="Bola")
    done = gang.restamp_person("telegram:99", now=2.0)
    assert done["ok"], done
    assert done["registry_canonical"].startswith("m_")
    assert gang.restamp_person(
        "telegram:99", now=3.0)["deduped"] is True
    # shared ctor wiring: env-configured registry binds
    old = os.environ.get("NM_MEMBER_REGISTRY_DB")
    os.environ["NM_MEMBER_REGISTRY_DB"] = str(
        tmp_path / "shared.db")
    mr._SHARED_REGISTRY = None
    try:
        hall2 = GuildHall()
        assert hall2._registry is mr.shared_member_registry()
    finally:
        mr._SHARED_REGISTRY = None
        if old is None:
            os.environ.pop("NM_MEMBER_REGISTRY_DB", None)
        else:
            os.environ["NM_MEMBER_REGISTRY_DB"] = old
