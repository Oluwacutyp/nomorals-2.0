"""Wave 68 — WA /help tappable buttons: every send path audited.

Stephanie's live bug (WA /help plain text, no buttons, wa_page
token) had three root causes fixed code-side in waves 48-49
(learned text preference, Node bridge missing the <biz> node,
stale Go binary) but never live-proven, and siblings remained:

* learned "text" still suppressed buttons on every non-help,
  non-self-chat send, and the evidence ladder could re-learn
  text from unacked list sends (no tap != route failure);
* authored ``send_list`` / ``send_buttons`` / ``send_flow``
  were verbs NEITHER bridge implemented (unknown cmd live,
  fake-bridge tests green), as was ``send_text`` under
  broadcast / business auto-reply / quick-reply sends;
* the gap-service interactive payload rode plain ``send`` as
  an ignored key and landed as bare text, and its ack learning
  flipped to text fallback after unacked sends;
* ``content_spec("buttons")`` still built the dead legacy
  buttonsMessage form; Node biz-node detection did not unwrap
  edit/view-once/ephemeral envelopes.

Pins simulate the OLD rejected formats failing and the NEW
formats passing on fake legs. Live tap proof stays Stephanie's
checklist (not claimed here).
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from nomorals.social.chat.base import ChatKind, ChatRef, MediaRef
from nomorals.social.chat.whatsapp import WhatsAppAdapter

ROOT = Path(__file__).parent.parent
OTHER = "2348022222222@s.whatsapp.net"
GROUP = "120363@g.us"


def _adapter(tmp: str, responder=None):
    adapter = WhatsAppAdapter(outbox_dir=str(Path(tmp) / "outbox"))
    adapter.connected.set()
    calls: list = []

    def default(cmd):
        style = cmd.get("buttons_style")
        form = style if style in ("list", "text") else (
            "list" if cmd.get("cmd") == "send_list"
            else "interactive")
        return {"ok": True, "message_id": "M1",
                "buttons_form": form, "buttons_pages": 1}

    def fake(cmd, timeout=25.0):
        calls.append(dict(cmd))
        return (responder or default)(cmd)

    adapter._send_cmd = fake  # type: ignore[method-assign]
    return adapter, calls


def _learned_text(adapter: WhatsAppAdapter) -> None:
    adapter._buttons_form_pref = "text"
    adapter._buttons_form_pinned = False
    adapter._save_buttons_form()


def _chat(jid: str = OTHER) -> ChatRef:
    kind = ChatKind.GROUP if jid.endswith("@g.us") else ChatKind.DM
    return ChatRef(platform="whatsapp", chat_id=jid, kind=kind)


class LearnedTextNeverSuppressesTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def test_every_surface_reprobes_past_learned_text(self) -> None:
        adapter, calls = _adapter(self._tmp.name)
        _learned_text(adapter)
        # Group, non-help origin, small keyboard -> native.
        result = adapter.send(
            _chat(GROUP), "Status",
            buttons=[[("Refresh", "status")]],
            origin_command="status")
        self.assertTrue(result.ok, result)
        self.assertNotEqual(calls[-1].get("buttons_style"), "text")
        # Wide keyboard -> nav-paged native/list, never text,
        # and no wa_page token in user text.
        wide = [[(f"Cat {i}", f"list cat{i}")] for i in range(11)]
        result = adapter.send(_chat(), "Menu", buttons=wide,
                              origin_command="arena")
        self.assertTrue(result.ok, result)
        self.assertNotEqual(calls[-1].get("buttons_style"), "text")
        self.assertNotIn("wa_page", calls[-1]["text"])

    def test_media_and_edit_reprobe_past_learned_text(self) -> None:
        adapter, calls = _adapter(self._tmp.name)
        _learned_text(adapter)
        img = Path(self._tmp.name) / "card.jpg"
        img.write_bytes(b"\xff\xd8\xff")
        result = adapter.send_media(
            _chat(), MediaRef(path=str(img), kind="image"),
            caption="Card",
            buttons=[[("Open", "open")]],
            origin_command="arena")
        self.assertTrue(result.ok, result)
        media_cmd = [c for c in calls
                     if c.get("cmd") == "send_media"][-1]
        self.assertIn("buttons", media_cmd)
        self.assertNotEqual(media_cmd.get("buttons_style"), "text")
        verdict = adapter.edit_message(
            _chat(), "M0", "Card v2",
            buttons=[[("Open", "open")]], origin_command="arena")
        self.assertTrue(verdict.get("ok"), verdict)
        edit_cmd = [c for c in calls if c.get("cmd") == "edit"][-1]
        self.assertNotEqual(edit_cmd.get("buttons_style"), "text")

    def test_outbox_flush_reprobes_and_keeps_origin(self) -> None:
        adapter, calls = _adapter(self._tmp.name)
        _learned_text(adapter)
        adapter.connected.clear()
        queued = adapter.send(
            _chat(GROUP), "Help", buttons=[[("A", "a")]],
            origin_command="help")
        self.assertFalse(queued.ok)  # queued, not sent
        entry = adapter.outbox.pending()[-1]
        self.assertEqual(entry.get("origin_command"), "help")
        adapter.connected.set()
        self.assertTrue(adapter._deliver_entry(dict(entry)))
        self.assertNotEqual(calls[-1].get("buttons_style"), "text")

    def test_pinned_text_still_honoured_everywhere(self) -> None:
        adapter, calls = _adapter(self._tmp.name)
        adapter.set_buttons_form_preference("text")
        result = adapter.send(
            _chat(GROUP), "Status",
            buttons=[[("Refresh", "status")]],
            origin_command="status")
        self.assertTrue(result.ok, result)
        self.assertEqual(calls[-1].get("buttons_style"), "text")

    def test_unacked_list_swaps_to_native_never_text(self) -> None:
        adapter, _calls = _adapter(self._tmp.name)
        adapter._buttons_form_pref = "list"
        adapter._buttons_form_pinned = False
        for _ in range(12):
            adapter._note_buttons_form(
                "list", OTHER, requested_form="list")
            self.assertNotEqual(adapter._buttons_form_pref, "text")
        self.assertEqual(adapter._buttons_form_pref, "")

    def test_actual_degradation_swaps_tappable_form(self) -> None:
        adapter, _calls = _adapter(self._tmp.name)
        adapter._note_buttons_form(
            "text", OTHER, requested_form="quick")
        self.assertEqual(adapter._buttons_form_pref, "list")
        adapter._note_buttons_form(
            "text", OTHER, requested_form="list")
        self.assertEqual(adapter._buttons_form_pref, "")
        self.assertFalse(adapter._buttons_form_pinned)


class AuthoredInteractiveVerbTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def test_send_list_and_buttons_use_bridge_verbs(self) -> None:
        adapter, calls = _adapter(self._tmp.name)
        out = adapter.send_list_message(
            _chat(), body="Pick", button_text="Open",
            sections=[{"title": "Food", "rows": [
                {"id": "pizza", "title": "Pizza",
                 "description": "Hot"}]}])
        self.assertTrue(out["ok"], out)
        self.assertEqual(calls[-1]["cmd"], "send_list")
        self.assertEqual(out["buttons_form"], "list")
        out = adapter.send_buttons_message(
            _chat(), body="Choose", buttons=[
                {"id": "yes", "title": "Yes"},
                {"id": "site", "title": "Site", "kind": "url",
                 "url": "https://example.com"}])
        self.assertTrue(out["ok"], out)
        self.assertEqual(calls[-1]["cmd"], "send_buttons")
        self.assertEqual(out["buttons_form"], "interactive")

    def test_stale_bridge_unknown_cmd_migrates_exactly_once(
            self) -> None:
        # Old bridge: authored verbs unknown (definitive
        # pre-dispatch refusal), legacy send works. The
        # migration must send ONCE, tappable, CTA named.
        def stale(cmd):
            if cmd.get("cmd") in ("send_list", "send_buttons",
                                  "send_flow"):
                return {"ok": False,
                        "error": f"unknown cmd: {cmd['cmd']}"}
            style = cmd.get("buttons_style")
            return {"ok": True, "message_id": "M9",
                    "buttons_form": style or "interactive"}

        adapter, calls = _adapter(self._tmp.name, stale)
        out = adapter.send_buttons_message(
            _chat(), body="Choose", buttons=[
                {"id": "yes", "title": "Yes"},
                {"id": "site", "title": "Site", "kind": "url",
                 "url": "https://example.com"}])
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["migrated_from"], "send_buttons")
        self.assertTrue(out["degraded"])
        sends = [c for c in calls if c.get("cmd") == "send"]
        self.assertEqual(len(sends), 1)  # exactly once
        self.assertIn("buttons", sends[0])
        self.assertIn("https://example.com", sends[0]["text"])

        out = adapter.send_list_message(
            _chat(), body="Pick", button_text="Open",
            sections=[{"title": "Food", "rows": [
                {"id": "pizza", "title": "Pizza"}]}])
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["buttons_form"], "list")

    def test_flow_verb_and_stale_refusal_named(self) -> None:
        adapter, calls = _adapter(self._tmp.name)
        out = adapter.send_flow(
            _chat(), flow_id="f1", flow_token="t1",
            screen="WELCOME")
        self.assertTrue(out["ok"], out)
        self.assertEqual(calls[-1]["cmd"], "send_flow")
        self.assertIn("cloud_payload", out)

        def stale(cmd):
            return {"ok": False, "error": "unknown cmd: send_flow"}

        adapter2, calls2 = _adapter(self._tmp.name, stale)
        out = adapter2.send_flow(
            _chat(), flow_id="f1", flow_token="t1")
        self.assertFalse(out["ok"])
        self.assertIn("stale bridge", out["error"])
        # No fake text lookalike was dispatched.
        self.assertEqual(
            [c for c in calls2 if c.get("cmd") == "send"], [])

    def test_send_text_verbs_migrated_to_send(self) -> None:
        adapter, calls = _adapter(self._tmp.name)
        out = adapter.broadcast_send(
            ["1@s.whatsapp.net"], "Arena night")
        self.assertTrue(out["ok"], out)
        self.assertEqual(calls[-1]["cmd"], "send")
        out = adapter.handle_business_inbound(
            _chat(), kind="away", message="Closed", now_hour=23)
        self.assertTrue(out["sent"], out)
        self.assertEqual(calls[-1]["cmd"], "send")
        out = adapter.send_quick_reply(
            _chat(), "hi", body="Hello {name}",
            variables={"name": "Steph"})
        self.assertTrue(out["ok"], out)
        self.assertEqual(calls[-1]["cmd"], "send")
        self.assertEqual(calls[-1]["text"], "Hello Steph")
        # No body -> named refusal, no unknown verb dispatched.
        before = len(calls)
        out = adapter.send_quick_reply(_chat(), "hi")
        self.assertFalse(out["ok"])
        self.assertEqual(len(calls), before)


class SiblingPathTests(unittest.TestCase):
    def test_gap_interactive_payload_migrates_to_verbs(self) -> None:
        from nomorals.social.chat.transport_seams import (
            RouteUnsupported, wa_gap_bridge_cmd)

        cmd = wa_gap_bridge_cmd("wa.send_text", {
            "chat_id": GROUP, "text": "Pick",
            "interactive": {
                "form": "list", "body": "Pick",
                "button_text": "Open",
                "sections": [{"title": "S", "rows": [
                    {"id": "a", "title": "Alpha"}]}]}})
        self.assertEqual(cmd["cmd"], "send_list")
        cmd = wa_gap_bridge_cmd("wa.send_text", {
            "chat_id": GROUP, "text": "Go?",
            "interactive": {"form": "quick_reply", "body": "Go?",
                            "buttons": [{"id": "y",
                                         "title": "Yes"}]}})
        self.assertEqual(cmd["cmd"], "send_buttons")
        # Old shape (form only) now refuses by name instead of
        # landing as bare text.
        with self.assertRaises(RouteUnsupported):
            wa_gap_bridge_cmd("wa.send_text", {
                "chat_id": GROUP, "text": "Pick",
                "interactive": {"form": "list"}})

    def test_gap_ack_learning_never_text_fallback(self) -> None:
        from nomorals.platform_gaps import build_further_services

        svc = build_further_services().whatsapp
        spec = {"body": "Pick one", "button_text": "Open",
                "sections": [{"title": "Main", "rows": [
                    {"id": "a", "title": "Alpha"}]}]}
        for _ in range(5):
            out = svc.send_list("t1", GROUP, spec)
            self.assertEqual(out["form_sent"], "list")
            self.assertFalse(
                out["learning"]["use_text_fallback"])

    def test_content_spec_buttons_is_native_flow(self) -> None:
        from nomorals.social.chat import wa_routes

        spec = wa_routes.content_spec(
            "buttons", text="Go?",
            buttons=[{"id": "yes", "text": "Yes"}])
        self.assertNotIn("buttonsMessage", spec)
        flow = spec["interactiveMessage"]["nativeFlowMessage"]
        self.assertEqual(flow["buttons"][0]["name"],
                         "quick_reply")
        lst = wa_routes.content_spec(
            "list", title="T", description="D",
            button_text="Open", sections=[])
        self.assertEqual(lst["listMessage"]["listType"], 1)

    def test_bridges_implement_verbs_biz_and_capability(
            self) -> None:
        node = (ROOT / "bridge/whatsapp-bridge.mjs").read_text()
        for verb in ("send_list", "send_buttons", "send_flow"):
            self.assertIn(f"case '{verb}'", node)
        self.assertIn("interactive_verbs: true", node)
        # Biz node unwraps envelopes, not just top level.
        self.assertIn("viewOnceMessage?.message", node)
        self.assertIn("ephemeralMessage?.message", node)
        self.assertIn("bizNodesFor", node)
        go = (ROOT / "bridge/gobridge/messages.go").read_text()
        for verb in ('"send_list"', '"send_buttons"',
                     '"send_flow"'):
            self.assertIn(f"case {verb}:", go)
        main_go = (ROOT / "bridge/gobridge/main.go").read_text()
        self.assertIn('"interactive_verbs"', main_go)
        from nomorals.social.chat.whatsapp_bridge_rebuild import (
            CAPABILITIES)

        self.assertIn("interactive_verbs", CAPABILITIES)
        self.assertIn("biz_node", CAPABILITIES)


if __name__ == "__main__":
    unittest.main()
