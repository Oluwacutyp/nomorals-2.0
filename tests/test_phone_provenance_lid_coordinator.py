"""Explicit-phone provenance enum + lid-mapping coordinator.

Contact-share / operator-asserted phones are tier 1;
member-typed (and unlabelled new) claims are tier 0 —
stored for the claimant, never absorbing, resolving, or
pre-claiming another person.  One coordinator applies an
attested lid mapping to BOTH stores or neither.
"""
import json

PHONE = "2348012345678"
JID = PHONE + "@s.whatsapp.net"
LID = "987654321098765@lid"


def _store(tmp_path, name="identities.json"):
    from nomorals.social.identity import IdentityStore
    return IdentityStore(path=str(tmp_path / name))


def _reg(tmp_path, name="reg.db"):
    from nomorals.community.member_registry import (
        MemberRegistry)
    return MemberRegistry(path=str(tmp_path / name))


def test_member_typed_never_absorbs_or_resolves(tmp_path):
    store = _store(tmp_path)
    human = store.register("whatsapp", JID)
    # unlabelled new claim defaults member-typed
    typed = store.register("telegram", "111",
                           phone="+" + PHONE)
    assert typed.person_id != human.person_id
    assert typed.identities[0].phone_source == \
        "explicit_member_typed"
    # explicit member-typed same
    typed2 = store.register(
        "telegram", "222", phone="+" + PHONE,
        phone_provenance="explicit_member_typed")
    assert typed2.person_id != human.person_id
    # legacy bare "explicit" as NEW provenance downgrades
    typed3 = store.register(
        "telegram", "333", phone="+" + PHONE,
        phone_provenance="explicit")
    assert typed3.person_id != human.person_id
    assert typed3.identities[0].phone_source == \
        "explicit_member_typed"
    # forged whatsapp_jid / unknown labels discard phone
    for prov in ("whatsapp_jid", "verified", "admin"):
        bad = store.register(
            "telegram", "9" + prov[:2], phone="+" + PHONE,
            phone_provenance=prov)
        assert bad.identities[0].phone == "", prov
    assert store.find_by_phone(
        "+" + PHONE).person_id == human.person_id
    # member-typed claim alone never resolves
    store2 = _store(tmp_path, "b.json")
    claim = store2.register("telegram", "111",
                            phone="+" + PHONE)
    assert store2.find_by_phone("+" + PHONE) is None
    # contact-share for same surface+number upgrades,
    # then resolves; weaker label never downgrades
    store2.register(
        "telegram", "111", phone="+" + PHONE,
        phone_provenance="explicit_contact_share")
    claim = store2.find("telegram", "111")
    assert claim.identities[0].phone_source == \
        "explicit_contact_share"
    assert store2.find_by_phone(
        "+" + PHONE).person_id == claim.person_id
    store2.register("telegram", "111", phone="+" + PHONE)
    claim = store2.find("telegram", "111")
    assert claim.identities[0].phone_source == \
        "explicit_contact_share"
    # different number never overwrites on upgrade door
    store2.register(
        "telegram", "111", phone="+2348099999999",
        phone_provenance="explicit_operator_asserted")
    assert store2.find(
        "telegram", "111").identities[0].phone == PHONE


def test_member_typed_claim_kept_on_load_forged_scrubbed(
        tmp_path):
    path = tmp_path / "identities.json"
    path.write_text(json.dumps({"people": {
        "p1": {"display_name": "Claim", "identities": [{
            "platform": "telegram", "platform_id": "111",
            "phone": PHONE,
            "phone_source": "explicit_member_typed"}]},
        "p2": {"display_name": "Forge", "identities": [{
            "platform": "telegram", "platform_id": "222",
            "phone": PHONE,
            "phone_source": "whatsapp_jid"}]},
        "p3": {"display_name": "Poison", "identities": [{
            "platform": "whatsapp",
            "platform_id": PHONE + "@lid",
            "phone": PHONE,
            "phone_source": "explicit_member_typed"}]},
    }}))
    store = _store(tmp_path)
    people = {p.person_id: p for p in store.people()}
    # tier-0 claim kept as salted HMAC only: plaintext
    # digits never persist (typed-digits fix)
    assert people["p1"].identities[0].phone == ""
    assert len(
        people["p1"].identities[0].phone_claim_hmac) == 64
    assert people["p1"].identities[0].phone_source == \
        "explicit_member_typed"
    assert people["p2"].identities[0].phone == ""
    assert people["p3"].identities[0].phone == ""
    assert store.find_by_phone("+" + PHONE) is None


def test_registry_provenance_tiers(tmp_path):
    reg = _reg(tmp_path)
    # member-typed pre-claim: stored tier 0, never
    # resolves, never blocks/absorbs the real JID
    claim = reg.register_member(
        "telegram:g1", platform="telegram", user_id="111",
        phone="+" + PHONE)
    assert reg.canonical_for(
        "telegram", "999", phone="+" + PHONE) == ""
    jid = reg.observe_surface("whatsapp", JID)
    assert jid["canonical_id"] != claim["canonical_id"]
    assert reg.canonical_for(
        "telegram", "999", phone="+" + PHONE) == \
        jid["canonical_id"]
    join = reg.identity_join("whatsapp", JID)
    assert "contact" not in join["phone"]["provenance"]
    assert "WhatsApp" in join["phone"]["provenance"]
    claim_join = reg.identity_join("telegram", "111")
    assert "member-typed" in \
        claim_join["phone"]["provenance"]
    # contact-share on same surface+number upgrades tier
    reg.register_member(
        "telegram:g1", platform="telegram", user_id="111",
        phone="+" + PHONE,
        phone_provenance="explicit_contact_share")
    up = reg.identity_join("telegram", "111")
    assert "contact-share" in up["phone"]["provenance"]
    # weaker re-assert never downgrades
    reg.register_member(
        "telegram:g1", platform="telegram", user_id="111",
        phone="+" + PHONE)
    up2 = reg.identity_join("telegram", "111")
    assert "contact-share" in up2["phone"]["provenance"]
    # forged provenance discards the phone entirely
    bad = reg.register_member(
        "telegram:g1", platform="telegram", user_id="222",
        phone="+2348099999999",
        phone_provenance="whatsapp_jid")
    bad_join = reg.identity_join("telegram", "222")
    assert bad_join["phone"]["present"] is False
    assert bad["canonical_id"]


def test_coordinator_both_or_neither(tmp_path):
    from nomorals.core.cross_stack_bridge import (
        LidMappingCoordinator)
    store = _store(tmp_path)
    reg = _reg(tmp_path)
    # known in registry only: preflight refuses, NEITHER
    # applies (registry stays unmerged)
    reg.observe_surface("whatsapp", JID)
    lid_reg = reg.observe_surface("whatsapp", LID)
    coord = LidMappingCoordinator(
        identity_store=store, registry=reg)
    out = coord.apply(LID, JID,
                      attestor="baileys-lid-mapping")
    assert not out["ok"]
    assert out["error"] == "preflight_refused"
    assert out["refused_by"] == "identity_store"
    assert out["applied"] == [] and not out["diverged"]
    assert reg.canonical_for("whatsapp", LID) == \
        lid_reg["canonical_id"]
    assert reg.canonical_for("whatsapp", JID) != \
        lid_reg["canonical_id"]
    # free-text attestor refused before anything
    assert not coord.apply(
        LID, JID, attestor="trust-me")["ok"]
    # operator cannot mint missing surfaces
    out = coord.apply(LID, JID, attestor="operator",
                      register_missing=True)
    assert not out["ok"]
    assert out["error"] == \
        "register_missing_adapter_only"
    # adapter event: registers missing in both, merges
    # both, replay converges already-joined
    out = coord.apply_event({"lid": LID, "senderPn": JID})
    assert out["ok"], out
    assert set(out["applied"]) == {
        "registry", "identity_store"}
    assert reg.canonical_for("whatsapp", LID) == \
        reg.canonical_for("whatsapp", JID)
    assert store.find("whatsapp", LID).person_id == \
        store.find("whatsapp", JID).person_id
    assert PHONE not in json.dumps(out)
    assert "987654321098765" not in json.dumps(out)
    again = coord.apply_event({"lid": LID, "pn": JID})
    assert again["ok"]
    assert all(again["already_joined"].values())
    # malformed events refuse by name, apply nothing
    assert coord.apply_event(
        {"lid": JID, "pn": JID})["error"] == \
        "lid_side_not_lid"
    assert coord.apply_event({})["error"] == \
        "lid_mapping_fields_missing"
    assert coord.apply_event(
        {"lid": LID, "pn": "123@g.us"})["error"] == \
        "pn_side_not_phone"


def test_coordinator_quarantine_blocks_both(tmp_path):
    from nomorals.core.cross_stack_bridge import (
        LidMappingCoordinator)
    # conflated identity record quarantines on load
    path = tmp_path / "identities.json"
    path.write_text(json.dumps({"people": {"p1": {
        "display_name": "Ada", "identities": [
            {"platform": "whatsapp",
             "platform_id": PHONE + "@lid",
             "phone": PHONE},
            {"platform": "whatsapp",
             "platform_id": JID, "phone": PHONE,
             "phone_source": "whatsapp_jid"}]}}}))
    store = _store(tmp_path)
    assert store.people()[0].quarantine
    reg = _reg(tmp_path)
    reg.observe_surface("whatsapp", JID)
    lid_reg = reg.observe_surface(
        "whatsapp", PHONE + "@lid")
    # separate LID person in identity store: bridging
    # it into the quarantined conflated record refuses
    store.register("whatsapp", LID)
    lid_reg2 = reg.observe_surface("whatsapp", LID)
    coord = LidMappingCoordinator(
        identity_store=store, registry=reg)
    out = coord.apply(LID, JID, attestor="operator")
    assert not out["ok"]
    assert out["refused_by"] == "identity_store"
    # registry NOT merged either (LID unknown there:
    # preflight refuses before any apply)
    assert reg.canonical_for(
        "whatsapp", PHONE + "@lid") == \
        lid_reg["canonical_id"]
    assert reg.canonical_for("whatsapp", JID) != \
        lid_reg["canonical_id"]
    assert reg.canonical_for("whatsapp", LID) == \
        lid_reg2["canonical_id"]


def test_dry_run_mutates_nothing(tmp_path):
    store = _store(tmp_path)
    reg = _reg(tmp_path)
    for sid in (JID, LID):
        store.register("whatsapp", sid)
        reg.observe_surface("whatsapp", sid)
    out = store.bridge_whatsapp_surfaces(
        LID, JID, attestor="operator", dry_run=True)
    assert out["ok"] and out["would_merge"]
    assert store.find("whatsapp", LID).person_id != \
        store.find("whatsapp", JID).person_id
    out = reg.bridge_whatsapp_surfaces(
        LID, JID, attestor="operator", dry_run=True)
    assert out["ok"] and out["would_merge"]
    assert reg.canonical_for("whatsapp", LID) != \
        reg.canonical_for("whatsapp", JID)
    # unknown surface dry-run refuses same as apply
    out = reg.bridge_whatsapp_surfaces(
        "111222333444555@lid", JID,
        attestor="operator", dry_run=True)
    assert not out["ok"]
    assert out["error"] == "unknown_surface"


def test_gateway_coordinator_invalidates_cache(tmp_path):
    from nomorals.social.chat.base import ChatAdapter
    from nomorals.social.chat.gateway import ChatGateway
    from nomorals.social.identity import IdentityStore

    class FakeAdapter(ChatAdapter):
        name = "whatsapp"

        def run(self, handler):
            pass

        def send(self, chat, text, **kw):
            from nomorals.social.chat.base import SendResult
            return SendResult(ok=True)

        def health(self):
            return {"ok": True}

    reg = _reg(tmp_path)
    store = IdentityStore(
        path=str(tmp_path / "identities.json"))
    gw = ChatGateway({"whatsapp": FakeAdapter()},
                     identity_store=store,
                     member_registry=reg)
    out = gw.apply_lid_mapping_event(
        {"lid": LID, "senderPn": JID})
    assert out["ok"], out
    assert reg.canonical_for("whatsapp", LID) == \
        reg.canonical_for("whatsapp", JID)
    assert store.find("whatsapp", LID).person_id == \
        store.find("whatsapp", JID).person_id
    # stale canonical cache for merged surfaces dropped
    gw._registry_known[("whatsapp", LID)] = ("m_stale", 0)
    gw._registry_known[("telegram", "1")] = ("m_keep", 0)
    out = gw.apply_lid_mapping(
        LID, JID, attestor="baileys-lid-mapping")
    assert out["ok"]
    assert ("whatsapp", LID) not in gw._registry_known
    assert ("telegram", "1") in gw._registry_known


def test_breaker_residuals(tmp_path):
    from nomorals.core.cross_stack_bridge import (
        LidMappingCoordinator)
    store = _store(tmp_path)
    reg = _reg(tmp_path)
    # single-store bound is divergence, not success
    coord = LidMappingCoordinator(registry=reg)
    out = coord.apply(LID, JID, attestor="operator")
    assert not out["ok"] and out["error"] == "unbound_store"
    # payload provenance never read: roster row asserting
    # contact-share lands member-typed
    reg.observe_service_event(
        "telegram:g1",
        {"type": "join", "members": [{
            "user_id": "777", "phone": "+" + PHONE,
            "phone_provenance":
                "explicit_contact_share"}]},
        platform="telegram")
    join = reg.identity_join("telegram", "777")
    assert "member-typed" in join["phone"]["provenance"]
    # JID-shaped phone= discarded in registry too
    reg.register_member(
        "telegram:g1", platform="telegram", user_id="888",
        phone=JID,
        phone_provenance="explicit_contact_share")
    assert reg.identity_join(
        "telegram", "888")["phone"]["present"] is False
    # bare-chain conflict: lid<->bare(X) then lid<->JID(Y)
    other_jid = "2348099999999@s.whatsapp.net"
    for sid in (LID, PHONE, other_jid):
        store.register("whatsapp", sid)
        reg.observe_surface("whatsapp", sid)
    assert store.bridge_whatsapp_surfaces(
        LID, PHONE, attestor="operator")["ok"]
    out = store.bridge_whatsapp_surfaces(
        LID, other_jid, attestor="operator")
    assert not out["ok"]
    assert out["error"] == "bridge_phone_conflict"
    assert reg.bridge_whatsapp_surfaces(
        LID, PHONE, attestor="operator")["ok"]
    out = reg.bridge_whatsapp_surfaces(
        LID, other_jid, attestor="operator")
    assert not out["ok"]
    assert out["error"] == "bridge_phone_conflict"
    # swapped-arg replay: same survivor, already joined
    coord = LidMappingCoordinator(
        identity_store=store, registry=reg)
    out = coord.apply(PHONE, LID, attestor="operator")
    assert out["ok"] and all(
        out["already_joined"].values())
    # signal digits redacted from audit persistence
    coord.apply(LID, PHONE, attestor="operator",
                signal="call " + PHONE + " now")
    assert PHONE not in json.dumps(
        [p.links for p in store.people()])
