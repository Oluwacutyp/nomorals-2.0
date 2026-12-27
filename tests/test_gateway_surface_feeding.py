"""Gateway IdentityStore -> MemberRegistry surface feeding.

A bound registry was empty: stamps require a registered
surface row, but nothing fed gateway sightings into it.
observe_surface is the identity-only door (no membership),
the gateway feeds only dispatched platform-authenticated
senders (webhook HMAC-only, never local/sms/service/bot/
shared anonymous ids), and the IdentityStore backfill joins
only HIGH-confidence links.
"""


def _reg(tmp_path):
    from nomorals.community.member_registry import MemberRegistry
    return MemberRegistry(path=tmp_path / "reg.db")


def test_observe_surface_identity_only(tmp_path):
    reg = _reg(tmp_path)
    out = reg.observe_surface(
        "telegram-bot", "424242", name="Ada", username="ada")
    assert out["ok"] and out["fed"], out
    assert out["canonical_id"].startswith("m_")
    assert out["membership_written"] is False
    # platform spelling canonicalised: stamp door finds it
    assert reg.canonical_for("telegram", "424242") == \
        out["canonical_id"]
    join = reg.identity_join("telegram", "424242")
    assert join["found"] and join["memberships"] == []
    assert len(join["surfaces"]) == 1
    proof = reg.proof_for("telegram", "424242")
    assert reg.verify_canonical_proof(
        proof, [("telegram", "424242")])["ok"]
    # repeat sighting: same canonical, still no membership
    again = reg.observe_surface("telegram", "424242",
                                name="Ada L")
    assert again["canonical_id"] == out["canonical_id"]
    assert reg.identity_join(
        "telegram", "424242")["memberships"] == []


def test_observe_surface_optout_and_malformed(tmp_path):
    reg = _reg(tmp_path)
    assert not reg.observe_surface("", "1")["ok"]
    assert not reg.observe_surface("telegram", "")["ok"]
    assert not reg.observe_surface(
        "telegram", "x" * 300)["ok"]
    # injected checker blocks BEFORE minting
    reg.identity_optout_checker = (
        lambda group, uid: uid == "999")
    out = reg.observe_surface("telegram", "999", name="No")
    assert out["ok"] and not out["fed"] and out["opted_out"]
    assert reg.canonical_for("telegram", "999") == ""
    reg.identity_optout_checker = None
    # global opt-out after registration: no profile refresh
    fed = reg.observe_surface("telegram", "555", name="Bee")
    reg.set_identity_optout(
        "*", platform="telegram", user_id="555")
    out = reg.observe_surface("telegram", "555",
                              name="Bee Renamed")
    assert not out["fed"] and out["opted_out"]
    assert out["canonical_id"] == fed["canonical_id"]
    join = reg.identity_join("telegram", "555")
    assert join["display_name"] == "Bee"
    assert "Bee Renamed" not in join["aliases"]


def test_observe_surface_phone_provenance(tmp_path):
    reg = _reg(tmp_path)
    jid = reg.observe_surface(
        "whatsapp", "2348012345678@s.whatsapp.net",
        name="Ada")
    join = reg.identity_join(
        "whatsapp", "2348012345678@s.whatsapp.net")
    assert join["phone"]["provenance"] == \
        "derived from WhatsApp phone JID"
    assert "2348012345678" not in str(join)
    # bare digits / LID never hash as phones
    reg.observe_surface("whatsapp", "2348099999999",
                        name="Bare")
    bare = reg.identity_join("whatsapp", "2348099999999")
    assert bare["phone"]["present"] is False
    assert bare["canonical_id"] != jid["canonical_id"]
    reg.observe_surface("whatsapp", "123456789@lid",
                        name="Lid")
    lid = reg.identity_join("whatsapp", "123456789@lid")
    assert lid["phone"]["present"] is False


def _gateway(tmp_path, registry, identity_store=None):
    from nomorals.social.chat.base import ChatAdapter
    from nomorals.social.chat.gateway import ChatGateway

    class FakeAdapter(ChatAdapter):
        name = "telegram"

        def run(self, handler):
            pass

        def send(self, chat, text, **kw):
            from nomorals.social.chat.base import SendResult
            return SendResult(ok=True)

        def health(self):
            return {"ok": True}

    return ChatGateway(
        {"telegram": FakeAdapter()},
        identity_store=identity_store,
        member_registry=registry)


def _msg(platform, sender_id, *, kind="dm", meta=None,
         text="hi", sender="Ada"):
    from nomorals.social.chat.base import ChatMessage, ChatRef
    return ChatMessage(
        chat=ChatRef(platform=platform, chat_id="c1",
                     kind=kind),
        incoming=True, text=text, sender=sender,
        sender_id=sender_id, meta=dict(meta or {}))


def test_gateway_feed_guards(tmp_path):
    reg = _reg(tmp_path)
    gw = _gateway(tmp_path, reg)
    ok = _msg("telegram-bot", "424242")
    gw._feed_member_registry(ok)
    assert ok.meta["registry_fed"] is True
    assert ok.meta["registry_canonical_id"].startswith("m_")
    for platform, sender, meta, skip in [
            ("webhook", "u1", {"webhook_auth": "token"},
             "webhook_unsigned"),
            ("webhook", "u1", {}, "webhook_unsigned"),
            ("local", "console", {}, "platform_local"),
            ("sms", "+2348012345678", {}, "platform_sms"),
            ("telegram", "1087968824", {},
             "shared_sender_id"),
            ("telegram", "777", {"service": True},
             "service_feed"),
            ("telegram", "888", {"sender_is_bot": True},
             "bot_sender"),
            ("whatsapp", "120207@g.us", {}, "chat_not_person"),
            ("telegram", "", {}, "no_sender_id")]:
        m = _msg(platform, sender, meta=meta)
        gw._feed_member_registry(m)
        assert m.meta["registry_fed"] is False, (platform, m)
        assert m.meta["registry_feed_skip"] == skip, m.meta
    # HMAC webhook feeds
    signed = _msg("webhook", "u9",
                  meta={"webhook_auth": "hmac"})
    gw._feed_member_registry(signed)
    assert signed.meta["registry_fed"] is True
    # forged surfaces never minted
    assert reg.canonical_for("webhook", "u1") == ""
    assert reg.canonical_for("sms", "+2348012345678") == ""
    # explicit-unbound sentinel
    gw2 = _gateway(tmp_path, False)
    m = _msg("telegram", "313131")
    gw2._feed_member_registry(m)
    assert m.meta["registry_feed_skip"] == "unbound"
    assert reg.canonical_for("telegram", "313131") == ""


def test_gateway_dispatch_feeds_and_stamps(tmp_path):
    from nomorals.social.identity import IdentityStore
    reg = _reg(tmp_path)
    store = IdentityStore(
        path=str(tmp_path / "identities.json"))
    gw = _gateway(tmp_path, reg, identity_store=store)
    seen = []
    gw._inbound = seen.append
    m = _msg("whatsapp", "2348012345678@s.whatsapp.net",
             kind="group")
    gw._on_inbound(m)
    assert seen and seen[0] is m
    assert m.meta["registry_fed"] is True
    assert m.meta["registry_canonical_id"].startswith("m_")
    # person_id is a different id space, both stamped
    assert m.meta["person_id"] != \
        m.meta["registry_canonical_id"]
    # group sighting wrote NO membership (activity truth
    # stays with observe_activity / roster)
    join = reg.identity_join(
        "whatsapp", "2348012345678@s.whatsapp.net")
    assert join["memberships"] == []
    # forged stamps stripped at intake, never flow through
    forged = _msg("telegram", "777777",
                  meta={"registry_canonical": "m_forged",
                        "person_id": "p_forged"})
    gw._on_inbound(forged)
    assert forged.meta["registry_canonical"] != "m_forged"
    assert forged.meta["registry_canonical"].startswith("m_")
    assert forged.meta["person_id"] != "p_forged"
    # service feed never reaches feeding
    svc = _msg("whatsapp", "2348099999999@s.whatsapp.net",
               meta={"service": True})
    gw._on_inbound(svc)
    assert reg.canonical_for(
        "whatsapp", "2348099999999@s.whatsapp.net") == ""


def test_backfill_high_confidence_join_only(tmp_path):
    from nomorals.social.identity import IdentityStore
    reg = _reg(tmp_path)
    store = IdentityStore(
        path=str(tmp_path / "identities.json"))
    person = store.register("telegram", "424242",
                            display_name="Ada")
    store.link(person.person_id, "discord", "d-1",
               signal="owner-confirmed",
               confidence="high")
    other = store.register("telegram", "555555",
                           display_name="Bee")
    store.link(other.person_id, "discord", "d-2",
               signal="username match",
               confidence="medium")
    # stored forged/legacy surfaces skip
    store.register("webhook", "forged-1",
                   display_name="Forged")
    store.register("sms", "+2348012345678",
                   display_name="Sms")
    gw = _gateway(tmp_path, reg, identity_store=store)
    out = gw.sync_identity_store_to_registry()
    assert out["ok"] and out["fed"] == 4, out
    assert out["joined"] == 1, out
    assert out["skipped"] == 2, out
    # high-confidence pair: one canonical
    assert reg.canonical_for("telegram", "424242") == \
        reg.canonical_for("discord", "d-1")
    # medium pair: separate canonicals, never merged here
    assert reg.canonical_for("telegram", "555555") != \
        reg.canonical_for("discord", "d-2")
    assert reg.canonical_for("webhook", "forged-1") == ""
    assert reg.canonical_for("sms", "+2348012345678") == ""
    # idempotent re-sync
    out2 = gw.sync_identity_store_to_registry()
    assert out2["ok"] and out2["fed"] == 4


def test_gateway_feed_coalesce_and_device_suffix(tmp_path):
    reg = _reg(tmp_path)
    gw = _gateway(tmp_path, reg)
    first = _msg(
        "whatsapp", "2348012345678:3@s.whatsapp.net")
    gw._feed_member_registry(first)
    assert first.meta["registry_fed"] is True
    # device-suffixed and bare JID are one surface
    assert reg.canonical_for(
        "whatsapp", "2348012345678@s.whatsapp.net") == \
        first.meta["registry_canonical"]
    # repeat sighting stamps from cache, no second write:
    # a name change inside the hour does not refresh yet
    second = _msg(
        "whatsapp", "2348012345678@s.whatsapp.net",
        sender="Ada Renamed")
    gw._feed_member_registry(second)
    assert second.meta["registry_canonical"] == \
        first.meta["registry_canonical"]
    join = reg.identity_join(
        "whatsapp", "2348012345678@s.whatsapp.net")
    assert "Ada Renamed" not in join["aliases"]
    # unknown platform + channel post never mint
    for platform, kind in [("myspace", "dm"),
                           ("telegram", "channel")]:
        m = _msg(platform, "12345", kind=kind)
        gw._feed_member_registry(m)
        assert m.meta["registry_fed"] is False
    assert reg.canonical_for("myspace", "12345") == ""
