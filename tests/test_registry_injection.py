"""Registry injection: m_ stamping at redeem + platform union.

Septorch/devon/gang bind the member registry; link/claim
redeem stamps a verified registry canonical from the host
surface (registered surface row only), bridge identity then
joins cross-stack while bound+live, degrades honestly when
unbound.  One spelling union canons every platform alias.
"""
import json

from nomorals.core.cross_stack_bridge import (
    canon_platform, live_registry_canonical,
    registry_stamp_for_surface)


def _registry(tmp_path):
    from nomorals.community.member_registry import MemberRegistry
    reg = MemberRegistry(path=tmp_path / "reg.db")
    reg.register_member(
        "whatsapp:g1", platform="wa",
        user_id="2348012345678@s.whatsapp.net", name="Ada")
    reg.register_member(
        "telegram:g2", platform="telegram_bot",
        user_id="42", name="Ada TG")
    return reg


def test_platform_spelling_union():
    for spelling in ("tg", "telegram", "telegram_bot",
                     "telegram-bot", "telegram_user",
                     "telegram-personal", "telegram-userbot",
                     "mtproto", " Telegram "):
        assert canon_platform(spelling) == "telegram", spelling
    for spelling in ("wa", "whatsapp", "baileys", "WA"):
        assert canon_platform(spelling) == "whatsapp", spelling
    assert canon_platform("discord") == "discord"
    assert canon_platform("") == ""
    from nomorals.community.group_gangs import canon_platform as gang_canon
    from nomorals.community.member_registry import _canon_platform
    for spelling in ("telegram_bot", "mtproto", "baileys"):
        assert gang_canon(spelling) == canon_platform(spelling)
        assert _canon_platform(spelling) == canon_platform(spelling)


def test_stamp_only_from_registered_surface(tmp_path):
    reg = _registry(tmp_path)
    stamp = registry_stamp_for_surface(
        reg, "baileys", "2348012345678")
    assert stamp["registry_canonical"].startswith("m_")
    assert stamp["registry_basis"] == "registry_surface_proof+legacy_operator_attested"
    # unknown surface / no registry -> no stamp, never minted
    assert registry_stamp_for_surface(
        reg, "whatsapp", "9999999999") == {}
    assert registry_stamp_for_surface(
        None, "whatsapp", "2348012345678") == {}
    # phone knowledge alone (explicit phone, no surface row
    # for this telegram id) never stamps
    assert registry_stamp_for_surface(
        reg, "telegram", "777") == {}
    m = stamp["registry_canonical"]
    assert live_registry_canonical(reg, m) == m
    assert live_registry_canonical(None, m) == ""
    assert live_registry_canonical(reg, "m_forged000") == ""
    assert live_registry_canonical(reg, "ada") == ""


def test_septorch_redeem_stamps_and_bridges(tmp_path):
    from nomorals.tools import septorch
    reg = _registry(tmp_path)
    assert septorch.bind_registry(reg)
    assert septorch.bind_registry(object()) is False
    sp = str(tmp_path / "sept.json")
    q = septorch.septorch_query
    assert q("join", player="Ada", actor="Ada",
             store_path=sp)["ok"]
    begin = q("link_begin", player="Ada", actor="Ada",
              target="wa:2348012345678", store_path=sp)
    assert begin["ok"], begin
    out = q("link_redeem", player="wa:2348012345678",
            actor="wa:2348012345678", target="Ada",
            query=begin["code"], store_path=sp)
    assert out["ok"], out
    assert out["registry_canonical"].startswith("m_")
    assert out["bridge_basis"] == "registry_m"
    assert out["bridge"]["basis"] == "registry_m"
    assert out["bridge"]["cross_stack"] is True
    status = q("link_status", player="Ada", store_path=sp)
    assert status["bridge"]["bridge_key"] == \
        out["bridge"]["bridge_key"]
    # same registry person cannot stamp onto a second legacy
    assert q("join", player="Bola", actor="Bola",
             store_path=sp)["ok"]
    begin2 = q("link_begin", player="Bola", actor="Bola",
               target="whatsapp:2348012345678@s.whatsapp.net",
               store_path=sp)
    # host alias already linked under wa: spelling may refuse
    # at begin; if it begins, redeem must conflict by name
    if begin2["ok"]:
        out2 = q(
            "link_redeem",
            player="whatsapp:2348012345678@s.whatsapp.net",
            actor="whatsapp:2348012345678@s.whatsapp.net",
            target="Bola", query=begin2["code"], store_path=sp)
        assert not out2["ok"]
        assert "registry_identity_conflict" in out2["error"] \
            or "already linked" in out2["error"]


def test_devon_redeem_stamps_no_raw_sender_stored(tmp_path):
    from nomorals.tools import devon_agent
    reg = _registry(tmp_path)
    assert devon_agent.bind_registry(reg)
    dp = str(tmp_path / "devon.json")
    q = devon_agent.devon_agent_query
    assert q(action="remember", owner="Ada",
             text="dentist is Dr Ada", store_path=dp)["ok"]
    begin = q(action="link_begin", owner="Ada",
              target="tg:42", store_path=dp)
    assert begin["ok"], begin
    out = q(action="link_redeem", owner="tg:42", target="Ada",
            query=begin["code"], store_path=dp)
    assert out["ok"], out
    assert out["registry_canonical"].startswith("m_")
    assert out["bridge_basis"] == "registry_m"
    store = json.loads(open(dp).read())
    link = next(iter(store["identity_links"].values()))
    assert link["registry_canonical"] == \
        out["registry_canonical"]
    assert "42" not in json.dumps(link)
    status = q(action="link_status", owner="Ada",
               store_path=dp)
    assert status["bridge"]["basis"] == "registry_m"
    assert status["bridge"]["cross_stack"] is True
    # cross-stack: same m_ as gang/septorch bridge key
    from nomorals.core.cross_stack_bridge import bridge_identity
    assert status["bridge"]["bridge_key"] == bridge_identity(
        "gang", "x",
        registry_canonical=out["registry_canonical"]
    )["bridge_key"]


def test_unbound_redeem_stays_operator_attested(tmp_path):
    from nomorals.tools import septorch
    septorch._REGISTRY = None
    sp = str(tmp_path / "sept.json")
    q = septorch.septorch_query
    assert q("join", player="Ada", actor="Ada",
             store_path=sp)["ok"]
    begin = q("link_begin", player="Ada", actor="Ada",
              target="whatsapp:123", store_path=sp)
    out = q("link_redeem", player="whatsapp:123",
            actor="whatsapp:123", target="Ada",
            query=begin["code"], store_path=sp)
    assert out["ok"], out
    assert out["registry_canonical"] == ""
    assert out["bridge_basis"] == "operator_attested"
    assert out["bridge"]["cross_stack"] is False


def test_gang_claim_redeem_stamps(tmp_path):
    from nomorals.community.group_gangs import GangRegistry
    reg = _registry(tmp_path)

    class _Conflict:
        def join_gang(self, group_key, local_id, name, now=0):
            return {"ok": True}

    gang = GangRegistry(_Conflict(), tmp_path / "gang.json")
    assert gang.bind_registry(reg) is gang
    try:
        gang.bind_registry(object())
        raise AssertionError("rebind must refuse")
    except Exception as exc:
        assert "another" in str(exc)
    # seed a gang record + roster + claim directly (fixture)
    data = {"gangs": {"g1": {
        "id": "g1", "name": "Crew", "roster": {
            "telegram:42": {
                "platforms": {"telegram": "42"},
                "name": "Ada"}},
        "chapters": {}}},
        "by_name": {}, "flagship_id": None,
        "claims": {"CODE1234": {
            "gang": "g1", "person": "telegram:42",
            "at": 0, "expires": 9999999999}},
        "war_decls": {}, "war_awards": {},
        "police_focus": {}, "journal": []}
    (tmp_path / "gang.json").write_text(json.dumps(data))
    gang.chapter_gang = lambda record, group_key: {
        "name": "Crew", "members": []}
    out = gang.redeem_claim_code(
        "CODE1234", "wa:group1",
        local_id="2348012345678", now=100.0)
    # telegram:42 and whatsapp Ada are different registry
    # persons in the fixture -> conflict, nothing bound
    assert not out["ok"], out
    assert out["reason"] == "registry_identity_conflict"
    saved = json.loads((tmp_path / "gang.json").read_text())
    entry = saved["gangs"]["g1"]["roster"]["telegram:42"]
    assert "whatsapp" not in (entry.get("platforms") or {})
    assert "registry_canonical" not in entry


def test_gang_same_person_stamps_and_bridges(tmp_path):
    from nomorals.community.group_gangs import GangRegistry
    from nomorals.community.member_registry import MemberRegistry
    reg = MemberRegistry(path=tmp_path / "reg.db")
    reg.register_member(
        "telegram:g", platform="tg", user_id="42", name="Ada")
    # join whatsapp surface to same canonical via registry merge
    reg.register_member(
        "whatsapp:g", platform="wa",
        user_id="2348012345678@s.whatsapp.net", name="Ada")
    joined = reg.join_surfaces(
        "telegram", "42", "whatsapp",
        "2348012345678@s.whatsapp.net", reason="test")
    assert joined.get("ok") or joined.get("canonical_id"), joined

    class _Conflict:
        def join_gang(self, group_key, local_id, name, now=0):
            return {"ok": True, "gang": {"name": "Crew"}}

    gang = GangRegistry(_Conflict(), tmp_path / "gang.json",
                        registry=reg)
    data = {"gangs": {"g1": {
        "id": "g1", "name": "Crew", "roster": {
            "telegram:42": {
                "platforms": {"telegram": "42"},
                "name": "Ada"}},
        "chapters": {}}},
        "by_name": {}, "flagship_id": None,
        "claims": {"CODE1234": {
            "gang": "g1", "person": "telegram:42",
            "at": 0, "expires": 9999999999}},
        "war_decls": {}, "war_awards": {},
        "police_focus": {}, "journal": []}
    (tmp_path / "gang.json").write_text(json.dumps(data))
    gang.chapter_gang = lambda record, group_key: {
        "name": "Crew", "members": []}
    out = gang.redeem_claim_code(
        "CODE1234", "baileys:group1",
        local_id="2348012345678", now=100.0)
    assert out["ok"], out
    saved = json.loads((tmp_path / "gang.json").read_text())
    entry = saved["gangs"]["g1"]["roster"]["telegram:42"]
    assert entry["platforms"]["whatsapp"] == "2348012345678"
    assert entry["registry_canonical"].startswith("m_")
    ident = gang.bridge_identity("telegram-bot:42")
    assert ident["basis"] == "registry_m"
    assert ident["cross_stack"] is True
    # caller canonical contradicting the live stamp refuses
    bad = gang.bridge_identity(
        "telegram:42", registry_canonical="m_other0000")
    assert bad["reason"] == "registry_canonical_mismatch"
    # unbound gang degrades honestly
    gang2 = GangRegistry(_Conflict(), tmp_path / "gang.json")
    degraded = gang2.bridge_identity("telegram:42")
    assert degraded["basis"] == "roster_claim"
    assert degraded["cross_stack"] is False
