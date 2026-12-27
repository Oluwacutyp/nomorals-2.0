"""Adapter lid-mapping wiring + contact-share sender
ownership + typed-digits plaintext fix.

The bridge reports sender alt (LID <-> PN) and contact
cards; the gateway now consumes both through guarded
doors.  A contact card is tier-1 only when the card IS
the sender.  Member-typed phone claims persist as salted
HMAC only — plaintext digits never touch the JSON.
"""
import json

PHONE = "2348012345678"
JID = PHONE + "@s.whatsapp.net"
LID = "987654321098765@lid"
OTHER = "2348099999999"


def _store(tmp_path, name="identities.json"):
    from nomorals.social.identity import IdentityStore
    return IdentityStore(path=str(tmp_path / name))


def _reg(tmp_path, name="reg.db"):
    from nomorals.community.member_registry import (
        MemberRegistry)
    return MemberRegistry(path=str(tmp_path / name))


def _gateway(registry, identity_store=None, name="whatsapp"):
    from nomorals.social.chat.base import ChatAdapter
    from nomorals.social.chat.gateway import ChatGateway

    class FakeAdapter(ChatAdapter):
        def run(self, handler):
            pass

        def send(self, chat, text, **kw):
            from nomorals.social.chat.base import SendResult
            return SendResult(ok=True)

        def health(self):
            return {"ok": True}

    FakeAdapter.name = name
    FakeAdapter.supports_lid_mapping = name in (
        "whatsapp", "baileys", "wa")
    adapter = FakeAdapter()
    gw = ChatGateway(
        {name: adapter}, identity_store=identity_store,
        member_registry=registry)
    return gw, adapter


def _msg(platform, sender_id, *, kind="dm", meta=None,
         text="hi", sender="Ada"):
    from nomorals.social.chat.base import ChatMessage, ChatRef
    return ChatMessage(
        chat=ChatRef(platform=platform, chat_id="c1",
                     kind=kind),
        incoming=True, text=text, sender=sender,
        sender_id=sender_id, meta=dict(meta or {}))


def test_typed_claim_hmac_only_on_disk(tmp_path):
    store = _store(tmp_path)
    typed = store.register("telegram", "111",
                           phone="+" + PHONE)
    ident = typed.identities[0]
    assert ident.phone == ""
    assert ident.phone_source == "explicit_member_typed"
    assert len(ident.phone_claim_hmac) == 64
    raw = (tmp_path / "identities.json").read_text()
    assert PHONE not in raw
    assert ident.phone_claim_hmac in raw
    # reload: claim survives, still no digits, no resolve
    store2 = _store(tmp_path)
    again = store2.find("telegram", "111")
    assert again.identities[0].phone == ""
    assert again.identities[0].phone_claim_hmac == \
        ident.phone_claim_hmac
    assert store2.find_by_phone("+" + PHONE) is None
    # different number never overwrites the claim
    store2.register(
        "telegram", "111", phone="+" + OTHER,
        phone_provenance="explicit_operator_asserted")
    again = store2.find("telegram", "111")
    assert again.identities[0].phone == ""
    assert again.identities[0].phone_source == \
        "explicit_member_typed"
    # same number, stronger channel: upgrades via HMAC
    store2.register(
        "telegram", "111", phone="+" + PHONE,
        phone_provenance="explicit_contact_share")
    again = store2.find("telegram", "111")
    assert again.identities[0].phone == PHONE
    assert again.identities[0].phone_claim_hmac == ""
    assert store2.find_by_phone(
        "+" + PHONE).person_id == again.person_id


def test_legacy_typed_plaintext_folds_on_load(tmp_path):
    path = tmp_path / "identities.json"
    path.write_text(json.dumps({"people": {
        "p1": {"display_name": "Ada", "identities": [{
            "platform": "telegram", "platform_id": "111",
            "phone": PHONE,
            "phone_source": "explicit_member_typed"}]},
        "p2": {"display_name": "Bee", "identities": [{
            "platform": "telegram", "platform_id": "222",
            "phone": OTHER,
            "phone_source": "explicit"}]},
    }}))
    store = _store(tmp_path)
    for pid in ("111", "222"):
        ident = store.find("telegram", pid).identities[0]
        assert ident.phone == "", pid
        assert len(ident.phone_claim_hmac) == 64, pid
    store.register("telegram", "333")  # forces a save
    raw = path.read_text()
    assert PHONE not in raw and OTHER not in raw
    # legacy explicit re-attests same-number to tier 1
    store.register(
        "telegram", "222", phone="+" + OTHER,
        phone_provenance="explicit_operator_asserted")
    bee = store.find("telegram", "222")
    assert bee.identities[0].phone == OTHER
    assert store.find_by_phone(
        "+" + OTHER).person_id == bee.person_id


def test_gateway_sender_alt_joins_both_stores(tmp_path):
    reg = _reg(tmp_path)
    store = _store(tmp_path)
    gw, _adapter = _gateway(reg, store)
    seen = []
    gw._inbound = seen.append
    m = _msg("whatsapp", LID, kind="group",
             meta={"sender_alt_id": JID})
    gw._on_inbound(m)
    assert m.meta["lid_mapping"]["ok"] is True
    # one person / one canonical across both forms
    assert store.find("whatsapp", LID).person_id == \
        store.find("whatsapp", JID).person_id
    assert reg.canonical_for("whatsapp", LID) == \
        reg.canonical_for("whatsapp", JID) != ""
    assert m.meta["registry_canonical_id"] == \
        reg.canonical_for("whatsapp", LID)
    assert m.meta["person_id"] == \
        store.find("whatsapp", LID).person_id
    # repeat sighting coalesces, still joined
    m2 = _msg("whatsapp", LID, kind="group",
              meta={"sender_alt_id": JID})
    gw._on_inbound(m2)
    assert m2.meta["lid_mapping"].get("coalesced") is True


def test_sender_alt_forged_or_own_never_merges(tmp_path):
    reg = _reg(tmp_path)
    store = _store(tmp_path)
    gw, _adapter = _gateway(reg, store)
    gw._inbound = lambda m: None
    # alt asserted on a non-whatsapp platform: stripped
    forged = _msg("telegram", "424242",
                  meta={"sender_alt_id": JID})
    gw._on_inbound(forged)
    assert "sender_alt_id" not in forged.meta
    assert reg.canonical_for("whatsapp", JID) == ""
    # own-account / service / bot alt never merges
    for meta in ({"sender_alt_id": JID,
                  "from_owner": True},
                 {"sender_alt_id": JID, "service": True},
                 {"sender_alt_id": JID,
                  "sender_is_bot": True}):
        m = _msg("whatsapp", LID, meta=meta)
        gw._on_inbound(m)
        assert reg.canonical_for("whatsapp", LID) == "" \
            or reg.canonical_for("whatsapp", LID) != \
            reg.canonical_for("whatsapp", JID)
    # same-kind pair shape refused
    bad = _msg("whatsapp", JID,
               meta={"sender_alt_id": OTHER +
                     "@s.whatsapp.net"})
    gw._on_inbound(bad)
    assert bad.meta["lid_mapping"]["ok"] is False
    assert reg.canonical_for(
        "whatsapp", OTHER + "@s.whatsapp.net") == ""


def test_adapter_lid_handler_wiring(tmp_path):
    reg = _reg(tmp_path)
    store = _store(tmp_path)
    gw, adapter = _gateway(reg, store)
    gw._wire_lid_mapping("whatsapp", adapter)
    adapter._emit_lid_mapping({"lid": LID, "pn": JID})
    assert reg.canonical_for("whatsapp", LID) == \
        reg.canonical_for("whatsapp", JID) != ""
    assert store.find("whatsapp", LID).person_id == \
        store.find("whatsapp", JID).person_id
    # non-whatsapp seat never wired
    gw2, adapter2 = _gateway(_reg(tmp_path, "b.db"),
                             _store(tmp_path, "b.json"),
                             name="telegram")
    gw2._wire_lid_mapping("telegram", adapter2)
    assert adapter2._lid_mapping_handler is None
    adapter2._emit_lid_mapping({"lid": LID, "pn": JID})
    assert gw2.member_registry.canonical_for(
        "whatsapp", LID) == ""


def test_contact_card_sender_owned_attests(tmp_path):
    reg = _reg(tmp_path)
    store = _store(tmp_path)
    gw, _adapter = _gateway(reg, store)
    seen = []
    gw._inbound = seen.append
    # LID sender, alt PN, card phone == PN: sender's own
    m = _msg("whatsapp", LID, meta={
        "sender_alt_id": JID,
        "shared_contact": {"phone": "+" + PHONE,
                           "name": "Ada"}})
    gw._on_inbound(m)
    assert m.meta["shared_contact_ownership"] == \
        "sender_owned_attested"
    assert set(m.meta["shared_contact_attested"]) == \
        {"identity_store", "member_registry"}
    assert "shared_contact" not in m.meta
    assert "+" + PHONE not in json.dumps(m.meta)
    person = store.find("whatsapp", LID)
    assert store.find_by_phone(
        "+" + PHONE).person_id == person.person_id
    join = reg.identity_join("whatsapp", LID)
    assert join["phone"]["present"] is True
    assert PHONE not in str(join)


def test_contact_card_third_party_refused(tmp_path):
    reg = _reg(tmp_path)
    store = _store(tmp_path)
    gw, _adapter = _gateway(reg, store)
    gw._inbound = lambda m: None
    # card for somebody else: nothing stored anywhere
    m = _msg("whatsapp", JID, meta={
        "shared_contact": {"phone": "+" + OTHER,
                           "name": "Bee"}})
    gw._on_inbound(m)
    assert m.meta["shared_contact_ownership"] == \
        "third_party_refused"
    assert "shared_contact" not in m.meta
    assert OTHER not in json.dumps(m.meta)
    assert store.find_by_phone("+" + OTHER) is None
    assert reg.canonical_for(
        "whatsapp", OTHER + "@s.whatsapp.net") == ""
    # telegram: user_id match attests, mismatch refuses
    ok = _msg("telegram", "424242", meta={
        "shared_contact": {"phone": "+" + PHONE,
                           "user_id": "424242",
                           "name": "Ada"}})
    gw._on_inbound(ok)
    assert ok.meta["shared_contact_ownership"] == \
        "sender_owned_attested"
    assert store.find_by_phone(
        "+" + PHONE) is not None
    bad = _msg("telegram", "555555", meta={
        "shared_contact": {"phone": "+" + OTHER,
                           "user_id": "999999",
                           "name": "Bee"}})
    gw._on_inbound(bad)
    assert bad.meta["shared_contact_ownership"] == \
        "third_party_refused"
    assert store.find_by_phone("+" + OTHER) is None


def test_registry_attest_contact_share_door(tmp_path):
    reg = _reg(tmp_path)
    out = reg.attest_contact_share(
        "telegram", "424242", PHONE)
    assert out["ok"], out
    assert out["phone_source"] == "explicit_contact_share"
    # unregistered second surface joins the tier-1
    # phone owner (same human, ownership proven upstream)
    clash = reg.attest_contact_share(
        "telegram", "555555", PHONE)
    assert clash["ok"], clash
    assert clash["canonical_id"] == out["canonical_id"]
    # surface already bound to another person: conflict
    reg.observe_surface("telegram", "888888")
    reg.attest_contact_share("telegram", "888888", OTHER)
    reg.observe_surface("discord", "d-1")
    conflict = reg.attest_contact_share(
        "discord", "d-1", PHONE)
    # discord d-1 unregistered-phone but registered
    # surface with no phone: joins owner too; a surface
    # WITH a different tier-1 phone refuses
    conflict2 = reg.attest_contact_share(
        "telegram", "888888", PHONE)
    assert not conflict2["ok"]
    assert conflict2["error"] == "contact_phone_conflict"
    # weak phone + opt-out refuse before minting
    assert not reg.attest_contact_share(
        "telegram", "666666", "5550102")["ok"]
    reg.identity_optout_checker = (
        lambda group, uid: uid == "777777")
    out = reg.attest_contact_share(
        "telegram", "777777", OTHER)
    assert not out["ok"] and out["opted_out"]
    assert reg.canonical_for("telegram", "777777") == ""


def test_start_one_delivers_through_funnel(tmp_path):
    reg = _reg(tmp_path)
    store = _store(tmp_path)
    gw, adapter = _gateway(reg, store)
    seen = []
    out = gw.start_one("whatsapp", seen.append,
                       adapter=adapter)
    assert out["ok"], out
    # adapter thread got the gateway funnel, not the
    # raw brain handler: contact digits stripped there
    m = _msg("whatsapp", JID, meta={
        "shared_contact": {"phone": "+" + OTHER,
                           "name": "Bee"}})
    gw._on_inbound(m)
    assert seen and seen[0] is m
    assert "shared_contact" not in m.meta
    assert m.meta["shared_contact_ownership"] == \
        "third_party_refused"
    gw.stop_one("whatsapp")


def test_whatsapp_card_user_id_craft_refused(tmp_path):
    reg = _reg(tmp_path)
    store = _store(tmp_path)
    gw, _adapter = _gateway(reg, store)
    gw._inbound = lambda m: None
    # waid= is vCard-authored: card claims sender's LID
    # as user_id but carries a victim's phone
    m = _msg("whatsapp", LID, meta={
        "shared_contact": {"phone": "+" + OTHER,
                           "user_id": LID,
                           "name": "Bee"}})
    gw._on_inbound(m)
    assert m.meta["shared_contact_ownership"] == \
        "third_party_refused"
    assert store.find_by_phone("+" + OTHER) is None


def test_coordinator_refusal_mints_nothing(tmp_path):
    from nomorals.core.cross_stack_bridge import (
        LidMappingCoordinator)
    reg = _reg(tmp_path)
    store = _store(tmp_path)
    # quarantine the JID person in identity store
    store.register("whatsapp", JID)
    human = store._find_live("whatsapp", JID)
    human.quarantine = {"reason": "legacy_merged_poison",
                        "suspect_surfaces": ["whatsapp:" + JID],
                        "status": "pending_split_review"}
    store._save()
    coord = LidMappingCoordinator(
        identity_store=store, registry=reg)
    out = coord.apply(LID, JID, attestor="adapter-pn",
                      register_missing=True)
    assert not out["ok"], out
    # LID side never minted in either store
    assert store.find("whatsapp", LID) is None
    assert reg.canonical_for("whatsapp", LID) == ""


def test_contact_array_second_card_owned(tmp_path):
    reg = _reg(tmp_path)
    store = _store(tmp_path)
    gw, _adapter = _gateway(reg, store)
    gw._inbound = lambda m: None
    m = _msg("whatsapp", JID, meta={
        "shared_contacts": [
            {"phone": "+" + OTHER, "name": "Bee"},
            {"phone": "+" + PHONE, "name": "Ada"}]})
    gw._on_inbound(m)
    assert m.meta["shared_contact_ownership"] == \
        "sender_owned_attested"
    assert m.meta["shared_contact_cards"] == 2
    assert store.find_by_phone("+" + OTHER) is None
    assert "shared_contacts" not in m.meta
