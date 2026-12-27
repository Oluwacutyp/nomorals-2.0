"""Duplicate text+card dedupe + legacy no-state (live=False)."""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.social.chat.ux_host import (
    handle_tap_message, parse_tap_text, send_ux_card)
from nomorals.tools.septorch import (
    septorch, septorch_query, ux_activation, ux_card,
    ux_host_plan)

ACTOR = "whatsapp:234800"


class FakeGateway:
    def __init__(self):
        self.sent = []

    def send(self, platform, chat, text, buttons=None):
        self.sent.append({"platform": platform, "text": text,
                          "buttons": buttons})
        return SimpleNamespace(ok=True, message_id="m1", error="")


def chat():
    return SimpleNamespace(platform="whatsapp", kind="dm",
                           chat_id="234800", key="whatsapp:234800")


def tap_msg(bid):
    return SimpleNamespace(text=f"/septorch_tap {bid}",
                           sender_id="234800", incoming=True,
                           chat=chat(), meta={})


class T(unittest.TestCase):
    def setUp(self):
        self.store = str(Path(tempfile.mkdtemp()) / "s.json")
        septorch("join", player=ACTOR, store_path=self.store)

    def _result(self):
        return septorch_query("shop", player=ACTOR, actor=ACTOR,
                              surface="whatsapp", scope="dm",
                              store_path=self.store)

    def _env(self):
        return ux_card(self._result(), surface="whatsapp",
                       actor=ACTOR, scope="dm")

    def _seed_legacy(self, env, state_marker="absent"):
        """Register buttons then strip/corrupt state = legacy."""
        plan = ux_host_plan(ACTOR, ACTOR, json.dumps(env),
                            "whatsapp", "dm", self.store,
                            chat_key="whatsapp:234800")
        self.assertTrue(plan["ok"], plan)
        st = json.loads(Path(self.store).read_text())
        for e in st["ux_buttons"].values():
            if state_marker == "absent":
                e.pop("state", None)
                e.pop("activation_hash", None)
                e.pop("registered_at", None)
                e["host_chat"] = ""
            else:
                e["state"] = state_marker
        Path(self.store).write_text(json.dumps(st))
        return plan

    def test_legacy_no_state_tap_refused(self):
        plan = self._seed_legacy(self._env())
        bid = plan["shown_button_ids"][0]
        t = handle_tap_message(FakeGateway(), tap_msg(bid),
                               store_path=self.store)
        self.assertFalse(t["ok"], t)
        self.assertFalse(t.get("executed"), t)

    def test_garbage_state_tap_refused(self):
        plan = self._seed_legacy(self._env(), "banana")
        bid = plan["shown_button_ids"][0]
        t = handle_tap_message(FakeGateway(), tap_msg(bid),
                               store_path=self.store)
        self.assertFalse(t["ok"], t)
        self.assertFalse(t.get("executed"), t)

    def test_legacy_direct_payload_tap_refused(self):
        env = self._env()
        self._seed_legacy(env)
        payload = env["buttons"][0]["payload"]
        out = septorch("tap", player=ACTOR, actor=ACTOR,
                       query=json.dumps(payload),
                       store_path=self.store)
        self.assertFalse(out.get("ok"), out)
        self.assertFalse(out.get("executed"), out)

    def test_legacy_migrates_via_host_replan(self):
        env = self._env()
        self._seed_legacy(env)
        # host re-plan (proven-send path) -> pending, untappable
        plan = ux_host_plan(ACTOR, ACTOR, json.dumps(env),
                            "whatsapp", "dm", self.store,
                            chat_key="whatsapp:234800")
        self.assertTrue(plan["ok"], plan)
        bid = plan["shown_button_ids"][0]
        t = handle_tap_message(FakeGateway(), tap_msg(bid),
                               store_path=self.store)
        self.assertFalse(t["ok"], t)
        ok = ux_activation(
            ACTOR, ACTOR,
            query=json.dumps(
                {"token": plan["activation_token"],
                 "button_ids": plan["shown_button_ids"]}),
            store_path=self.store, chat_key="whatsapp:234800",
            activate=True)
        self.assertTrue(ok["ok"], ok)
        t2 = handle_tap_message(FakeGateway(), tap_msg(bid),
                                store_path=self.store)
        self.assertTrue(t2["ok"], t2)
        self.assertFalse(t2["live"])

    def test_legacy_replan_counts_toward_quota(self):
        env = self._env()
        self._seed_legacy(env)
        st = json.loads(Path(self.store).read_text())
        now = int(time.time())
        for i in range(16):
            st["ux_buttons"][f"uxb_seed{i:012d}"] = {
                "payload": {"actor": ACTOR}, "state": "pending",
                "registered_at": now, "expires_at": now + 120,
                "host_chat": ""}
        Path(self.store).write_text(json.dumps(st))
        plan = ux_host_plan(ACTOR, ACTOR, json.dumps(env),
                            "whatsapp", "dm", self.store,
                            chat_key="whatsapp:234800")
        self.assertFalse(plan["ok"], plan)
        self.assertIn("quota", json.dumps(plan).lower())

    def test_dedupe_partial_and_ack_suppressed(self):
        env = self._env()
        lines = env["lines"]
        self.assertGreaterEqual(len(lines), 2, lines)
        gw = FakeGateway()
        receipt = send_ux_card(
            gw, "whatsapp", chat(), self._result(), actor=ACTOR,
            scope="dm", store_path=self.store,
            already_sent_lines=[lines[1].upper()])
        self.assertTrue(receipt["ok"], receipt)
        self.assertEqual(receipt["deduped_lines"], 1)
        self.assertTrue(receipt["ack_suppressed"])
        self.assertEqual(receipt["sends"][0]["kind"], "card")
        self.assertNotIn(lines[1], gw.sent[-1]["text"])

    def test_dedupe_all_with_buttons_title_only(self):
        env = self._env()
        gw = FakeGateway()
        receipt = send_ux_card(
            gw, "whatsapp", chat(), self._result(), actor=ACTOR,
            scope="dm", store_path=self.store,
            already_sent_lines=list(env["lines"]))
        self.assertTrue(receipt["ok"], receipt)
        self.assertEqual(receipt["deduped_lines"],
                         len(env["lines"]))
        self.assertEqual(gw.sent[-1]["text"], env["lines"][0])
        self.assertTrue(gw.sent[-1]["buttons"])
        bid = parse_tap_text(
            "/" + gw.sent[-1]["buttons"][0][0][1])
        t = handle_tap_message(gw, tap_msg(bid),
                               store_path=self.store)
        self.assertTrue(t["ok"], t)

    def test_no_reply_lines_unchanged_ack_first(self):
        gw = FakeGateway()
        receipt = send_ux_card(
            gw, "whatsapp", chat(), self._result(), actor=ACTOR,
            scope="dm", store_path=self.store)
        self.assertTrue(receipt["ok"], receipt)
        self.assertEqual(receipt["deduped_lines"], 0)
        self.assertFalse(receipt["ack_suppressed"])
        self.assertEqual(receipt["sends"][0]["kind"], "ack")

    def test_gateway_proven_wiring_anchors(self):
        root = Path(__file__).resolve().parents[1]
        gw = (root / "nomorals/social/chat/gateway.py"
              ).read_text()
        self.assertIn("_ux_outbound_log", gw)
        self.assertIn("proven_reply_lines(", gw)
        self.assertIn("already_sent_lines=_ux_reply_lines", gw)

    def test_norm_sign_comparator_rank_distinct(self):
        from nomorals.social.chat.ux_host import _norm_line
        self.assertNotEqual(_norm_line("-₦5,000"),
                            _norm_line("₦5,000"))
        self.assertNotEqual(_norm_line(">5 slots"),
                            _norm_line("5 slots"))
        self.assertNotEqual(_norm_line("#1 item"),
                            _norm_line("1 item"))
        self.assertEqual(_norm_line("- **Shop**"),
                         _norm_line("shop"))

    def test_dedupe_multiplicity_counter(self):
        result = self._result()
        env = self._env()
        dup = env["lines"][1]
        result["settings"] = {"ux_buttons": False}
        # envelope rebuilt in send_ux_card from result; use
        # reply mentioning the line once: at most one copy
        # of any identical card line may drop.
        gw = FakeGateway()
        receipt = send_ux_card(
            gw, "whatsapp", chat(), result, actor=ACTOR,
            scope="dm", store_path=self.store,
            already_sent_lines=[dup])
        self.assertLessEqual(receipt["deduped_lines"], 1)

    def test_garbage_legacy_fields_no_crash(self):
        env = self._env()
        self._seed_legacy(env)
        st = json.loads(Path(self.store).read_text())
        st["ux_buttons"]["uxb_garbage0000001"] = {
            "payload": "banana", "state": 123,
            "expires_at": "banana"}
        st["ux_buttons"]["uxb_garbage0000002"] = "nope"
        Path(self.store).write_text(json.dumps(st))
        plan = ux_host_plan(ACTOR, ACTOR, json.dumps(env),
                            "whatsapp", "dm", self.store,
                            chat_key="whatsapp:234800")
        self.assertTrue(plan["ok"], plan)

    def test_card_failure_plain_fallback(self):
        class FailButtons(FakeGateway):
            def send(self, platform, chat, text, buttons=None):
                self.sent.append({"text": text,
                                  "buttons": buttons})
                if buttons:
                    return SimpleNamespace(
                        ok=False, message_id="",
                        error="adapter down")
                return SimpleNamespace(ok=True,
                                       message_id="m2",
                                       error="")
        gw = FailButtons()
        receipt = send_ux_card(
            gw, "whatsapp", chat(), self._result(),
            actor=ACTOR, scope="dm", store_path=self.store,
            already_sent_lines=["unrelated reply line"])
        self.assertFalse(receipt["card_ok"], receipt)
        self.assertTrue(receipt["fallback_sent"], receipt)
        self.assertIn("1.", gw.sent[-1]["text"])

    def test_proven_reply_lines_only_proven(self):
        from nomorals.social.chat.ux_host import (
            proven_reply_lines)
        entries = [
            (1, "whatsapp:234800", "old", True),
            (2, "whatsapp:234800", "queued line", False),
            (3, "whatsapp:999", "other chat", True),
            (4, "whatsapp:234800", "proven line", True),
            "garbage"]
        self.assertEqual(
            proven_reply_lines(entries, 1, "whatsapp:234800"),
            ["proven line"])

    def test_all_dup_numbered_fallback_not_skipped(self):
        result = self._result()
        result["settings"] = {"ux_buttons": False}
        env = ux_card(result, surface="whatsapp", actor=ACTOR,
                      scope="dm",
                      settings={"ux_buttons": False})
        self.assertTrue(env["numbered_fallback"], env)
        gw = FakeGateway()
        receipt = send_ux_card(
            gw, "whatsapp", chat(), result, actor=ACTOR,
            scope="dm", store_path=self.store,
            already_sent_lines=list(env["lines"]))
        self.assertNotEqual(receipt.get("card_skipped"),
                            "duplicate_of_reply")
        self.assertTrue(gw.sent, receipt)


if __name__ == "__main__":
    unittest.main()
