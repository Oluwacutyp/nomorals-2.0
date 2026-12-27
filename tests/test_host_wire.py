"""Host wiring: WA/TG plain words + buttons for Devon doors."""
import os
import uuid
import tempfile
import unittest
from pathlib import Path

from nomorals.arena.binding import (ArenaCommandContext,
                                    handle_arena_menu_text)
from nomorals.arena.host_wire import (handle_host_text,
                                      parse_host_plain)
from nomorals.tools.septorch import septorch


def _ctx(mid, platform="whatsapp", member="234800"):
    return ArenaCommandContext(
        platform=platform, chat_id="g1", chat_key=f"{platform}:g1",
        chat_kind="group", sender_id=member, message_id=mid)


class HostWireTests(unittest.TestCase):
    def setUp(self):
        self.store = str(Path(tempfile.mkdtemp()) / "s.json")
        self.member = "m" + uuid.uuid4().hex[:12]
        self._env = os.environ.get("NM_SEPTORCH_STORE")
        os.environ["NM_SEPTORCH_STORE"] = self.store
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        if self._env is None:
            os.environ.pop("NM_SEPTORCH_STORE", None)
        else:
            os.environ["NM_SEPTORCH_STORE"] = self._env

    def host(self, text, mid, platform="whatsapp"):
        return handle_host_text(
            text, _ctx(mid, platform, self.member),
            store_path=self.store)

    def test_plain_phrases_parse_and_chat_flows_on(self):
        self.assertEqual(parse_host_plain("shops")[0], "shops")
        self.assertEqual(parse_host_plain("browse war"),
                         ("browse", {"kind": "war", "page": 1}))
        self.assertEqual(parse_host_plain("quick buy medkit x5"),
                         ("quick_buy", {"item": "medkit", "qty": 5}))
        self.assertEqual(parse_host_plain("next actions")[0],
                         "next_actions")
        self.assertEqual(parse_host_plain("vault deposit all"),
                         ("vault", {"args": "deposit all"}))
        self.assertEqual(parse_host_plain("claim paycheck"),
                         ("paycheck", {"args": "claim"}))
        self.assertIsNone(parse_host_plain("hello shops please"))
        self.assertIsNone(parse_host_plain("/shops"))
        self.assertIsNone(self.host("hello there", "c1"))

    def test_shops_browse_war_next_both_surfaces(self):
        for platform in ("whatsapp", "telegram"):
            for text in ("shops", "browse war", "war",
                         "joint clash", "next actions"):
                res = self.host(text, f"{platform}-{text}", platform)
                self.assertIsNotNone(res, (platform, text))
                self.assertTrue(res.reply, (platform, text))
                labels = [a["label"] for a in
                          res.result["menu_actions"]]
                for door in ("Next actions", "Vault", "Paycheck"):
                    self.assertIn(door, labels)

    def test_button_tap_routes_and_dedupes(self):
        card = self.host("shops", "b1", "telegram")
        act = next(a for a in card.result["menu_actions"]
                   if a["id"].startswith("devon-")
                   and a["id"] not in ("devon-vault",
                                       "devon-paycheck",
                                       "devon-next"))
        tap = handle_arena_menu_text(
            "arena:" + act["id"], _ctx("b2", "telegram", self.member))
        self.assertTrue(tap.ok)
        self.assertEqual(tap.command, "host_browse")
        other = handle_host_text(
            act["id"], _ctx("b3", "telegram", "someone-else"),
            store_path=self.store)
        self.assertFalse(other.ok)
        again = handle_host_text(
            act["id"], _ctx("b2", "telegram", self.member),
            store_path=self.store)
        self.assertTrue(again.duplicate)
        self.assertEqual(again.reply, "")

    def test_quick_buy_exactly_once(self):
        septorch("join", player=self.member, store_path=self.store)
        first = self.host("quick buy medkit", "q1")
        self.assertTrue(first.ok, first.reply)
        dup = self.host("quick buy medkit", "q1")
        self.assertTrue(dup.duplicate)
        self.assertEqual(dup.reply, "")
        bal = septorch("balance", player=self.member,
                       store_path=self.store)
        self.assertEqual(
            bal["inventory"].get("medkit", 0), 1)

    def test_read_redelivery_stands_down(self):
        self.assertTrue(self.host("shops", "r1").reply)
        dup = self.host("shops", "r1")
        self.assertTrue(dup.duplicate)
        self.assertEqual(dup.reply, "")

    def test_vault_and_paycheck_doors(self):
        for text in ("vault", "paycheck"):
            res = self.host(text, f"v-{text}")
            self.assertIsNotNone(res)
            self.assertTrue(res.reply, text)
        tap = self.host("devon-vault", "v-tap")
        self.assertTrue(tap.reply)


if __name__ == "__main__":
    unittest.main()
