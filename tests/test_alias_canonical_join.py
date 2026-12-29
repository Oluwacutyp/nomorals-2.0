"""Alias resolution + member_registry canonical join.

Septorch bridge pattern carried to the remaining stacks:
legacy/canonical record untouched, host alias resolves at
entry, conflicts refuse by name, nothing merged or minted.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from nomorals.arena.guilds import GuildHall
from nomorals.community.group_gangs import GangRegistry
from nomorals.community.member_registry import MemberRegistry
from nomorals.tools.devon_agent import devon_agent

NOW = 1_800_000_000.0
G = "telegram:-100123"


def test_registry_canonical_for_is_read_only(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    assert reg.canonical_for("telegram", "nope") == ""
    join = reg.identity_join("telegram", "nope")
    assert join["found"] is False
    # read door created nothing: still unknown, no membership
    assert reg.canonical_for("telegram", "nope") == ""
    assert reg.members(G) == []


def test_registry_identity_join_surfaces_and_memberships(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    reg.observe_join(G, platform="telegram", user_id="11",
                     name="Ada", at=NOW)
    reg.observe_join("whatsapp:120363@g.us", platform="whatsapp",
                     user_id="15550102030@s.whatsapp.net",
                     name="Ada", phone="15550102030", at=NOW)
    # phone strong key joins whatsapp surface to same canonical
    # only if the telegram sighting carried the phone; here it
    # did not, so join explicitly (confirmed path)
    out = reg.join_surfaces(
        "telegram", "11", "whatsapp",
        "15550102030@s.whatsapp.net", reason="claim code")
    assert out["ok"] and out["merged"] is True
    join = reg.identity_join(
        "whatsapp", "15550102030@s.whatsapp.net")
    assert join["found"] is True
    assert {s["platform"] for s in join["surfaces"]} == {
        "telegram", "whatsapp"}
    assert {m["group_key"] for m in join["memberships"]} == {
        G, "whatsapp:120363@g.us"}
    # dropped surface follows merged_into to the same canonical
    assert reg.canonical_for("telegram", "11") == \
        join["canonical_id"]
    # phone never rendered in the join
    assert "15550102030" not in json.dumps(
        {k: v for k, v in join.items() if k != "surfaces"})


def test_registry_join_surfaces_unknown_refuses(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    reg.observe_join(G, platform="telegram", user_id="11",
                     name="Ada", at=NOW)
    out = reg.join_surfaces("telegram", "11", "telegram", "99")
    assert out["ok"] is False
    assert out["keep_found"] is True
    assert out["drop_found"] is False
    assert reg.canonical_for("telegram", "99") == ""


def test_registry_lid_never_phone_joins(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    reg.observe_join(G, platform="whatsapp",
                     user_id="15550102030@s.whatsapp.net",
                     name="Ada", at=NOW)
    # a LID with the same digits is a different namespace
    assert reg.canonical_for(
        "whatsapp", "15550102030@lid") == ""


def _gang_registry(tmp_path):
    path = tmp_path / "gangs.json"
    path.write_text(json.dumps({
        "gangs": {"g1": {
            "id": "g1", "name": "Crew", "founder": "telegram:11",
            "chapters": {},
            "roster": {
                "telegram:11": {
                    "role": "leader",
                    "platforms": {"telegram": "11",
                                  "whatsapp": "1555"}},
                "telegram:22": {
                    "role": "member",
                    "platforms": {"telegram": "22"}},
            }}},
        "by_name": {}, "flagship_id": None, "claims": {},
        "war_decls": {}, "war_awards": {}, "police_focus": {},
        "journal": []}))
    return GangRegistry(conflict=None, path=path)


def test_gang_alias_resolves_everywhere(tmp_path):
    reg = _gang_registry(tmp_path)
    assert reg.resolve_person("whatsapp:1555") == "telegram:11"
    assert reg.resolve_person("telegram-bot:11") == "telegram:11"
    assert reg.resolve_person("telegram:99") == "telegram:99"
    assert [r["id"] for r in reg.memberships("whatsapp:1555")] \
        == ["g1"]
    assert reg.officer_holds("whatsapp:1555") == ["g1"]
    assert reg.person_for("whatsapp:120363@g.us", "1555") == \
        "telegram:11"
    out = reg.set_role("g1", by_person="whatsapp:1555",
                       person="telegram:22", role="officer",
                       now=NOW)
    assert out["ok"] is True
    assert reg.officer_holds("telegram:22") == ["g1"]


def test_guild_alias_resolves_and_nonempty_refuses():
    hall = GuildHall()
    hall.grant("t", "15550102030@s.whatsapp.net", 1000,
               name="Ada", now=NOW)
    out = hall.link_member("t", "15550102030", "lid:777",
                           proof="operator_attested:registry_join")
    assert out["ok"] is True
    # alias grant lands on the canonical wallet, no second record
    hall.grant("t", "lid:777", 50, now=NOW)
    bal = hall.balance("t", "lid:777")
    assert bal["wallet"] == 1050
    assert hall.balance("t", "15550102030")["wallet"] == 1050
    # already linked refuses
    assert hall.link_member(
        "t", "15550102030", "telegram:11")["ok"] is False
    # nonempty alias refuses by name
    hall.grant("t", "telegram:99", 10, name="Bo", now=NOW)
    hall.grant("t", "telegram:88", 10, name="Cy", now=NOW)
    out = hall.link_member("t", "telegram:88", "telegram:99",
                           proof="operator_attested:test")
    assert out["ok"] is False
    assert out["reason"] == "alias_nonempty"
    # post-link activity blocks unlink (no laundering)
    assert hall.unlink_member("t", "lid:777")["ok"] is False
    # chain link refuses
    assert hall.link_member(
        "t", "telegram:88", "15550102030")["ok"] is False


def test_devon_agent_link_bridge(tmp_path):
    store = str(tmp_path / "agent.json")

    def call(**kw):
        kw.setdefault("store_path", store)
        return devon_agent(**kw)

    call(action="remember", owner="ada-legacy",
         text="dentist is Dr Ada")
    begin = call(action="link_begin", owner="ada-legacy",
                 target="telegram:11")
    assert begin["ok"] is True
    code = begin["code"]
    # wrong code refused, not echoed
    bad = call(action="link_redeem", owner="telegram:11",
               target="ada-legacy", query="XXXX-XXXX")
    assert bad["ok"] is False and "XXXX" not in str(bad)
    out = call(action="link_redeem", owner="telegram:11",
               target="ada-legacy", query=code)
    assert out["ok"] is True
    # host alias now reads the legacy record
    rec = call(action="recall", owner="telegram:11",
               query="dentist")
    assert "Dr Ada" in str(rec)
    status = call(action="link_status", owner="telegram:11")
    assert status["linked"] is True and status["alias"] is True
    # group link refused
    assert call(action="link_begin", owner="ada-legacy",
                target="whatsapp:1555",
                scope="group")["ok"] is False
    # post-link activity blocks unlink
    call(action="remember", owner="telegram:11",
         text="passport in drawer")
    assert call(action="link_unlink",
                owner="telegram:11")["ok"] is False


def test_devon_agent_link_nonempty_host_refuses(tmp_path):
    store = str(tmp_path / "agent.json")

    def call(**kw):
        kw.setdefault("store_path", store)
        return devon_agent(**kw)

    call(action="remember", owner="ada-legacy", text="x note")
    call(action="remember", owner="telegram:11", text="y note")
    assert call(action="link_begin", owner="ada-legacy",
                target="telegram:11")["ok"] is False
