"""Wave 25: WhatsApp route capability layer (wa_routes).

Pins: complete honest matrix (supported/partial/unsupported/
unverified, evidence + remedy on every non-supported cell),
capability-best picker (grade > preference > health; official
client never auto-picked; unverified excluded unless opted in),
failover only on actual retryable failure with exactly-once
dedupe, Baileys payload/relay specs incl. sticker annotation
(associationType 11) and channel annotate, JID/LID normalization,
channel invite-code honesty (no fabricated JID), and parity-shaped
export compatible with parity.Cell/ParityMatrix. Fake transport
only — no real traffic.
"""

from __future__ import annotations

import pytest

from nomorals.social.chat import wa_routes as w
from nomorals.social.chat.route_router import (
    DuplicateDeliveryError,
    InMemoryDedupeLedger,
    NoRouteError,
    RouteHealth,
    SendOutcome,
)

REQUIRED_FEATURES = {
    "sticker_save_download", "sticker_react", "channel_annotate",
    "reactions", "edits", "polls", "view_once", "lists_buttons",
    "status", "communities", "business_catalog", "business_labels",
    "broadcast", "disappearing", "pinned", "starred",
    "voice_speed", "voice_transcription",
}


# ── matrix honesty ────────────────────────────────────────────────────


def test_matrix_complete_and_honest():
    assert {f.id for f in w.FEATURES} == REQUIRED_FEATURES
    assert len(w.MATRIX) == len(w.FEATURES) * len(w.WA_ROUTES)
    assert w.matrix_errors() == ()
    for cell in w.MATRIX:
        assert cell.evidence.strip()
        assert "http" not in cell.evidence  # no guessed URLs
        if cell.support is not w.Support.SUPPORTED:
            assert cell.remedy.strip()


def test_sticker_annotation_cells_are_not_overclaimed():
    # The wave's headline verb: spec exists, live proof owed.
    assert w.cell_for("sticker_react", "wa-baileys").support \
        is w.Support.PARTIAL
    assert w.cell_for("sticker_react", "wa-whatsmeow").support \
        is w.Support.UNVERIFIED
    assert w.cell_for("sticker_react", "wa-cloud").support \
        is w.Support.UNSUPPORTED
    assert w.cell_for("channel_annotate", "wa-cloud").support \
        is w.Support.UNSUPPORTED
    assert w.ASSOCIATION_TYPE_STICKER_REACTION == 11


def test_cloud_truth_no_groups_status_edits_polls():
    for feature in ("edits", "polls", "status", "communities",
                    "broadcast", "disappearing"):
        assert w.cell_for(feature, "wa-cloud").support \
            is w.Support.UNSUPPORTED, feature
    assert w.cell_for("lists_buttons", "wa-cloud").support \
        is w.Support.SUPPORTED
    assert w.cell_for("reactions", "wa-cloud").support \
        is w.Support.SUPPORTED


def test_voice_speed_is_client_side_truth():
    for route in ("wa-baileys", "wa-whatsmeow", "wa-cloud"):
        assert w.cell_for("voice_speed", route).support \
            is w.Support.UNSUPPORTED
    assert w.cell_for("voice_speed", "wa-official").support \
        is w.Support.SUPPORTED


# ── picker ────────────────────────────────────────────────────────────


def test_picker_grade_beats_preference():
    # business_labels: baileys supported, whatsmeow partial —
    # preferring whatsmeow must not downgrade the verb.
    ranked = w.rank_routes("business_labels",
                           prefer=("wa-whatsmeow", "wa-baileys"))
    assert [r.route.id for r in ranked] == ["wa-baileys",
                                            "wa-whatsmeow"]


def test_picker_preference_among_equals_and_health():
    ranked = w.rank_routes("reactions",
                           prefer=("wa-baileys", "wa-whatsmeow"))
    assert ranked[0].route.id == "wa-baileys"
    ranked = w.rank_routes(
        "reactions", prefer=("wa-baileys", "wa-whatsmeow"),
        health={"wa-baileys": RouteHealth.DEGRADED,
                "wa-whatsmeow": RouteHealth.HEALTHY})
    # Preference still wins over health among equal grades
    # (owner sovereignty, route_router law).
    assert ranked[0].route.id == "wa-baileys"
    ranked = w.rank_routes(
        "reactions",
        health={"wa-baileys": RouteHealth.DOWN})
    assert [r.route.id for r in ranked] == ["wa-whatsmeow"]


def test_picker_never_auto_picks_official_or_unverified():
    # voice_speed: only the official app can do it → no route,
    # honest fallback named, never a pretend send.
    with pytest.raises(NoRouteError) as exc:
        w.pick_route("voice_speed")
    assert "re-encode" in str(exc.value)
    # sticker_react: whatsmeow unverified is excluded by default…
    ranked = w.rank_routes("sticker_react")
    assert [r.route.id for r in ranked] == ["wa-baileys"]
    # …and included only on explicit opt-in, ranked after partial.
    ranked = w.rank_routes("sticker_react", allow_unverified=True)
    assert [r.route.id for r in ranked] == ["wa-baileys",
                                            "wa-whatsmeow"]
    assert ranked[1].support is w.Support.UNVERIFIED


def test_picker_chat_kind_and_cloud_provisioning():
    # Cloud cannot serve groups even where the verb exists.
    info = w.explain_pick("reactions", chat_kind="group")
    assert "wa-cloud" in info["rejected"]
    assert info["ranked"] == ["wa-whatsmeow", "wa-baileys"]


def test_explain_names_every_loss():
    info = w.explain_pick("sticker_react")
    assert info["ranked"] == ["wa-baileys"]
    assert set(info["rejected"]) == {
        "wa-whatsmeow", "wa-cloud", "wa-official"}
    assert info["fallback"]


# ── dedupe + failover execution ───────────────────────────────────────


def test_dedupe_key_deterministic_and_scoped():
    a = w.make_dedupe_key("sticker_react", "123@g.us",
                          client_id="MSG1")
    b = w.make_dedupe_key("sticker_react", "123@g.us",
                          client_id="MSG1")
    c = w.make_dedupe_key("sticker_react", "123@g.us",
                          client_id="MSG2")
    d = w.make_dedupe_key("reactions", "123@g.us", client_id="MSG1")
    assert a == b and a != c and a != d
    # @c.us and @s.whatsapp.net are the same chat for dedupe.
    e = w.make_dedupe_key("reactions", "2348012345678@c.us",
                          client_id="M")
    f = w.make_dedupe_key("reactions",
                          "2348012345678@s.whatsapp.net",
                          client_id="M")
    assert e == f


def test_execute_success_is_final_no_speculative_second_send():
    transport = w.FakeTransport()
    result = w.execute("reactions", transport, {"emoji": "🔥"},
                       dedupe_key="k1")
    assert result.ok and len(transport.calls) == 1


def test_execute_failover_only_on_retryable_failure():
    transport = w.FakeTransport({
        "wa-whatsmeow": SendOutcome(ok=False, error="bridge down",
                                    retryable=True),
    })
    result = w.execute("reactions", transport, {},
                       dedupe_key="k2")
    assert result.ok and result.route_id == "wa-baileys"
    assert [c[0] for c in transport.calls] == ["wa-whatsmeow",
                                               "wa-baileys"]


def test_execute_definitive_refusal_no_failover_key_released():
    ledger = InMemoryDedupeLedger()
    transport = w.FakeTransport({
        "wa-whatsmeow": SendOutcome(ok=False, error="chat gone",
                                    retryable=False),
    })
    result = w.execute("reactions", transport, {},
                       dedupe_key="k3", ledger=ledger)
    assert not result.ok and len(transport.calls) == 1
    assert ledger.state("k3") == ""  # corrected retry may proceed


def test_execute_delivery_unknown_parks_uncertain():
    ledger = InMemoryDedupeLedger()
    transport = w.FakeTransport({
        "wa-whatsmeow": SendOutcome(ok=False, error="timeout",
                                    retryable=True,
                                    delivery_unknown=True),
    })
    result = w.execute("reactions", transport, {},
                       dedupe_key="k4", ledger=ledger)
    assert result.uncertain and len(transport.calls) == 1
    assert ledger.state("k4") == "uncertain"
    with pytest.raises(DuplicateDeliveryError):
        w.execute("reactions", transport, {}, dedupe_key="k4",
                  ledger=ledger)


def test_execute_completed_key_dedupes_without_sending():
    ledger = InMemoryDedupeLedger()
    transport = w.FakeTransport()
    first = w.execute("reactions", transport, {}, dedupe_key="k5",
                      ledger=ledger)
    second = w.execute("reactions", transport, {}, dedupe_key="k5",
                       ledger=ledger)
    assert first.ok and second.ok and second.deduped
    assert second.message_id == first.message_id
    assert len(transport.calls) == 1


def test_execute_no_route_releases_key_and_names_fallback():
    ledger = InMemoryDedupeLedger()
    with pytest.raises(NoRouteError):
        w.execute("voice_speed", w.FakeTransport(), {},
                  dedupe_key="k6", ledger=ledger)
    assert ledger.state("k6") == ""


def test_execute_requires_dedupe_key():
    with pytest.raises(ValueError):
        w.execute("reactions", w.FakeTransport(), {}, dedupe_key="")


# ── JID / LID / channel refs ──────────────────────────────────────────


def test_normalize_jid_forms():
    assert w.normalize_jid("+234 801 234 5678").jid \
        == "2348012345678@s.whatsapp.net"
    assert w.normalize_jid("2348012345678@c.us").jid \
        == "2348012345678@s.whatsapp.net"
    device = w.normalize_jid("2348012345678:12@s.whatsapp.net")
    assert device.jid == "2348012345678@s.whatsapp.net"
    assert device.device == "12"
    assert w.normalize_jid("2348012345678:12@s.whatsapp.net",
                           keep_device=True).jid \
        == "2348012345678:12@s.whatsapp.net"


def test_normalize_jid_lid_never_rewritten_to_phone():
    lid = w.normalize_jid("123456789012345@lid")
    assert lid.jid == "123456789012345@lid" and lid.is_lid
    assert lid.kind == "dm"


def test_jid_kinds():
    assert w.jid_kind("120363000000000000@g.us") == "group"
    assert w.jid_kind("120363000000000000@newsletter") == "channel"
    assert w.jid_kind("status@broadcast") == "status"
    assert w.jid_kind("123@broadcast") == "broadcast"
    assert w.normalize_jid("120363000000000000@newsletter").kind \
        == "channel"


def test_channel_ref_invite_code_is_not_a_jid():
    ref = w.channel_ref_from_url(
        "https://whatsapp.com/channel/0029VaExampleCode")
    assert ref.invite_code == "0029VaExampleCode"
    assert ref.jid == "" and ref.needs_resolution
    resolved = w.channel_ref_from_url(
        "https://whatsapp.com/channel/0029VaExampleCode",
        resolver=lambda code: "120363000000000000@newsletter")
    assert resolved.jid == "120363000000000000@newsletter"
    assert not resolved.needs_resolution
    direct = w.channel_ref_from_url("120363000000000000@newsletter")
    assert direct.jid == "120363000000000000@newsletter"
    with pytest.raises(ValueError):
        w.channel_ref_from_url("https://example.com/not-a-channel")


# ── Baileys payload / envelope specs ──────────────────────────────────


def test_sticker_reaction_spec_association_type_11():
    parent = w.message_key("120363000000000000@g.us", "ABC123",
                           participant="2348012345678@c.us")
    assert parent["participant"] == "2348012345678@s.whatsapp.net"
    spec = w.sticker_reaction_spec(parent_key=parent,
                                   sticker_media_ref="sticker:cat")
    child = spec["associatedChildMessage"]
    assert child["messageAssociation"]["associationType"] == 11
    assert child["messageAssociation"]["parentMessageKey"] == parent
    assert child["message"]["stickerMessage"]["mimetype"] \
        == "image/webp"
    # Same spec through the generic content builder.
    via = w.content_spec("sticker_reaction", key=parent,
                         media_ref="sticker:cat")
    assert via == spec


def test_channel_annotate_specs():
    emoji = w.channel_annotate_spec(
        channel_jid="120363000000000000@newsletter",
        server_id="42", emoji="🔥")
    assert emoji["method"] == "newsletterReactMessage"
    assert emoji["serverId"] == "42"
    sticker = w.channel_annotate_spec(
        channel_jid="120363000000000000@newsletter",
        server_id="42", sticker_media_ref="sticker:cat")
    assoc = sticker["content"]["associatedChildMessage"][
        "messageAssociation"]
    assert assoc["associationType"] == 11
    assert assoc["parentMessageKey"]["remoteJid"].endswith(
        "@newsletter")
    with pytest.raises(ValueError):
        w.channel_annotate_spec(channel_jid="123@g.us",
                                server_id="1", emoji="🔥")


def test_content_specs_and_validation():
    assert w.content_spec("text", text="hi") == {"text": "hi"}
    poll = w.content_spec("poll", name="Lunch?",
                          values=["a", "b"])
    assert poll["poll"]["selectableCount"] == 1
    with pytest.raises(ValueError):
        w.content_spec("poll", name="x", values=["only"])
    with pytest.raises(ValueError):
        w.content_spec("buttons", text="x",
                       buttons=[{"text": str(i)} for i in range(4)])
    with pytest.raises(ValueError):
        w.content_spec("sticker")
    view_once = w.content_spec(
        "view_once", content={"imageMessage": {"url": "x"}})
    assert "viewOnceMessage" in view_once
    pin = w.content_spec("pin", key={"id": "1"})
    assert pin["type"] == 1
    assert w.content_spec("pin", key={"id": "1"},
                          unpin=True)["type"] == 2


def test_relay_spec_envelope():
    content = w.content_spec("text", text="hello")
    spec = w.relay_spec("2348012345678@c.us", content,
                        message_id="MSG9", timestamp=1700000000,
                        ephemeral_expiration=86400)
    assert spec["method"] == "relayMessage"
    assert spec["generate"] == "generateWAMessageFromContent"
    assert spec["jid"] == "2348012345678@s.whatsapp.net"
    assert spec["options"]["messageId"] == "MSG9"
    assert spec["message"]["key"]["id"] == "MSG9"
    assert spec["message"]["contextInfo"]["expiration"] == 86400


def test_bridge_envelope_carries_verdict():
    env = w.bridge_envelope("sticker_react", "wa-baileys",
                            "123@g.us", {"x": 1}, dedupe_key="k")
    assert env["support"] == "partial"
    assert env["route"] == "wa-baileys" and env["dedupeKey"] == "k"


# ── parity export + route_router integration ──────────────────────────


def test_parity_export_shape_and_completeness():
    cells = w.parity_cells()
    assert len(cells) == len(w.MATRIX)
    for cell in cells:
        assert set(cell) == {"command", "surface", "verdict",
                             "reason", "remedy", "probed"}
        if cell["verdict"] != "works":
            assert cell["remedy"].strip()
    matrix = w.parity_matrix()
    assert matrix.completeness_errors() == ()
    counts = matrix.counts()
    assert sum(counts.values()) == len(w.MATRIX)
    # Unverified cells surface as missing-with-remedy (proof owed),
    # never silently works.
    assert counts["missing"] == sum(
        1 for c in w.MATRIX if c.support is w.Support.UNVERIFIED)
    cell = matrix.cell("sticker_react", "wa-baileys")
    assert cell.verdict.value == "degraded" and cell.remedy


def test_route_router_routes_never_claim_unproven_verbs():
    routes = {r.id: r for r in w.route_router_routes()}
    assert set(routes) == {"wa-baileys", "wa-whatsmeow", "wa-cloud"}
    assert "sticker_react" in routes["wa-baileys"].capabilities
    assert "sticker_react" not in routes["wa-whatsmeow"].capabilities
    assert "voice_speed" not in routes["wa-baileys"].capabilities
    assert routes["wa-cloud"].available is False
    assert routes["wa-cloud"].chat_kinds == frozenset({"dm"})
    provisioned = {r.id: r for r in
                   w.route_router_routes(cloud_provisioned=True)}
    assert provisioned["wa-cloud"].available is True
