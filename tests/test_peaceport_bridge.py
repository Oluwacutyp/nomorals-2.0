"""Peaceport: Peace-xmd bridge shapes in Devon.

Native form / webview / icon buttons / biz pills / admin badge /
status reaction post / view-once album — bridge verbs in
bridge/whatsapp-peaceport.mjs wired into whatsapp-bridge.mjs,
adapter methods + inbound service events in whatsapp.py.
Fake transport only — no real traffic, no credentials.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from nomorals.social.chat.base import ChatKind, ChatRef
from nomorals.social.chat.whatsapp import WhatsAppAdapter

ROOT = Path(__file__).resolve().parent.parent
GROUP = ChatRef(platform="whatsapp",
                chat_id="120363000000000000@g.us",
                kind=ChatKind.GROUP)
DM = ChatRef(platform="whatsapp",
             chat_id="2348012345678@s.whatsapp.net",
             kind=ChatKind.DM)


def adapter_with_capture():
    adapter = WhatsAppAdapter.__new__(WhatsAppAdapter)
    calls = []

    def fake_admin_cmd(cmd, payload, *, timeout=30.0):
        calls.append((cmd, payload))
        return {"ok": True, "message_id": "M1"}

    adapter._admin_cmd = fake_admin_cmd
    return adapter, calls


def test_native_form_shapes_and_refuses():
    adapter, calls = adapter_with_capture()
    out = adapter.send_native_form(GROUP, "Feedback", [
        {"label": "Rate", "options": ["Great", "Bad"]},
        {"label": "Note", "required": False}])
    assert out["ok"]
    cmd, payload = calls[0]
    assert cmd == "send_native_form"
    assert payload["chat"].endswith("@g.us")
    assert payload["fields"][1]["required"] is False
    assert not adapter.send_native_form(GROUP, "x", [])["ok"]
    assert not adapter.send_native_form(GROUP, "x", [
        {"label": "Rate", "options": ["only"]}])["ok"]
    assert len(calls) == 1  # refusals never reach the wire


def test_webview_https_only():
    adapter, calls = adapter_with_capture()
    assert adapter.send_webview(
        DM, "https://example.com", label="Open")["ok"]
    assert calls[0][0] == "send_webview"
    assert not adapter.send_webview(DM, "http://example.com")["ok"]
    assert len(calls) == 1


def test_icon_buttons_icon_gate():
    adapter, calls = adapter_with_capture()
    assert adapter.send_icon_buttons(DM, "tap", [
        {"label": "Rate", "id": "/rate", "icon": "review"}])["ok"]
    assert calls[0][1]["buttons"][0]["icon"] == "REVIEW"
    assert not adapter.send_icon_buttons(DM, "tap", [
        {"label": "Rate", "id": "/rate", "icon": "STAR"}])["ok"]


def test_biz_pills_dm_and_number_gates():
    adapter, calls = adapter_with_capture()
    assert adapter.send_biz_pills(DM, "+234 801 234 5678")["ok"]
    assert calls[0][1]["number"] == "2348012345678"
    assert not adapter.send_biz_pills(
        GROUP, "2348012345678")["ok"]
    assert not adapter.send_biz_pills(DM, "08012345678")["ok"]
    assert len(calls) == 1


def test_admin_badge_group_gate_and_clear():
    adapter, calls = adapter_with_capture()
    assert adapter.admin_badge(GROUP, on=True, label="DEVON")["ok"]
    assert adapter.admin_badge(GROUP, on=False, label="")["ok"]
    assert calls[1][1]["label"] == ""
    assert not adapter.admin_badge(DM)["ok"]


def test_status_reaction_post_audience_law():
    adapter, calls = adapter_with_capture()
    assert adapter.status_reaction_post(
        "🔥", "/tmp/card.jpg",
        audience=["2348012345678@s.whatsapp.net"])["ok"]
    assert calls[0][0] == "status_reaction_post"
    assert not adapter.status_reaction_post(
        "🔥", "/tmp/card.jpg", audience=[])["ok"]
    assert not adapter.status_reaction_post(
        "🔥", "", audience=["2348012345678@s.whatsapp.net"])["ok"]


def test_vo_album_bounds():
    adapter, calls = adapter_with_capture()
    assert adapter.send_vo_album(GROUP, [
        {"path": "/a.jpg", "kind": "image"},
        {"path": "/b.mp4", "kind": "video"}])["ok"]
    assert calls[0][0] == "send_vo_album"
    assert not adapter.send_vo_album(GROUP, [
        {"path": "/a.jpg", "kind": "image"}])["ok"]
    assert not adapter.send_vo_album(GROUP, [
        {"path": "/a.jpg", "kind": "image"},
        {"path": "/b.txt", "kind": "document"}])["ok"]


def test_inbound_service_events_delivered():
    adapter = WhatsAppAdapter.__new__(WhatsAppAdapter)
    got = []
    adapter._deliver = lambda handler, msg: got.append(msg)
    adapter._dispatch({
        "type": "native_form_answer", "id": "A1",
        "chat": {"id": "120363000000000000@g.us", "kind": "group"},
        "from": {"id": "2348012345678@s.whatsapp.net", "name": "P"},
        "session": "abcd1234", "known": True, "title": "Feedback",
        "labels": {"rate": "Rate"}, "answers": {"rate": "great"},
        "ts": 1700000000000}, handler=None)
    adapter._dispatch({
        "type": "status_reaction", "id": "R1",
        "from": {"id": "2348012345678@s.whatsapp.net", "name": "P"},
        "emoji": "🔥", "status_id": "S1", "kind": "sticker",
        "ts": 1700000000000}, handler=None)
    assert [m.meta["service"] for m in got] == [
        "native_form_answer", "status_reaction"]
    assert got[0].meta["form_answers"] == {"rate": "great"}
    assert got[0].meta["form_known"] is True
    assert got[1].meta["status_reaction_emoji"] == "🔥"
    assert got[1].chat.chat_id == "status@broadcast"


def test_bridge_wiring_present():
    main = (ROOT / "bridge" / "whatsapp-bridge.mjs").read_text()
    assert "whatsapp-peaceport.mjs" in main
    assert "handlePeacePortCommand(sock, req)" in main
    assert "native_form_answer" in main
    assert "status_reaction" in main
    assert "peaceport_verbs: true" in main
    module = (ROOT / "bridge" / "whatsapp-peaceport.mjs").read_text()
    for verb in ("send_native_form", "send_webview",
                 "send_icon_buttons", "send_biz_pills",
                 "admin_badge", "status_reaction_post",
                 "send_vo_album"):
        assert verb in module


def test_node_fake_leg_suite():
    proc = subprocess.run(
        ["node", "--test", "bridge/whatsapp-peaceport.test.mjs"],
        cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_native_card_adapter_gates():
    adapter, calls = adapter_with_capture()
    out = adapter.send_native_card(
        GROUP, "💰 Wallet", "<!DOCTYPE html><html></html>")
    assert out["ok"]
    cmd, payload = calls[-1]
    assert cmd == "send_native_card"
    assert payload["height"] == 460
    assert not adapter.send_native_card(GROUP, "x", "")["ok"]
    assert not adapter.send_native_card(
        GROUP, "x", '<a href="https://example.com">x</a>')["ok"]
    assert not adapter.send_native_card(
        GROUP, "x", "y" * (64 * 1024 + 1))["ok"]


def test_wallet_alias_resolves_to_balance():
    from nomorals.social.chat.control import LEGACY_COMMAND_ALIASES
    assert LEGACY_COMMAND_ALIASES["wallet"] == "balance"
