"""Wave 25 shared chat themes: wire codec, authority, state, commands.

Fake transport only -- no network, no credentials.  Field numbers
inside ChatThemeSetting are sequential-in-documented-order and
UNVERIFIED against a live capture (see nomorals/themes/wire.py);
these tests pin our encoder/decoder contract, not WhatsApp's.
"""
import hashlib

import pytest

from nomorals.themes import (
    PRESETS,
    Actor,
    Argb,
    ChatKind,
    ChatRef,
    CustomImage,
    FakeThemeTransport,
    FakeUploadTransport,
    Intent,
    LightDarkPair,
    NotFoundError,
    PermissionDeniedError,
    Role,
    ThemeDepartment,
    ThemeSetting,
    TransportError,
    UnsupportedRouteError,
    ValidationError,
    WallpaperKind,
    authorize,
    decode_chat_theme_setting,
    decode_message,
    decode_protocol_message,
    derive_wallpaper_keys,
    encode_chat_theme_setting,
    encode_message,
    encode_protocol_message,
    find_preset,
    hkdf_sha256,
    parse_command,
    parse_fields,
    prepare_custom_image,
    route_capability,
    setting_to_spec,
    validate_dim,
)
from nomorals.themes.wire import WireError

TS = 1_767_000_000_000
GROUP = ChatRef("tenant-a", "120363000000000000@g.us", ChatKind.GROUP)
DM = ChatRef("tenant-a", "15551234567@s.whatsapp.net", ChatKind.DM,
             participants=("15551234567@s.whatsapp.net",
                           "15557654321@s.whatsapp.net"))
CHANNEL = ChatRef("tenant-a", "120363111111111111@newsletter",
                  ChatKind.CHANNEL)
ADMIN = Actor("15550000001@s.whatsapp.net", Role.ADMIN)
MEMBER = Actor("15550000002@s.whatsapp.net", Role.MEMBER)
OWNER = Actor("15550000003@s.whatsapp.net", Role.OWNER)


@pytest.fixture()
def dept(tmp_path):
    d = ThemeDepartment(tmp_path, transport=FakeThemeTransport(),
                        upload_transport=FakeUploadTransport())
    yield d
    d.close()


def custom_image(dim=0.25):
    return CustomImage("/v/t62.7118-24/abc_n.enc", bytes(range(32)),
                       hashlib.sha256(b"enc").digest(),
                       hashlib.sha256(b"plain").digest(), dim)


# --------------------------------------------------------------- ARGB

def test_argb_parse_forms():
    assert Argb.parse("#f00").value == 0xFFFF0000
    assert Argb.parse("#FF69B4").value == 0xFFFF69B4
    assert Argb.parse("#80FF69B4").alpha == 0x80
    assert Argb.parse("0xFF112233").rgb_hex == "#112233"
    assert Argb.parse("pink").value == 0xFFFF69B4
    assert Argb.parse(0xFF000000).hex == "#FF000000"
    for bad in ("#12345", "not-a-colour", "", 0x1_0000_0000, -1, True):
        with pytest.raises(ValidationError):
            Argb.parse(bad)


def test_light_dark_pair_derives_dark_and_rejects_transparent():
    pair = LightDarkPair.of("#FFFFFF")
    assert pair.dark_derived and pair.dark.value < pair.light.value
    pair = LightDarkPair.of("#FFFFFF", "#101010")
    assert not pair.dark_derived and pair.dark.rgb_hex == "#101010"
    with pytest.raises(ValidationError):
        ThemeSetting.solid("#00FFFFFF", "#FF101010", ts=TS)


def test_dim_and_doodle_validation():
    assert validate_dim(0) == 0.0 and validate_dim(1) == 1.0
    for bad in (-0.1, 1.5, 30, float("nan"), float("inf"), "0.5", True):
        with pytest.raises(ValidationError):
            validate_dim(bad)
    with pytest.raises(ValidationError):
        ThemeSetting.solid("#FFFFFF", doodle="yes", ts=TS)
    with pytest.raises(ValidationError):  # doodle colours but doodle off
        ThemeSetting.solid("#FFFFFF", doodle=False,
                           doodle_light="#EEEEEE", doodle_dark="#222222",
                           ts=TS)


def test_presets_catalog():
    assert len(PRESETS) == 9
    assert find_preset("emerald").color_scheme_id == "Emerald@Minimal"
    assert find_preset("Royal Blue").color_scheme_id == "Royal-Blue@Minimal"
    assert find_preset("WhatsApp-Green@Minimal") is not None
    assert find_preset("nope") is None


def test_setting_shape_validation():
    with pytest.raises(ValidationError):  # clear combines with nothing
        ThemeSetting(TS, clear_theme=True, color_scheme_id="Pink@Minimal")
    with pytest.raises(ValidationError):  # empty setting
        ThemeSetting(TS)
    with pytest.raises(ValidationError):  # bad timestamp
        ThemeSetting(0, clear_theme=True)
    with pytest.raises(ValidationError):  # custom descriptor shape
        CustomImage("https://cdn.example/x.enc", bytes(32),
                    bytes(32), bytes(32))
    with pytest.raises(ValidationError):
        CustomImage("/v/x.enc", bytes(16), bytes(32), bytes(32))


# ---------------------------------------------------------------- wire

def roundtrip(setting):
    assert decode_chat_theme_setting(
        encode_chat_theme_setting(setting)) == setting
    assert decode_protocol_message(
        encode_protocol_message(setting)) == setting
    assert decode_message(encode_message(setting)) == setting


def test_wire_roundtrip_all_shapes():
    roundtrip(ThemeSetting.clear(TS))
    roundtrip(ThemeSetting.preset("emerald", TS))
    roundtrip(ThemeSetting.solid("#FF69B4", "#8B008B", doodle=True,
                                 doodle_light="#FFFFFF",
                                 doodle_dark="#202020", ts=TS))
    roundtrip(ThemeSetting.default_wallpaper(doodle=False, ts=TS))
    roundtrip(ThemeSetting.stock("stock-42", dim=0.5, ts=TS))
    roundtrip(ThemeSetting.animated("anim-7", dim=0.0, ts=TS))
    roundtrip(ThemeSetting.custom(custom_image(), ts=TS))
    roundtrip(ThemeSetting.preset(
        "pink", TS, wallpaper_kind=WallpaperKind.SOLID,
        background=LightDarkPair.of("#FFF0F5", "#2A1220"),
        doodle_enabled=True))


def test_wire_envelope_field_numbers():
    # Message{12: ProtocolMessage{2: 34, 30: ChatThemeSetting{...}}}
    fields = parse_fields(encode_message(ThemeSetting.preset("pink", TS)))
    assert [(n, w) for n, w, _ in fields] == [(12, 2)]
    pm = parse_fields(fields[0][2])
    assert pm[0] == (2, 0, 34)
    assert pm[1][0] == 30 and pm[1][1] == 2
    cts = parse_fields(pm[1][2])
    assert cts[0] == (1, 0, TS)
    assert cts[1][0] == 3 and cts[1][2] == b"Pink@Minimal"


def test_wire_presence_dim_zero_and_clear_false():
    wire = encode_chat_theme_setting(
        ThemeSetting.animated("a", dim=0.0, ts=TS))
    decoded = decode_chat_theme_setting(wire)
    assert decoded.dim_level == 0.0  # present, not absent
    setting = ThemeSetting(TS, clear_theme=False,
                           color_scheme_id="Pink@Minimal")
    assert decode_chat_theme_setting(
        encode_chat_theme_setting(setting)).clear_theme is False


def test_wire_unknown_fields_survive_roundtrip():
    setting = ThemeSetting.preset("pink", TS)
    setting.unknown_fields = ((99, 0, 7), (100, 2, b"future"))
    decoded = decode_chat_theme_setting(encode_chat_theme_setting(setting))
    assert decoded.unknown_fields == setting.unknown_fields
    assert encode_chat_theme_setting(decoded) == \
        encode_chat_theme_setting(setting)


def test_wire_rejects_garbage():
    for bad in (b"\xff", b"\x0a\x05ab", b"\x00", b"\x0b\x00"):
        with pytest.raises(WireError):
            decode_chat_theme_setting(bad)
    with pytest.raises(WireError):  # wrong protocol type
        decode_protocol_message(encode_protocol_message(
            ThemeSetting.clear(TS)).replace(b"\x10\x22", b"\x10\x01"))


def test_setting_to_spec_shape():
    spec = setting_to_spec(ThemeSetting.custom(custom_image(), ts=TS))
    pm = spec["protocolMessage"]
    assert pm["type"] == 34
    ci = pm["chatThemeSetting"]["customImage"]
    assert ci["directPath"].startswith("/v/")
    assert len(ci["mediaKey"]) == 32 and ci["dimLevel"] == 0.25
    assert spec["additionalAttributes"] == {"mediatype": "chat_theme"}
    assert bytes.fromhex(spec["wire_hex"]) == encode_message(
        ThemeSetting.custom(custom_image(), ts=TS))


# ---------------------------------------------------------------- media

def test_hkdf_rfc5869_vector():
    okm = hkdf_sha256(bytes.fromhex("0b" * 22),
                      salt=bytes.fromhex("000102030405060708090a0b0c"),
                      info=bytes.fromhex("f0f1f2f3f4f5f6f7f8f9"),
                      length=42)
    assert okm.hex() == (
        "3cb25f25faacd57a90434f64d0362f2a2d2d0a90cf1a5a4c5db02d56ecc4c5"
        "bf34007208d5b887185865")


def test_wallpaper_key_derivation_layout():
    keys = derive_wallpaper_keys(bytes(32))
    assert (len(keys.iv), len(keys.cipher_key), len(keys.mac_key),
            len(keys.ref_key)) == (16, 32, 32, 32)
    assert derive_wallpaper_keys(bytes(32)) == keys  # deterministic
    assert derive_wallpaper_keys(bytes(32), info=b"other") != keys
    with pytest.raises(ValidationError):
        derive_wallpaper_keys(bytes(16))


def test_prepare_custom_image_fake_upload():
    transport = FakeUploadTransport()
    image = prepare_custom_image(b"\xff\xd8fake-jpeg", transport,
                                 media_key=bytes(32), dim=0.3)
    assert image.direct_path.startswith("/v/")
    assert image.file_sha256 == hashlib.sha256(b"\xff\xd8fake-jpeg").digest()
    assert len(image.file_enc_sha256) == 32
    assert transport.uploads[0]["media_type"] == "chat-wallpaper-image"
    assert transport.uploads[0]["mms_type"] == "image"
    assert "redacted" in repr(image)
    with pytest.raises(TransportError):
        prepare_custom_image(b"x", FakeUploadTransport(fail=True))
    with pytest.raises(ValidationError):
        prepare_custom_image(b"", transport)


# ------------------------------------------------------------ authority

def test_authority_group_admin_not_owner_only():
    authorize(GROUP, ADMIN)            # any group admin
    authorize(GROUP, OWNER)
    authorize(GROUP, Actor("x", Role.SUPERADMIN))
    with pytest.raises(PermissionDeniedError):
        authorize(GROUP, MEMBER)
    authorize(CHANNEL, ADMIN)
    with pytest.raises(PermissionDeniedError):
        authorize(CHANNEL, MEMBER)


def test_authority_dm_either_party_and_unknown_fails_closed():
    authorize(DM, Actor("15551234567@s.whatsapp.net"))
    authorize(DM, Actor("15557654321@s.whatsapp.net"))
    with pytest.raises(PermissionDeniedError):
        authorize(DM, Actor("19999999999@s.whatsapp.net", Role.ADMIN))
    with pytest.raises(PermissionDeniedError):
        authorize(ChatRef("t", "123@broadcast", ChatKind.UNKNOWN), ADMIN)
    # system owner is an operator override, never a requirement
    authorize(GROUP, Actor("op", is_system_owner=True))


def test_chatref_from_jid():
    assert ChatRef.from_jid("t", "1@g.us").kind is ChatKind.GROUP
    assert ChatRef.from_jid("t", "1@newsletter").kind is ChatKind.CHANNEL
    assert ChatRef.from_jid("t", "1@s.whatsapp.net").kind is ChatKind.DM
    assert ChatRef.from_jid("t", "1@lid").kind is ChatKind.DM


# ------------------------------------------------------------- commands

def test_parse_commands():
    r = parse_command(".theme emerald")
    assert r.ok and r.intent.action == "set_preset"
    assert r.intent.params["color_scheme_id"] == "Emerald@Minimal"
    r = parse_command(".theme #FF69B4 #8B008B doodle")
    assert r.intent.action == "set_solid" and r.intent.params["doodle"]
    r = parse_command(".theme #FF69B4 no-doodle")
    assert r.intent.params["doodle"] is False
    assert parse_command(".theme clear").intent.action == "clear_theme"
    assert parse_command(".theme undo").intent.action == "undo_theme"
    assert parse_command(".theme").intent.action == "list_presets"
    assert parse_command(".themecheck").intent.action == "check_theme"
    r = parse_command(".bubblecolor pink")
    assert r.intent.action == "set_bubble_color"
    assert r.intent.params["color_scheme_id"] == "Pink@Minimal"
    r = parse_command(".bubblecolor #123456")
    assert r.intent.params["argb"] == 0xFF123456
    r = parse_command(".wallpaper")
    assert r.intent.action == "set_wallpaper_image"
    assert r.intent.params["requires_attachment"]
    r = parse_command(".wallpaper dim 30%")
    assert r.intent.params == {"dim": 0.3}
    r = parse_command(".wallpaper stock beach-1 0.2")
    assert r.intent.action == "set_wallpaper_stock"
    assert r.intent.params == {"id": "beach-1", "dim": 0.2}


def test_parse_command_failures_have_no_intent():
    for text in (".theme notatheme", ".bubblecolor", ".wallpaper dim 30",
                 ".wallpaper dim 2", ".unknowncmd x", ""):
        r = parse_command(text)
        assert not r.ok and r.intent is None
    with pytest.raises(Exception):
        Intent("drop_tables")


# -------------------------------------------------------------- service

def test_service_apply_records_state_and_history(dept):
    result = dept.set_preset(GROUP, ADMIN, "emerald")
    assert result.receipt == "fake-1"
    assert dept.transport.sent[0]["chat_id"] == GROUP.chat_id
    assert decode_message(dept.transport.sent[0]["wire"]) \
        .color_scheme_id == "Emerald@Minimal"
    assert "Emerald" in dept.check(GROUP)
    assert len(dept.store.history(GROUP)) == 1


def test_service_member_denied_and_nothing_sent(dept):
    with pytest.raises(PermissionDeniedError):
        dept.set_preset(GROUP, MEMBER, "pink")
    assert dept.transport.sent == []
    assert dept.store.current(GROUP) is None
    reply = dept.handle_command(GROUP, MEMBER, ".theme pink")
    assert reply.startswith("⛔") and dept.transport.sent == []


def test_service_failed_send_leaves_state_unchanged(tmp_path):
    dept = ThemeDepartment(tmp_path,
                           transport=FakeThemeTransport(fail=True))
    with pytest.raises(TransportError):
        dept.set_preset(GROUP, ADMIN, "pink")
    assert dept.store.current(GROUP) is None
    assert dept.store.history(GROUP) == []
    dept.close()


def test_service_clear_and_undo(dept):
    dept.set_preset(GROUP, ADMIN, "emerald")
    dept.set_solid(GROUP, ADMIN, "#FF69B4", "#8B008B", doodle=True)
    result = dept.undo(GROUP, ADMIN)
    assert result.setting.color_scheme_id == "Emerald@Minimal"
    assert "undone" in result.reply
    dept.clear(GROUP, ADMIN)
    assert dept.store.current(GROUP).clear_theme is True
    assert [e.action for e in dept.store.history(GROUP)] == \
        ["clear", "undo", "set", "set"]


def test_service_undo_first_change_clears_and_empty_raises(dept):
    with pytest.raises(NotFoundError):
        dept.undo(GROUP, ADMIN)
    dept.set_preset(GROUP, ADMIN, "pink")
    assert dept.undo(GROUP, ADMIN).setting.clear_theme is True


def test_service_wallpaper_image_and_dim(dept):
    dept.set_wallpaper_image(GROUP, ADMIN, b"\xff\xd8img", dim=0.2)
    current = dept.store.current(GROUP)
    assert current.wallpaper_kind is WallpaperKind.CUSTOM
    assert current.custom_image.dim_level == 0.2
    dept.set_dim(GROUP, ADMIN, 0.6)
    assert dept.store.current(GROUP).custom_image.dim_level == 0.6
    # descriptor (incl. media key) survives the store for undo
    dept.undo(GROUP, ADMIN)
    assert dept.store.current(GROUP).custom_image.dim_level == 0.2
    assert dept.upload_transport.uploads[0]["mms_type"] == "image"


def test_service_dim_without_wallpaper_and_bubble_argb(dept):
    with pytest.raises(Exception):
        dept.set_dim(GROUP, ADMIN, 0.5)
    result = dept.set_bubble_color(GROUP, ADMIN, argb="#123456")
    assert "no bubble-only" in result.reply
    assert dept.store.current(GROUP).background.light.rgb_hex == "#123456"


def test_service_tenant_isolation(dept):
    other = ChatRef("tenant-b", GROUP.chat_id, ChatKind.GROUP)
    dept.set_preset(GROUP, ADMIN, "emerald")
    assert dept.store.current(other) is None
    assert "no shared theme" in dept.check(other)
    with pytest.raises(NotFoundError):
        dept.undo(other, ADMIN)


def test_service_handle_command_end_to_end(dept):
    assert "Emerald" in dept.handle_command(GROUP, ADMIN, ".theme emerald")
    assert "Emerald" in dept.handle_command(GROUP, MEMBER, ".themecheck")
    assert "attach" in dept.handle_command(GROUP, ADMIN, ".wallpaper")
    reply = dept.handle_command(GROUP, ADMIN, ".wallpaper",
                                image_bytes=b"\xff\xd8img")
    assert "custom wallpaper" in reply
    assert "dim" in dept.handle_command(GROUP, ADMIN, ".wallpaper dim 40%")
    assert "cleared" in dept.handle_command(GROUP, ADMIN, ".theme clear")
    assert "chat themes:" in dept.handle_command(GROUP, MEMBER, ".theme")


def test_service_unsupported_route_refuses(tmp_path):
    dept = ThemeDepartment(tmp_path, route="whatsapp_cloud_api")
    with pytest.raises(UnsupportedRouteError):
        dept.set_preset(GROUP, ADMIN, "pink")
    assert dept.transport.sent == []
    dept.close()
    assert route_capability("whatsapp_cloud_api").support == "unsupported"
    assert route_capability("baileys_upstream").support == "unsupported"
    assert route_capability("baileys_vendored_fork").support == "unverified"
    assert route_capability("whatsmeow").support == "unverified"


# ------------------------------------------- sender-rights preflight
# Rule (credited to the third-party 'Rich Cards' snippet logic, see
# git history): WhatsApp silently discards a group theme
# unless the *sender* can edit group info (sender admin OR
# edit-info=all-members); 1:1 works regardless.  The command actor
# and the sending account are different principals.
from nomorals.themes import (  # noqa: E402
    SENT_UNVERIFIED,
    SENT_UNVERIFIED_DISCARDED_RISK,
    CheckStatus,
    DiscardPredictedError,
    EditInfoSetting,
    SenderContext,
    preflight,
)

BOT = "15559990000@s.whatsapp.net"
SENDER_ADMIN = SenderContext(BOT, Role.ADMIN, EditInfoSetting.ADMINS_ONLY)
SENDER_MEMBER_ALL = SenderContext(BOT, Role.MEMBER,
                                  EditInfoSetting.ALL_MEMBERS)
SENDER_MEMBER_LOCKED = SenderContext(BOT, Role.MEMBER,
                                     EditInfoSetting.ADMINS_ONLY)


def test_preflight_group_discard_matrix():
    ok = preflight(GROUP, "baileys_vendored_fork", sender=SENDER_ADMIN)
    assert ok.verdict == "ok" and not ok.discard_risk
    assert ok.verification_state() == SENT_UNVERIFIED
    # member sender is fine when edit-info allows all members
    ok = preflight(GROUP, "baileys_vendored_fork",
                   sender=SENDER_MEMBER_ALL)
    assert ok.verdict == "ok"
    # member sender + admins-only edit-info: discard predicted
    bad = preflight(GROUP, "baileys_vendored_fork",
                    sender=SENDER_MEMBER_LOCKED)
    assert bad.verdict == "discard_predicted" and bad.discard_predicted
    assert bad.verification_state() == SENT_UNVERIFIED_DISCARDED_RISK
    remedies = " ".join(bad.remedies)
    assert "Make the bot a group admin" in remedies
    assert "Edit group info → All members" in remedies
    by_key = {i.key: i for i in bad.items}
    assert by_key["chat_kind"].status is CheckStatus.PASS
    assert by_key["sender_admin"].status is CheckStatus.FAIL
    assert by_key["edit_info"].status is CheckStatus.FAIL
    assert by_key["route"].status is CheckStatus.UNKNOWN  # unverified


def test_preflight_unknowns_are_risk_never_pass():
    for sender in (None, SenderContext(),
                   SenderContext(BOT, Role.MEMBER),       # edit unknown
                   SenderContext(BOT, None,
                                 EditInfoSetting.ADMINS_ONLY),
                   SenderContext(BOT, None, EditInfoSetting.UNKNOWN)):
        report = preflight(GROUP, "baileys_vendored_fork", sender=sender)
        assert report.verdict == "unknown_risk", sender
        assert report.discard_risk and not report.discard_predicted
        assert report.remedies  # exact remedy per unknown right
    # one known-good right is enough even if the other is unknown
    assert preflight(GROUP, "baileys_vendored_fork",
                     sender=SenderContext(BOT, Role.ADMIN)).verdict == "ok"
    assert preflight(
        GROUP, "baileys_vendored_fork",
        sender=SenderContext(BOT, None,
                             EditInfoSetting.ALL_MEMBERS)).verdict == "ok"


def test_preflight_dm_unaffected_and_route_cells():
    # 1:1 works even for a member sender in a "locked" context
    report = preflight(DM, "baileys_vendored_fork",
                       sender=SENDER_MEMBER_LOCKED)
    assert report.verdict == "ok"
    by_key = {i.key: i for i in report.items}
    assert by_key["sender_admin"].status is CheckStatus.NOT_APPLICABLE
    assert by_key["edit_info"].status is CheckStatus.NOT_APPLICABLE
    # unsupported route blocks even a DM; unknown route is risk
    assert preflight(DM, "whatsapp_cloud_api",
                     sender=SENDER_ADMIN).verdict == "blocked"
    assert preflight(GROUP, "no_such_route",
                     sender=SENDER_ADMIN).verdict == "unknown_risk"
    unknown = ChatRef("t", "123@broadcast", ChatKind.UNKNOWN)
    assert preflight(unknown, "baileys_vendored_fork",
                     sender=SENDER_ADMIN).verdict == "blocked"
    # channel: known admin passes, otherwise risk (not predicted)
    assert preflight(CHANNEL, "baileys_vendored_fork",
                     sender=SENDER_ADMIN).verdict == "ok"
    assert preflight(CHANNEL, "baileys_vendored_fork",
                     sender=SENDER_MEMBER_LOCKED).verdict == "unknown_risk"


def test_sender_context_from_group_metadata():
    meta = {"restrict": True, "announce": False, "owner": "owner@x",
            "participants": [{"id": BOT, "admin": None},
                             {"id": "a@x", "admin": "admin"}]}
    ctx = SenderContext.from_group_metadata(meta, BOT)
    assert ctx.role is Role.MEMBER
    assert ctx.edit_info is EditInfoSetting.ADMINS_ONLY
    assert ctx.can_edit_group_info is False
    assert ctx.provenance["edit_info"] == "group-metadata.restrict"
    # announce (who may send) must not be read as edit-info
    ctx = SenderContext.from_group_metadata(
        {"announce": True, "participants": [{"id": BOT,
                                             "admin": "superadmin"}]}, BOT)
    assert ctx.role is Role.SUPERADMIN
    assert ctx.edit_info is EditInfoSetting.UNKNOWN
    assert ctx.can_edit_group_info is True
    ctx = SenderContext.from_group_metadata(
        {"restrict": False, "owner": BOT, "participants": []}, BOT)
    assert ctx.role is Role.OWNER
    assert ctx.edit_info is EditInfoSetting.ALL_MEMBERS
    ctx = SenderContext.from_group_metadata({"participants": []}, BOT)
    assert ctx.role is None and ctx.can_edit_group_info is None
    assert EditInfoSetting.parse(True) is EditInfoSetting.ADMINS_ONLY
    assert EditInfoSetting.parse("all-members") is \
        EditInfoSetting.ALL_MEMBERS
    with pytest.raises(Exception):
        EditInfoSetting.parse("sometimes")


def test_service_refuses_discard_predicted_pre_send(dept):
    dept.set_preset(GROUP, ADMIN, "emerald", sender=SENDER_ADMIN)
    sent_before = len(dept.transport.sent)
    with pytest.raises(DiscardPredictedError) as exc:
        dept.set_preset(GROUP, ADMIN, "pink",
                        sender=SENDER_MEMBER_LOCKED)
    assert "silently discards" in str(exc.value)
    assert "Make the bot a group admin" in str(exc.value)
    assert "Edit group info → All members" in str(exc.value)
    assert exc.value.report.verdict == "discard_predicted"
    # nothing sent, recorded theme untouched, attempt recorded
    assert len(dept.transport.sent) == sent_before
    assert dept.store.current(GROUP).color_scheme_id == "Emerald@Minimal"
    last = dept.store.last_attempt(GROUP)
    assert last.outcome == "refused-discard-predicted"
    assert last.checklist["verdict"] == "discard_predicted"
    # command surface: refusal reply with remedy, never success
    reply = dept.handle_command(GROUP, ADMIN, ".theme pink",
                                sender=SENDER_MEMBER_LOCKED)
    assert reply.startswith("⛔") and "silently discards" in reply
    assert len(dept.transport.sent) == sent_before
    # wallpaper refuses before spending an upload
    with pytest.raises(DiscardPredictedError):
        dept.set_wallpaper_image(GROUP, ADMIN, b"\xff\xd8img",
                                 sender=SENDER_MEMBER_LOCKED)
    assert dept.upload_transport.uploads == []


def test_service_forced_discard_send_is_labelled_not_recorded(dept):
    result = dept.set_preset(GROUP, ADMIN, "pink",
                             sender=SENDER_MEMBER_LOCKED,
                             allow_discard_risk=True)
    assert len(dept.transport.sent) == 1  # diagnostic send went out
    assert result.verification_state == SENT_UNVERIFIED_DISCARDED_RISK
    assert "predicted to discard" in result.reply
    assert "NOT recorded" in result.reply
    assert dept.store.current(GROUP) is None  # no phantom theme
    assert dept.store.history(GROUP) == []
    last = dept.store.last_attempt(GROUP)
    assert last.outcome == "sent"
    assert last.verification_state == SENT_UNVERIFIED_DISCARDED_RISK


def test_service_unknown_sender_rights_warn_discarded_risk(dept):
    result = dept.set_preset(GROUP, ADMIN, "emerald")  # no sender info
    assert result.verification_state == SENT_UNVERIFIED_DISCARDED_RISK
    assert "may silently discard" in result.reply
    assert "not confirmed applied" in result.reply
    assert result.warnings  # per-missing-right warnings carried
    # recorded, but themecheck labels the last attempt honestly
    assert dept.store.current(GROUP) is not None
    check = dept.check(GROUP, ADMIN)
    assert SENT_UNVERIFIED_DISCARDED_RISK in check


def test_service_known_good_sender_sent_unverified_only(dept):
    for sender in (SENDER_ADMIN, SENDER_MEMBER_ALL):
        result = dept.set_preset(GROUP, ADMIN, "emerald", sender=sender)
        assert result.verification_state == SENT_UNVERIFIED
        assert "sent-unverified" in result.reply
        assert "discard" not in result.reply
    # DM: member sender fine, either party as actor
    dm_actor = Actor("15551234567@s.whatsapp.net")
    result = dept.set_preset(DM, dm_actor, "pink",
                             sender=SENDER_MEMBER_LOCKED)
    assert result.verification_state == SENT_UNVERIFIED


def test_themecheck_diagnostics_equivalent(dept):
    dept.set_preset(GROUP, ADMIN, "emerald", sender=SENDER_ADMIN)
    text = dept.handle_command(GROUP, MEMBER, ".themecheck",
                               sender=SENDER_MEMBER_LOCKED)
    assert "Emerald" in text                       # recorded theme
    assert "authority checklist" in text
    assert "discard_predicted" in text             # sender checklist
    assert "Make the bot a group admin" in text    # exact remedy
    assert "last attempt: set -> sent" in text     # last outcome
    assert SENT_UNVERIFIED in text
    assert "route baileys_vendored_fork: unverified" in text
    assert "field provenance" in text
    assert "ChatThemeSetting.* = 1" in text and "UNVERIFIED" in text
    d = dept.diagnostics(GROUP, ADMIN, sender=SENDER_MEMBER_LOCKED)
    assert d["recorded_theme"] and "Emerald" in d["recorded_theme"]
    assert d["authority_checklist"]["verdict"] == "discard_predicted"
    assert d["last_attempt"]["outcome"] == "sent"
    assert d["route"]["support"] == "unverified"
    assert d["field_provenance"]["ProtocolMessage.type"]["field"] == 2
    # attempts are tenant-isolated like state
    other = ChatRef("tenant-b", GROUP.chat_id, ChatKind.GROUP)
    assert dept.store.last_attempt(other) is None
    assert "last attempt: none recorded" in dept.check(other)


def test_attempts_record_actor_route_and_transport_refusals(tmp_path):
    dept = ThemeDepartment(tmp_path, transport=FakeThemeTransport())
    with pytest.raises(PermissionDeniedError):
        dept.set_preset(GROUP, MEMBER, "pink", sender=SENDER_ADMIN)
    assert dept.store.last_attempt(GROUP).outcome == "refused-actor"
    dept.close()
    dept = ThemeDepartment(tmp_path, route="whatsapp_cloud_api")
    with pytest.raises(UnsupportedRouteError):
        dept.set_preset(GROUP, ADMIN, "pink", sender=SENDER_ADMIN)
    assert dept.store.last_attempt(GROUP).outcome == "refused-route"
    dept.close()
    dept = ThemeDepartment(tmp_path,
                           transport=FakeThemeTransport(fail=True))
    with pytest.raises(TransportError):
        dept.set_preset(GROUP, ADMIN, "pink", sender=SENDER_ADMIN)
    last = dept.store.last_attempt(GROUP)
    assert last.outcome == "transport-failed"
    assert dept.store.current(GROUP) is None
    dept.close()
