import json
import os
from types import SimpleNamespace

import pytest

from nomorals.richmsg.query import (format_richmsg_query, richmsg_is_write,
                                    richmsg_query)

TENANT = "tenant-secret"
CHAT = "120363@g.us"


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = richmsg_query("status", root=root)
    assert out["ok"] and out["stats"]["catalog_kinds"] == 45
    assert out["stats"]["transport"] == "fake"
    assert "unverified" in out["provenance"]
    page = richmsg_query("catalog", root=root, limit=2, offset=1)
    assert page["total"] == 45 and len(page["items"]) == 2
    assert "Rich messages catalog" in format_richmsg_query(page)
    assert richmsg_query("occasions", root=root)["total"] == 14
    assert richmsg_query("palettes", root=root)["total"] == 16
    assert richmsg_query("typography", root=root)["total"] == 8
    assert richmsg_query("layouts", root=root)["total"] == 12
    assert richmsg_query("motifs", root=root)["total"] == 14
    assert richmsg_query("animations", root=root)["total"] == 11
    entry = richmsg_query("entry", root=root, kind="poll")
    assert entry["ok"] and entry["entry"]["builder"] == "build_poll"
    missing = richmsg_query("entry", root=root, kind="secret-kind")
    assert missing["error_kind"] == "not_found"
    assert "secret-kind" not in str(missing)
    commerce = richmsg_query("catalog", root=root, category="commerce")
    assert commerce["total"] == 8
    assert richmsg_is_write("draft") and richmsg_is_write("confirm-send")
    assert not richmsg_is_write("catalog")
    assert not os.path.exists(tmp_path / "home")


def test_pure_builds_card_occasion_preview_parity_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    poll = richmsg_query("build", root=root, kind="poll",
                         fields={"question": "Lunch?",
                                 "options": ["Sushi", "Pizza"],
                                 "selectable": 1})
    assert poll["ok"] and poll["telegram"]["method"] == "sendPoll"
    assert "nothing sent" in poll["note"]
    buttons = richmsg_query(
        "build", root=root, kind="interactive",
        fields={"body": "Pick", "buttons": [{"id": "a", "text": "A"},
                                            {"id": "b", "text": "B"}]},
        design={"palette": "royal", "motif": "stars"})
    assert buttons["ok"]
    assert buttons["spec"]["meta"]["design"]["palette_name"] == "royal"
    planned = richmsg_query("build", root=root, kind="pin", fields={})
    assert planned["error_kind"] == "refused"  # catalogued, no builder
    card = richmsg_query("card", root=root, amount_minor=25000,
                         currency="usd", request_from="owner-secret",
                         note="thanks", personal={"name": "Ana"})
    assert card["ok"] and "NOT A REAL PAYMENT" in card["preview_text"]
    assert card["telegram"]["labelled"]
    occ = richmsg_query("occasion_card", root=root, occasion="birthday",
                        fields={"name": "Ana", "message": "Cake at 7"})
    assert occ["ok"] and occ["spec"]["meta"]["occasion"] == "birthday"
    assert occ["spec"]["meta"]["not_a_payment_request"]
    prev = richmsg_query("preview", root=root, spec=poll["spec"])
    assert prev["ok"] and "[poll]" in prev["preview_text"]
    par = richmsg_query("parity", root=root, spec=buttons["spec"])
    assert par["telegram"]["method"] == "sendMessage"
    variants = richmsg_query("variants", root=root, seed="devon",
                             count=3)
    assert variants["total"] == 3
    contrast = richmsg_query("contrast", root=root, palette="royal")
    assert contrast["contrast"]["aa"]
    assert not os.path.exists(tmp_path / "home")


def test_ledger_lifecycle_tenant_scoped_exactly_once(tmp_path):
    root = str(tmp_path)
    spec = richmsg_query(
        "build", root=root, kind="request_payment",
        fields={"amount_minor": 5000, "currency": "USD",
                "request_from": "owner-secret", "mode": "test"})["spec"]
    draft = richmsg_query("draft", root=root, tenant_id=TENANT,
                          spec=spec, idempotency_key="idem-secret")
    assert draft["ok"] and draft["state"] == "draft", draft
    assert TENANT not in str(draft) and "idem-secret" not in str(draft)
    replay = richmsg_query("draft", root=root, tenant_id=TENANT,
                           spec=spec, idempotency_key="idem-secret")
    assert replay["intent_id"] == draft["intent_id"] and replay["replayed"]
    intent = richmsg_query("intent", root=root, tenant_id=TENANT,
                           intent_id=draft["intent_id"])
    assert intent["state"] == "draft" and intent["kind"] == "request_payment"
    other = richmsg_query("intent", root=root, tenant_id="other-tenant",
                          intent_id=draft["intent_id"])
    assert other["error_kind"] == "not_found"  # tenant isolation
    conf = richmsg_query("request_confirmation", root=root,
                         tenant_id=TENANT, intent_id=draft["intent_id"])
    assert conf["ok"] and conf["confirm_token"]
    assert conf["confirm_token"] not in conf["reply"]
    bad = richmsg_query("confirm_send", root=root, tenant_id=TENANT,
                        intent_id=draft["intent_id"],
                        confirm_token="wrong-secret", to=CHAT)
    assert bad["error_kind"] == "refused"
    assert "wrong-secret" not in str(bad)
    sent = richmsg_query("confirm_send", root=root, tenant_id=TENANT,
                         intent_id=draft["intent_id"],
                         confirm_token=conf["confirm_token"], to=CHAT)
    assert sent["ok"] and sent["state"] == "sent"
    assert sent["transport"] == "fake" and "nothing" in sent["reply"]
    assert TENANT not in str(sent) and CHAT not in str(sent)
    again = richmsg_query("confirm_send", root=root, tenant_id=TENANT,
                          intent_id=draft["intent_id"],
                          confirm_token=conf["confirm_token"], to=CHAT)
    assert again["ok"] and again["replayed"]  # exactly once
    audit = richmsg_query("audit", root=root, tenant_id=TENANT,
                          intent_id=draft["intent_id"])
    events = [i["event"] for i in audit["items"]]
    assert "draft_created" in events and "sent" in events
    assert TENANT not in str(audit) and CHAT not in str(audit)
    verify = richmsg_query("verify", root=root, tenant_id=TENANT)
    assert verify["ok"] and verify["verified"]
    assert richmsg_query("status", root=root)["stats"]["intents"] == 1


def test_send_direct_commerce_refused_and_command_delegation(tmp_path):
    root = str(tmp_path)
    poll = richmsg_query("build", root=root, kind="poll",
                         fields={"question": "Q?",
                                 "options": ["A", "B"]})["spec"]
    sent = richmsg_query("send_direct", root=root, tenant_id=TENANT,
                         spec=poll, to=CHAT)
    assert sent["ok"] and sent["transport"] == "fake"
    assert TENANT not in str(sent) and CHAT not in str(sent)
    assert not os.path.exists(tmp_path / "richmsg" / "ledger.db")
    commerce = richmsg_query(
        "build", root=root, kind="invoice",
        fields={"invoice_id": "INV-1", "currency": "USD",
                "items": [{"label": "Work", "unit_minor": 500}]})["spec"]
    refused = richmsg_query("send_direct", root=root, tenant_id=TENANT,
                            spec=commerce, to=CHAT)
    assert refused["error_kind"] == "refused"
    assert "confirmation" in refused["error"]
    cmd = richmsg_query("command", root=root, tenant_id=TENANT,
                        chat_id=CHAT, chat_kind="group",
                        sender_id="sender-secret",
                        text="/richmsg poll Lunch? | Sushi | Pizza")
    assert cmd["ok"] and cmd["kind"] == "poll", cmd
    assert "sender-secret" not in str(cmd) and TENANT not in str(cmd)
    card = richmsg_query("command", root=root, tenant_id=TENANT,
                         chat_id=CHAT, sender_id="sender-secret",
                         sender_name="Ana",
                         text="/card 250.00 USD thanks")
    assert card["ok"] and "NOT A REAL PAYMENT" in card["reply"]
    catalog = richmsg_query("command", root=root, tenant_id=TENANT,
                            chat_id=CHAT, sender_id="sender-secret",
                            text="/richmsg catalog")
    assert catalog["ok"] and catalog["summary"]["total"] == 45
    bogus = richmsg_query("command", root=root, tenant_id=TENANT,
                          chat_id=CHAT, sender_id="sender-secret",
                          text="/richmsg secretverb")
    assert not bogus["ok"] and "secretverb" not in str(bogus)


def test_garbage_types_refused_before_store(tmp_path):
    root = str(tmp_path / "home")
    cases = (
        {"action": "build", "kind": "poll",
         "fields": {"question": "Q?", "options": "bare-string"}},
        {"action": "build", "kind": "poll",
         "fields": {"question": "Q?", "options": ["A", "B"],
                    "selectable": "false"}},
        {"action": "build", "kind": "poll",
         "fields": {"question": "Q?", "options": ["A", "B"],
                    "selectable": True}},
        {"action": "build", "kind": "sticker",
         "fields": {"media_ref": "cas:x", "animated": "false"}},
        {"action": "build", "kind": "sticker",
         "fields": {"media_ref": "../secret"}},
        {"action": "build", "kind": "location",
         "fields": {"lat": "false", "lon": 0}},
        {"action": "build", "kind": "location",
         "fields": {"lat": 0, "lon": 0, "bogus": 1}},
        {"action": "build", "kind": "request_payment",
         "fields": {"amount_minor": 0, "currency": "USD",
                    "request_from": "o"}},
        {"action": "build", "kind": "request_payment",
         "fields": {"amount_minor": True, "currency": "USD",
                    "request_from": "o"}},
        {"action": "card", "amount_minor": "false", "currency": "USD",
         "request_from": "o"},
        {"action": "card", "amount_minor": 0, "currency": "USD",
         "request_from": "o"},
        {"action": "occasion_card", "occasion": "sticker_card",
         "fields": {"media_ref": "cas:x", "animated": "false"}},
        {"action": "preview", "spec": "bare-string"},
        {"action": "preview", "spec": {"kind": "poll", "fields": "x"}},
        {"action": "draft", "tenant_id": TENANT, "spec": {},
         "idempotency_key": "k"},
        {"action": "send_direct", "tenant_id": TENANT,
         "spec": {"kind": "poll", "fields": {}}, "to": CHAT,
         "owner_override": "false"},
        {"action": "status", "limit": "false"},
        {"action": "status", "bogus": 1},
        {"action": "nope"},
        {"action": "draft", "spec": {}, "idempotency_key": "k"},
        {"action": "intent", "tenant_id": TENANT,
         "intent_id": "../secret"},
        {"action": "variants", "seed": "x", "count": 0},
    )
    for kw in cases:
        out = richmsg_query(root=root, **kw)
        assert not out["ok"], kw
        assert out["error_kind"] in ("bad_input", "refused"), kw
    assert not os.path.exists(tmp_path / "home")
    blank = richmsg_query("status", root="   ")
    assert blank["error_kind"] == "bad_input"


def test_corrupt_and_symlink_store_and_absent_scoped(tmp_path):
    root = str(tmp_path / "home")
    absent = richmsg_query("intent", root=root, tenant_id=TENANT,
                           intent_id="rm_" + "0" * 20)
    assert absent["error_kind"] == "not_found"
    verify = richmsg_query("verify", root=root, tenant_id=TENANT)
    assert verify["ok"] and verify["verified"]
    assert not os.path.exists(tmp_path / "home")
    d = tmp_path / "richmsg"; d.mkdir(); f = d / "ledger.db"
    f.write_bytes(b"not sqlite at all.....")
    out = richmsg_query("status", root=str(tmp_path))
    assert out["error_kind"] == "unavailable"
    assert "quarantined by name" in out["error"]
    assert f.read_bytes().startswith(b"not sqlite")
    real = tmp_path / "real"; real.mkdir(); link = tmp_path / "link"
    link.symlink_to(real)
    assert richmsg_query("status", root=str(link))["error_kind"] == "refused"


def test_sibling_strictness_no_laundering_no_echo():
    from nomorals.richmsg.core import (RichMsgError, build_contact,
                                       build_list_message, build_poll,
                                       build_sticker_card,
                                       build_template_message, wrap_ephemeral)
    from nomorals.richmsg.creative import contrast_ratio, personalize
    from nomorals.richmsg.ledger import Ledger
    from nomorals.richmsg.parity import to_telegram
    from nomorals.richmsg.preview import render_text_preview
    from nomorals.richmsg.templates import build_occasion_card
    with pytest.raises(RichMsgError):
        build_poll(question="q?", options="bare-string")
    with pytest.raises(RichMsgError):
        build_poll(question="q?", options=["a", "b"], selectable=True)
    with pytest.raises(RichMsgError):
        build_template_message(template_name="hi", language="en",
                               params="bare-string")
    with pytest.raises(RichMsgError):
        build_sticker_card(media_ref="cas:x", animated="false")
    with pytest.raises(RichMsgError):
        build_contact(display_name="Ana\r\nTEL:+1", phone="+55 11 99999-9999")
    with pytest.raises(RichMsgError):
        build_list_message(title="M", button_text="Open",
                           sections="bare-string")
    with pytest.raises(RichMsgError):
        wrap_ephemeral({"kind": "poll", "fields": {}}, True)
    with pytest.raises(RichMsgError):
        build_occasion_card("poll_card", {"question": "Q?",
                                          "options": "bare-string"})
    with pytest.raises(RichMsgError):
        contrast_ratio("secret-colour", "#000000")
    with pytest.raises(RichMsgError):
        personalize("hi {name}", {"name": 123})
    with pytest.raises(RichMsgError):
        render_text_preview("bare-string")
    with pytest.raises(RichMsgError):
        to_telegram({"kind": "poll", "fields": "x"})
    ledger = Ledger(":memory:")
    with pytest.raises(RichMsgError):
        ledger.create_draft(123, {"kind": "poll", "fields": {}}, "k")
    ledger.close()


def test_endpoint_post_only_and_cli_shapes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    from nomorals.api.devon_endpoints import (ROUTE_DOCS, ROUTES,
                                              DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/richmsg", "devon_richmsg") in ROUTES
    assert "GET /v1/devon/richmsg" in ROUTE_DOCS
    assert "POST /v1/devon/richmsg" in ROUTE_DOCS
    svc = object.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = svc.h_devon_richmsg(req("GET", {"action": "catalog"}))
    assert status == 200 and json.loads(raw)["total"] == 45
    assert "reply" not in json.loads(raw)
    assert not os.path.exists(tmp_path / "richmsg")
    with pytest.raises(HttpError) as exc:
        svc.h_devon_richmsg(req("GET", {"action": "draft"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError):
        svc.h_devon_richmsg(req("GET", {"action": "intent",
                                        "tenant_id": TENANT}))
    with pytest.raises(HttpError):
        svc.h_devon_richmsg(req("POST", body={"action": "catalog",
                                              "limit": "false"}))
    status, _ct, raw = svc.h_devon_richmsg(req("POST", body={
        "action": "build", "kind": "poll",
        "fields": {"question": "Lunch?", "options": ["Sushi", "Pizza"]}}))
    assert status == 200
    assert json.loads(raw)["telegram"]["method"] == "sendPoll"
    assert not os.path.exists(tmp_path / "richmsg")
    # python -m CLI delegates to the same query.
    from nomorals.richmsg.__main__ import main
    assert main(["catalog", "--root", str(tmp_path), "--limit", "2"]) == 0
    assert main(["build", "--root", str(tmp_path), "--kind", "poll",
                 "--fields",
                 '{"question":"Q?","options":["A","B"]}']) == 0
    assert main(["build", "--root", str(tmp_path), "--kind", "poll",
                 "--fields", "not-json"]) == 1
