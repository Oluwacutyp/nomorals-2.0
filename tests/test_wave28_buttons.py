"""Wave 28 builder F: native WA interactive buttons.

Quick-reply / CTA url-call-copy / list / native-flow (single &
multi select, date/time, address, payment), bound taps
(tenant/room/member, expiry, exactly-once per tap message id),
numbered fallback, Telegram parity, arena/economy menus on the
native spec, honest route cells.  Fake transports only.
"""
import json

import pytest

from nomorals.social.chat import interactive as ix
from nomorals.social.chat.interactive import (
    Action, ButtonKind, InteractiveError, InteractiveRegistry,
    TapContext, dispatch_numbered, dispatch_tap, parse_tap)

NOW = 1_800_000_000.0


def reg():
    return InteractiveRegistry()


def bound(spec, registry=None, **kw):
    registry = registry or reg()
    args = dict(tenant="whatsapp:g1", room="g1", member="111",
                now=NOW)
    args.update(kw)
    return registry, registry.register(spec, **args)


def ctx(**kw):
    args = dict(tenant="whatsapp:g1", room="g1", member="111",
                message_id="tap-1")
    args.update(kw)
    return TapContext(**args)


def qr_spec():
    return ix.quick_reply_message("Pick one", [
        Action("checkin", "✅ Check-in", command="arena_checkin"),
        Action("wallet", "👛 Wallet", command="arena_wallet"),
    ], header="Arena", footer="tap or type")


# ── builders / validation ────────────────────────────────────────────

def test_quick_reply_cap_and_validation():
    with pytest.raises(InteractiveError):
        ix.quick_reply_message("x", [
            Action(f"a{i}", f"A{i}", command=f"c{i}")
            for i in range(4)])
    with pytest.raises(InteractiveError):
        Action("bad id!", "X", command="c")
    with pytest.raises(InteractiveError):
        Action("a", "X")  # quick reply without command
    with pytest.raises(InteractiveError):
        Action("a", "X", kind=ButtonKind.CTA_URL, url="ftp://x")
    with pytest.raises(InteractiveError):
        Action("a", "X", kind=ButtonKind.CTA_CALL, phone="12")
    with pytest.raises(InteractiveError):
        Action("a", "X", kind=ButtonKind.CTA_COPY, copy_text=" ")


def test_cta_card_one_url_and_phone_normalised():
    spec = ix.cta_message("Card", [
        Action("go", "Go", command="arena_home"),
        Action("site", "Site", kind=ButtonKind.CTA_URL,
               url="https://example.com"),
        Action("call", "Call", kind=ButtonKind.CTA_CALL,
               phone="+234 801 234 5678"),
        Action("copy", "Copy code", kind=ButtonKind.CTA_COPY,
               copy_text="ABC123"),
    ])
    assert spec.action("call").phone == "+2348012345678"
    with pytest.raises(InteractiveError):
        ix.cta_message("x", [
            Action("u1", "U1", kind=ButtonKind.CTA_URL,
                   url="https://a.example"),
            Action("u2", "U2", kind=ButtonKind.CTA_URL,
                   url="https://b.example")])


def test_list_and_select_row_cap():
    rows = [{"id": f"r{i}", "title": f"Row {i}",
             "command": f"cmd{i}"} for i in range(11)]
    with pytest.raises(InteractiveError):
        ix.list_message("x", [{"title": "S", "rows": rows}])
    spec = ix.single_select_message(
        "Menu", [{"title": "S", "rows": rows[:10]}],
        button_text="Open menu")
    assert spec.form == "single_select"
    assert len(spec.all_actions()) == 10


def test_native_flow_builders_validate():
    with pytest.raises(InteractiveError):
        ix.date_time_message("When?", action_id="when", label="Pick",
                             command="book", mode="year")
    with pytest.raises(InteractiveError):
        ix.payment_message("Pay", action_id="pay", label="Pay",
                           command="pay_cmd", amount_minor=10.5,
                           currency="NGN", reference="r1")
    with pytest.raises(InteractiveError):
        ix.payment_message("Pay", action_id="pay", label="Pay",
                           command="pay_cmd", amount_minor=100,
                           currency="ngn", reference="r1")
    spec = ix.payment_message("Pay", action_id="pay", label="Pay",
                              command="pay_cmd", amount_minor=500_00,
                              currency="NGN", reference="r1")
    assert spec.action("pay").params["amount_minor"] == 500_00


# ── renders per route ────────────────────────────────────────────────

def test_baileys_and_whatsmeow_native_flow_shape():
    registry, b = bound(qr_spec())
    for render in (ix.render_baileys, ix.render_whatsmeow):
        out = render(b)
        im = out["content"]["interactiveMessage"]
        buttons = im["nativeFlowMessage"]["buttons"]
        assert [x["name"] for x in buttons] == ["quick_reply"] * 2
        params = json.loads(buttons[0]["buttonParamsJson"])
        assert params["id"] == b.wire_id("checkin")
        assert params["display_text"] == "✅ Check-in"
        assert "1. ✅ Check-in" in out["fallback_text"]
        assert out["bound"] is True


def test_cta_native_flow_params():
    spec = ix.cta_message("Card", [
        Action("site", "Site", kind=ButtonKind.CTA_URL,
               url="https://example.com"),
        Action("call", "Call", kind=ButtonKind.CTA_CALL,
               phone="+2348012345678"),
        Action("copy", "Copy", kind=ButtonKind.CTA_COPY,
               copy_text="ABC123")])
    out = ix.render_baileys(spec)
    buttons = out["content"]["interactiveMessage"][
        "nativeFlowMessage"]["buttons"]
    assert [b["name"] for b in buttons] == [
        "cta_url", "cta_call", "cta_copy"]
    params = [json.loads(b["buttonParamsJson"]) for b in buttons]
    assert params[0]["url"] == "https://example.com"
    assert params[1]["phone_number"] == "+2348012345678"
    assert params[2]["copy_code"] == "ABC123"


def test_single_and_multi_select_params():
    sections = [{"title": "Main", "rows": [
        Action("a", "A", command="cmd_a",
               kind=ButtonKind.SINGLE_SELECT),
        Action("b", "B", command="cmd_b",
               kind=ButtonKind.SINGLE_SELECT)]}]
    registry, b = bound(ix.single_select_message("Menu", sections))
    out = ix.render_baileys(b)
    button = out["content"]["interactiveMessage"][
        "nativeFlowMessage"]["buttons"][0]
    assert button["name"] == "single_select"
    params = json.loads(button["buttonParamsJson"])
    assert params["sections"][0]["rows"][0]["id"] == b.wire_id("a")
    multi = ix.multi_select_message("Pick many", sections)
    out = ix.render_baileys(multi)
    assert out["content"]["interactiveMessage"][
        "nativeFlowMessage"]["buttons"][0]["name"] == "multi_select"


def test_list_message_shape_and_cloud_payloads():
    spec = ix.list_message("Choose", [{"title": "S", "rows": [
        Action("a", "Alpha", command="cmd_a", kind=ButtonKind.LIST,
               description="first")]}], title="Menu",
        button_text="Open")
    registry, b = bound(spec)
    lm = ix.render_baileys(b)["content"]["listMessage"]
    assert lm["sections"][0]["rows"][0]["rowId"] == b.wire_id("a")
    cloud = ix.render_cloud(b, to="2348012345678")
    assert cloud["payload"]["interactive"]["type"] == "list"
    assert cloud["payload"]["to"] == "2348012345678"
    cloud_qr = ix.render_cloud(qr_spec())
    action = cloud_qr["payload"]["interactive"]["action"]
    assert action["buttons"][0]["reply"]["title"] == "✅ Check-in"
    cta = ix.cta_message("x", [Action(
        "site", "Site", kind=ButtonKind.CTA_URL,
        url="https://example.com")])
    assert ix.render_cloud(cta)["payload"]["interactive"][
        "type"] == "cta_url"
    with pytest.raises(InteractiveError):
        ix.render_cloud(ix.cta_message("x", [Action(
            "call", "Call", kind=ButtonKind.CTA_CALL,
            phone="+2348012345678")]))


def test_telegram_parity_and_gaps():
    registry, b = bound(ix.cta_message("Card", [
        Action("go", "Go", command="arena_home"),
        Action("site", "Site", kind=ButtonKind.CTA_URL,
               url="https://example.com"),
        Action("call", "Call", kind=ButtonKind.CTA_CALL,
               phone="+2348012345678")]))
    out = ix.render_telegram(b)
    flat = [btn for row in out["reply_markup"]["inline_keyboard"]
            for btn in row]
    assert {"text": "Go",
            "callback_data": b.wire_id("go")} in flat
    assert {"text": "Site", "url": "https://example.com"} in flat
    assert any("cta_call" in g for g in out["gaps"])
    assert "+2348012345678" in out["fallback_text"]


def test_choose_render_honest_degradation():
    registry, b = bound(qr_spec())
    # partial on bridges: native render, fallback rides along
    out = ix.choose_render(b, "wa-baileys")
    assert out["form"] == "buttons" and out["degraded"] == []
    # official client / userbot: numbered, named
    for route in ("wa-official", "telegram-userbot"):
        out = ix.choose_render(b, route)
        assert out["form"] == "numbered" and out["degraded"]
    # CTA on baileys is unverified: fallback unless opted in
    registry2, cta = bound(ix.cta_message("x", [Action(
        "site", "Site", kind=ButtonKind.CTA_URL,
        url="https://example.com")]))
    assert ix.choose_render(cta, "wa-baileys")["form"] == "numbered"
    assert ix.choose_render(
        cta, "wa-baileys",
        allow_unverified=True)["form"] == "buttons"
    # date/time on cloud: unsupported -> numbered with typed prompt
    registry3, dt = bound(ix.date_time_message(
        "When?", action_id="when", label="Pick a time",
        command="book"))
    out = ix.choose_render(dt, "wa-cloud")
    assert out["form"] == "numbered"
    assert any("date_time" in d for d in out["degraded"])


def test_cells_complete_and_honest():
    for kind in ButtonKind:
        for route in ix.ROUTES:
            cell = ix.cell_for(kind, route)
            assert cell["support"] in (
                "supported", "partial", "unverified", "unsupported")
            assert cell["evidence"] and cell["fallback"]
            assert cell["probed"] is False
    # no fake live claims on personal routes
    assert ix.cell_for("quick_reply", "wa-baileys")["support"] \
        == "partial"
    assert ix.cell_for("cta_url", "wa-whatsmeow")["support"] \
        == "unverified"
    assert ix.cell_for("payment", "wa-cloud")["support"] \
        == "unsupported"
    assert ix.cell_for("quick_reply", "telegram-bot")["support"] \
        == "supported"


def test_bridge_buttons_legacy_rows_and_degraded_cta():
    registry, b = bound(ix.cta_message("Card", [
        Action("go", "Go", command="arena_home"),
        Action("site", "Site", kind=ButtonKind.CTA_URL,
               url="https://example.com")]))
    out = ix.bridge_buttons(b)
    assert out["buttons"] == [[["Go", b.wire_id("go")]]]
    assert out["degraded"][0]["kind"] == "cta_url"


# ── tap parsing ──────────────────────────────────────────────────────

def test_parse_tap_all_shapes():
    wire = "ix:abc123:checkin"
    shapes = [
        {"buttonsResponseMessage": {
            "selectedButtonId": wire,
            "contextInfo": {"stanzaId": "m0"}}},
        {"templateButtonReplyMessage": {"selectedId": wire}},
        {"listResponseMessage": {
            "singleSelectReply": {"selectedRowId": wire}}},
        {"interactiveResponseMessage": {
            "nativeFlowResponseMessage": {
                "name": "quick_reply",
                "paramsJson": json.dumps({"id": wire})}}},
        {"interactive": {"type": "button_reply",
                         "button_reply": {"id": wire,
                                          "title": "Check-in"}}},
        {"interactive": {"type": "list_reply",
                         "list_reply": {"id": wire, "title": "A"}}},
        {"interactive": {"type": "nfm_reply", "nfm_reply": {
            "response_json": json.dumps({"id": wire})}}},
        {"callback_data": wire, "message": {"message_id": 42}},
        f"/{wire}",
        {"text": f"/{wire}"},
    ]
    for shape in shapes:
        tap = parse_tap(shape)
        assert tap is not None, shape
        assert tap.token == "abc123" and tap.action_id == "checkin"
    assert parse_tap("hello") is None
    assert parse_tap({"conversation": "hi"}) is None
    assert parse_tap(None) is None


# ── bound dispatch: exactly once, no cross-room ─────────────────────

def test_dispatch_routes_registered_command_once():
    registry, b = bound(qr_spec())
    calls = []
    handler = lambda c, a, p, ctx: calls.append((c, a)) or "done"
    payload = {"interactiveResponseMessage": {
        "nativeFlowResponseMessage": {
            "name": "quick_reply",
            "paramsJson": json.dumps({"id": b.wire_id("checkin")})}}}
    result = dispatch_tap(payload, ctx(), handler,
                          registry=registry, now=NOW)
    assert result.status == "dispatched"
    assert result.command == "arena_checkin" and result.value == "done"
    # redelivery of the same tap message id: duplicate, no re-run
    again = dispatch_tap(payload, ctx(), handler,
                         registry=registry, now=NOW)
    assert again.status == "duplicate" and len(calls) == 1
    # a fresh tap message id is a fresh tap
    fresh = dispatch_tap(payload, ctx(message_id="tap-2"), handler,
                         registry=registry, now=NOW)
    assert fresh.status == "dispatched" and len(calls) == 2


def test_tap_cannot_cross_rooms_or_members():
    registry, b = bound(qr_spec())
    handler = lambda *a: pytest.fail("must not dispatch")
    wire = b.wire_id("checkin")
    cross = dispatch_tap(wire, ctx(tenant="whatsapp:g2", room="g2"),
                         handler, registry=registry, now=NOW)
    assert cross.status == "refused" and "crossed rooms" in cross.reason
    other = dispatch_tap(wire, ctx(member="222"), handler,
                         registry=registry, now=NOW)
    assert other.status == "refused" and "another member" in other.reason
    # room-scoped menus accept any member of the room
    registry2, room_b = bound(qr_spec(), scope="room")
    ok = dispatch_tap(room_b.wire_id("wallet"), ctx(member="222"),
                      lambda c, a, p, x: c, registry=registry2,
                      now=NOW)
    assert ok.status == "dispatched" and ok.command == "arena_wallet"


def test_expiry_single_use_and_missing_message_id():
    registry, b = bound(qr_spec(), ttl_s=60)
    wire = b.wire_id("checkin")
    expired = dispatch_tap(wire, ctx(), lambda *a: 1,
                           registry=registry, now=NOW + 61)
    assert expired.status == "refused" and "expired" in expired.reason
    no_id = dispatch_tap(wire, ctx(message_id=""), lambda *a: 1,
                         registry=registry, now=NOW)
    assert no_id.status == "refused" and "message id" in no_id.reason
    registry2, once = bound(qr_spec(), single_use=True)
    first = dispatch_tap(once.wire_id("checkin"), ctx(),
                         lambda *a: 1, registry=registry2, now=NOW)
    second = dispatch_tap(once.wire_id("wallet"),
                          ctx(message_id="tap-2"), lambda *a: 1,
                          registry=registry2, now=NOW)
    assert first.status == "dispatched"
    assert second.status == "refused" and "single-use" in second.reason


def test_unknown_token_action_and_stanza_mismatch():
    registry, b = bound(qr_spec())
    registry.mark_sent(b.token, "sent-1")
    handler = lambda *a: pytest.fail("must not dispatch")
    assert dispatch_tap("ix:deadbeef:checkin", ctx(), handler,
                        registry=registry, now=NOW).status == "refused"
    assert dispatch_tap(b.wire_id("nope"), ctx(), handler,
                        registry=registry, now=NOW).status == "refused"
    stale = {"buttonsResponseMessage": {
        "selectedButtonId": b.wire_id("checkin"),
        "contextInfo": {"stanzaId": "someone-elses-copy"}}}
    result = dispatch_tap(stale, ctx(), handler,
                          registry=registry, now=NOW)
    assert result.status == "refused" and "different message" in \
        result.reason
    assert dispatch_tap("just chatting", ctx(), handler,
                        registry=registry, now=NOW).status == "not_a_tap"


def test_handler_failure_settles_receipt_no_double_run():
    registry, b = bound(qr_spec())
    calls = []

    def boom(*a):
        calls.append(1)
        raise RuntimeError("engine down")

    wire = b.wire_id("checkin")
    failed = dispatch_tap(wire, ctx(), boom, registry=registry,
                          now=NOW)
    assert failed.status == "refused" and "engine down" in failed.reason
    retry = dispatch_tap(wire, ctx(), boom, registry=registry,
                         now=NOW)
    assert retry.status == "duplicate" and len(calls) == 1


def test_numbered_fallback_same_binding_and_dedupe():
    registry, b = bound(qr_spec())
    calls = []
    handler = lambda c, a, p, x: calls.append(c)
    result = dispatch_numbered(b.token, "2", ctx(), handler,
                               registry=registry, now=NOW)
    assert result.status == "dispatched"
    assert result.command == "arena_wallet"
    dup = dispatch_numbered(b.token, "2", ctx(), handler,
                            registry=registry, now=NOW)
    assert dup.status == "duplicate" and len(calls) == 1
    assert dispatch_numbered(b.token, "hello", ctx(), handler,
                             registry=registry,
                             now=NOW).status == "not_a_tap"
    assert dispatch_numbered(b.token, "9", ctx(), handler,
                             registry=registry,
                             now=NOW).status == "not_a_tap"
    cross = dispatch_numbered(b.token, "1",
                              ctx(tenant="whatsapp:g2", room="g2",
                                  message_id="tap-9"),
                              handler, registry=registry, now=NOW)
    assert cross.status == "refused"


def test_flow_answers_route_as_args():
    registry, b = bound(ix.date_time_message(
        "When?", action_id="when", label="Pick", command="book"))
    seen = {}
    payload = {"interactiveResponseMessage": {
        "nativeFlowResponseMessage": {
            "name": "date_time_picker",
            "paramsJson": json.dumps(
                {"id": b.wire_id("when"),
                 "datetime": "2026-12-24T19:00"})}}}
    result = dispatch_tap(
        payload, ctx(),
        lambda c, a, p, x: seen.update(c=c, a=a),
        registry=registry, now=NOW)
    assert result.status == "dispatched"
    assert seen == {"c": "book", "a": ("2026-12-24T19:00",)}


def test_multi_select_tap_routes_selected():
    sections = [{"title": "S", "rows": [
        Action("a", "A", command="pick", kind=ButtonKind.MULTI_SELECT),
        Action("b", "B", command="pick",
               kind=ButtonKind.MULTI_SELECT)]}]
    registry, b = bound(ix.multi_select_message("Pick", sections))
    payload = {"interactiveResponseMessage": {
        "nativeFlowResponseMessage": {
            "name": "multi_select",
            "paramsJson": json.dumps({
                "id": b.wire_id("a"),
                "selected_ids": [b.wire_id("a"), b.wire_id("b")]})}}}
    result = dispatch_tap(payload, ctx(), lambda c, a, p, x: a,
                          registry=registry, now=NOW)
    assert result.status == "dispatched"
    assert result.args == ("a,b",)


def test_cta_tap_dispatches_nothing_but_journals():
    registry, b = bound(ix.cta_message("Card", [
        Action("site", "Site", kind=ButtonKind.CTA_URL,
               url="https://example.com")]))
    result = dispatch_tap(b.wire_id("site"), ctx(),
                          lambda *a: pytest.fail("CTA must not run"),
                          registry=registry, now=NOW)
    assert result.status == "dispatched"
    assert result.value == {"cta": "cta_url"}


def test_fake_transport_loopback_each_route():
    for route in ("wa-baileys", "wa-whatsmeow", "wa-cloud",
                  "telegram-bot"):
        registry, b = bound(qr_spec())
        transport = ix.FakeTransport(route, registry=registry)
        record = transport.send(b, room="g1")
        assert record["render"]["form"] == "buttons"
        payload = transport.tap_payload(
            b, "wallet", stanza_id=record["message_id"])
        result = dispatch_tap(payload, ctx(), lambda c, a, p, x: c,
                              registry=registry, now=NOW)
        assert result.status == "dispatched", route
        assert result.command == "arena_wallet"


# ── arena / economy menus use native buttons ────────────────────────

def test_arena_menus_render_native_and_bound_tap_routes():
    from nomorals.arena.menus import (MENUS, bind_menu, build_menu,
                                      parse_reply, render_telegram,
                                      render_whatsapp)
    for menu_id in MENUS:
        menu = build_menu(menu_id)
        wa = render_whatsapp(menu)
        assert wa["interactive"]["form"] in ("buttons",
                                             "single_select")
        assert wa["bridge_buttons"]["buttons"]
        assert "Reply with a number" in wa["text"]
    # economy (wallet) menu: single-select list, bound tap routes
    registry = reg()
    wallet = build_menu("wallet")
    b = bind_menu(wallet, tenant="whatsapp:g1", room="g1",
                  member="111", registry=registry, now=NOW)
    wa = render_whatsapp(wallet, bound=b)
    assert wa["kind"] == "list" and wa["bound"] is True
    rows = wa["bridge_buttons"]["buttons"][0]
    assert rows[0] == ["Balance", b.wire_id("balance")]
    tg = render_telegram(wallet, bound=b)
    assert tg["keyboard"][0][0]["callback_data"] == \
        b.wire_id("balance")
    result = dispatch_tap(b.wire_id("balance"), ctx(),
                          lambda c, a, p, x: c, registry=registry,
                          now=NOW)
    assert result.command == "arena:balance"
    # another member cannot spend this member's wallet menu
    refused = dispatch_tap(b.wire_id("deposit"),
                           ctx(member="222", message_id="tap-2"),
                           lambda *a: 1, registry=registry, now=NOW)
    assert refused.status == "refused"
    assert parse_reply("/arena:balance", wallet) == "balance"
    assert parse_reply(b.wire_id("balance"), wallet) == "balance"
    # passport menu is a 3-button quick-reply card
    passport = render_whatsapp(build_menu("passport_menu"))
    assert passport["kind"] == "buttons"
    assert passport["interactive"]["form"] == "buttons"


def test_control_callback_gate_admits_bound_taps():
    from nomorals.social.chat.control import (
        callback_command_kind, callback_may_run)
    assert callback_command_kind("ix:abc123:checkin") == "richmsg"
    assert callback_may_run("ix:abc123:checkin",
                            is_owner=False) is True


def test_wa_routes_interactive_cells_and_render():
    from nomorals.social.chat import wa_routes
    cells = wa_routes.interactive_cells()
    assert len(cells) == len(ButtonKind) * len(ix.ROUTES)
    by = {(c["command"], c["surface"]): c for c in cells}
    assert by[("interactive.quick_reply", "wa-baileys")][
        "verdict"] == "degraded"
    assert by[("interactive.cta_url", "wa-baileys")][
        "verdict"] == "missing"
    assert by[("interactive.cta_url", "wa-cloud")][
        "verdict"] == "works"
    assert all(c["probed"] is False for c in cells)
    registry, b = bound(qr_spec())
    assert wa_routes.interactive_render(b, "wa-whatsmeow")[
        "form"] == "buttons"
    assert wa_routes.interactive_render(b, "wa-official")[
        "form"] == "numbered"
    content = wa_routes.content_spec("interactive", spec=b)
    assert "interactiveMessage" in content


def test_richmsg_specs_convert_to_interactive():
    from nomorals.richmsg import (build_interactive_buttons,
                                  build_list_message,
                                  to_interactive_spec)
    spec = to_interactive_spec(build_interactive_buttons(
        body="Hi", buttons=[
            {"id": "go", "text": "Go"},
            {"id": "site", "text": "Site", "kind": "url",
             "url": "https://example.com"}]))
    assert [a.kind for a in spec.all_actions()] == [
        ButtonKind.QUICK_REPLY, ButtonKind.CTA_URL]
    lst = to_interactive_spec(build_list_message(
        title="T", button_text="Pick",
        sections=[{"title": "S",
                   "rows": [{"id": "r1", "title": "Row"}]}]))
    assert lst.form == "list"
    assert ix.render_cloud(lst)["payload"]["interactive"][
        "type"] == "list"
