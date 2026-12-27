"""IdentityStore LID-as-phone fix + bare/JID/LID bridge.

A LID's digits are an opaque id, never a phone: registering
``2348012345678@lid`` must not auto-merge with the human whose
number is 2348012345678, and legacy rows poisoned by the old
derivation are scrubbed on load.  Bare / phone-JID / LID
surfaces join only through the attested bridge doors.
"""
import json


def _store(tmp_path, name="identities.json"):
    from nomorals.social.identity import IdentityStore
    return IdentityStore(path=str(tmp_path / name))


def test_lid_never_phone_merges(tmp_path):
    store = _store(tmp_path)
    human = store.register(
        "whatsapp", "2348012345678@s.whatsapp.net",
        display_name="Ada")
    lid = store.register(
        "whatsapp", "2348012345678@lid", display_name="Ghost")
    assert lid.person_id != human.person_id
    assert lid.identities[0].phone == ""
    assert store.find_by_phone("+2348012345678").person_id == \
        human.person_id
    # group / broadcast / bare / foreign numeric ids neither
    for platform, sid in (
            ("whatsapp", "2348012345678@g.us"),
            ("whatsapp", "2348012345678@broadcast"),
            ("whatsapp", "2348012345678"),
            ("telegram", "2348012345678"),
            ("discord", "2348012345678")):
        other = store.register(platform, sid)
        assert other.person_id != human.person_id, (platform, sid)
        assert other.identities[-1].phone == ""


def test_phone_jid_and_explicit_still_link(tmp_path):
    store = _store(tmp_path)
    human = store.register(
        "wa", "2348012345678:3@c.us", display_name="Ada")
    # device + @c.us canon to one surface
    again = store.register(
        "whatsapp", "2348012345678@s.whatsapp.net")
    assert again.person_id == human.person_id
    assert human.identities[0].phone == "2348012345678"
    assert human.identities[0].phone_source == "whatsapp_jid"
    # explicit international contact share links
    tg = store.register(
        "telegram", "424242",
        phone="+234 801 234 5678",
        phone_provenance="explicit_contact_share")
    assert tg.person_id == human.person_id
    # bare phone= claim is discarded, never stored/merged
    bare = store.register("telegram", "555555",
                          phone="2348012345678")
    assert bare.person_id != human.person_id
    assert bare.identities[0].phone == ""


def test_legacy_poison_scrubbed_on_load(tmp_path):
    path = tmp_path / "identities.json"
    path.write_text(json.dumps({"people": {
        "p1": {"display_name": "Ghost", "identities": [{
            "platform": "whatsapp",
            "platform_id": "2348012345678@lid",
            "phone": "2348012345678"}]},
        "p2": {"display_name": "Ada", "identities": [{
            "platform": "telegram", "platform_id": "424242",
            "phone": "2348012345678",
            "phone_source": "explicit"}]},
    }}))
    store = _store(tmp_path)
    ghost = store.find("whatsapp", "2348012345678@lid")
    assert ghost.identities[0].phone == ""
    # legacy explicit is tier 0 (channel unknown, may
    # have been member-typed): it neither resolves nor
    # absorbs a fresh phone-JID sighting until
    # re-attested contact-share/operator
    assert store.find_by_phone("2348012345678") is None
    joined = store.register(
        "whatsapp", "2348012345678@s.whatsapp.net")
    assert joined.person_id not in ("p1", "p2")
    assert store.find_by_phone(
        "2348012345678").person_id == joined.person_id


def test_bridge_attested_mapping(tmp_path):
    store = _store(tmp_path)
    jid = store.register(
        "whatsapp", "2348012345678@s.whatsapp.net")
    lid = store.register("whatsapp", "987654321098@lid")
    bare = store.register("whatsapp", "2348012345678")
    assert len({jid.person_id, lid.person_id,
                bare.person_id}) == 3
    # no attestor, unknown surface, group: all refuse
    assert store.bridge_whatsapp_surfaces(
        "2348012345678@s.whatsapp.net", "987654321098@lid",
        attestor="")["error"] == "attestor_not_allowlisted"
    assert store.bridge_whatsapp_surfaces(
        "2348012345678@s.whatsapp.net", "111222333444@lid",
        attestor="baileys-lid-mapping")["error"] == \
        "unknown_surface"
    assert store.bridge_whatsapp_surfaces(
        "2348012345678@s.whatsapp.net",
        "2348012345678@g.us",
        attestor="operator")["error"].startswith("surface_kind")
    # bare<->JID digit mismatch refuses
    other_bare = store.register("whatsapp", "2348099999999")
    assert store.bridge_whatsapp_surfaces(
        "2348099999999", "2348012345678@s.whatsapp.net",
        attestor="operator")["error"] == "bare_jid_digit_mismatch"
    assert other_bare.person_id != jid.person_id
    # attested joins: bare then LID into the phone-JID person
    out = store.bridge_whatsapp_surfaces(
        "2348012345678", "2348012345678@c.us",
        attestor="adapter-pn")
    assert out["ok"] and out["merged"]
    assert "2348012345678" not in json.dumps(out)
    out = store.bridge_whatsapp_surfaces(
        "987654321098:2@lid",
        "2348012345678@s.whatsapp.net",
        attestor="baileys-lid-mapping",
        signal="senderPn observed")
    assert out["ok"] and out["person_id"] == jid.person_id
    assert store.find(
        "whatsapp", "987654321098@lid").person_id == \
        jid.person_id
    # idempotent
    again = store.bridge_whatsapp_surfaces(
        "987654321098@lid", "2348012345678@s.whatsapp.net",
        attestor="baileys-lid-mapping")
    assert again["ok"] and again["already_joined"]


def test_link_never_steals_surface(tmp_path):
    store = _store(tmp_path)
    a = store.register("telegram", "111")
    b = store.register("telegram", "222")
    assert store.link(b.person_id, "telegram", "111",
                      signal="owner-confirmed") is False
    assert store.find("telegram", "111").person_id == a.person_id


def test_registry_bridge_and_canon(tmp_path):
    from nomorals.community.member_registry import MemberRegistry
    reg = MemberRegistry(path=str(tmp_path / "reg.sqlite3"))
    jid = reg.observe_surface(
        "whatsapp", "2348012345678:3@c.us", name="Ada")
    lid = reg.observe_surface(
        "whatsapp", "2348012345678@lid", name="Ghost")
    bare = reg.observe_surface(
        "whatsapp", "2348012345678", name="Ada")
    # LID digits == phone digits: still three canonicals,
    # LID never hashed into the phone keyspace
    assert len({jid["canonical_id"], lid["canonical_id"],
                bare["canonical_id"]}) == 3
    assert reg.canonical_for(
        "whatsapp", "2348012345678@s.whatsapp.net") == \
        jid["canonical_id"]
    assert reg.canonical_for(
        "whatsapp", "2348012345678@lid") == lid["canonical_id"]
    # stamp candidates never cross namespaces: a LID host
    # sender stamps the LID row, not the phone row
    from nomorals.core.cross_stack_bridge import (
        registry_stamp_for_surface)
    stamp = registry_stamp_for_surface(
        reg, "whatsapp", "2348012345678@lid")
    assert stamp.get("canonical_id") == lid["canonical_id"] or \
        stamp.get("registry_canonical") == lid["canonical_id"] \
        or lid["canonical_id"] in json.dumps(stamp)
    # attested bridge joins bare + LID into the JID canonical
    out = reg.bridge_whatsapp_surfaces(
        "2348012345678", "2348012345678@s.whatsapp.net",
        attestor="adapter-pn")
    assert out["ok"] and out["canonical_id"] == \
        jid["canonical_id"]
    out = reg.bridge_whatsapp_surfaces(
        "2348012345678@lid", "2348012345678@s.whatsapp.net",
        attestor="baileys-lid-mapping")
    assert out["ok"]
    assert reg.canonical_for(
        "whatsapp", "2348012345678@lid") == jid["canonical_id"]
    # refusals mint nothing
    assert reg.bridge_whatsapp_surfaces(
        "111222333444@lid", "2348012345678@s.whatsapp.net",
        attestor="operator")["ok"] is False
    assert reg.canonical_for(
        "whatsapp", "111222333444@lid") == ""


def test_bridge_refuses_same_kind_weak_and_conflict(tmp_path):
    store = _store(tmp_path)
    a = store.register(
        "whatsapp", "2348012345678@s.whatsapp.net")
    b = store.register(
        "whatsapp", "2348099999999@s.whatsapp.net")
    lid = store.register("whatsapp", "987654321098@lid")
    store.register("whatsapp", "111222333444@lid")
    store.register("whatsapp", "abc@s.whatsapp.net")
    for first, second, attestor in (
            ("2348012345678@s.whatsapp.net",
             "2348099999999@s.whatsapp.net", "operator"),
            ("987654321098@lid", "111222333444@lid",
             "operator"),
            ("abc@s.whatsapp.net", "987654321098@lid",
             "operator"),
            ("2348012345678@s.whatsapp.net",
             "987654321098@lid", "anyone")):
        out = store.bridge_whatsapp_surfaces(
            first, second, attestor=attestor)
        assert out["ok"] is False, (first, second, out)
    assert a.person_id != b.person_id != lid.person_id
    # LID bridged to A, then claimed for B: conflict, no absorb
    assert store.bridge_whatsapp_surfaces(
        "987654321098@lid", "2348012345678@s.whatsapp.net",
        attestor="baileys-lid-mapping")["ok"]
    out = store.bridge_whatsapp_surfaces(
        "987654321098@lid", "2348099999999@s.whatsapp.net",
        attestor="baileys-lid-mapping")
    assert out == {"ok": False,
                   "error": "bridge_phone_conflict"}
    assert store.find(
        "whatsapp", "2348099999999@s.whatsapp.net"
    ).person_id == b.person_id


def test_legacy_unlabelled_and_ambiguous_never_absorb(tmp_path):
    path = tmp_path / "identities.json"
    path.write_text(json.dumps({"people": {
        "p1": {"display_name": "Legacy", "identities": [{
            "platform": "telegram", "platform_id": "424242",
            "phone": "2348012345678",
            "phone_source": "explicit"}]},
        "p2": {"display_name": "Explicit", "identities": [{
            "platform": "telegram", "platform_id": "555555",
            "phone": "2348012345678",
            "phone_source": "explicit"}]},
        "p3": {"display_name": "Explicit2", "identities": [{
            "platform": "discord", "platform_id": "d-9",
            "phone": "2348012345678",
            "phone_source": "explicit"}]},
    }}))
    store = _store(tmp_path)
    # ambiguous explicit owners: lookup refuses, fresh JID
    # registers as self, nobody absorbs it
    assert store.find_by_phone("+2348012345678") is None
    fresh = store.register(
        "whatsapp", "2348012345678@s.whatsapp.net")
    assert fresh.person_id not in ("p1", "p2", "p3")
    # attestation survives restart via persisted links
    store.register("whatsapp", "987654321098@lid")
    assert store.bridge_whatsapp_surfaces(
        "987654321098@lid", "2348012345678@s.whatsapp.net",
        attestor="operator")["ok"]
    reloaded = _store(tmp_path)
    person = reloaded.find("whatsapp", "987654321098@lid")
    assert person.person_id == fresh.person_id
    assert any("whatsapp-bridge" in str(v.get("signal"))
               for v in person.links.values())
