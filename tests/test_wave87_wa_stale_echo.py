"""Wave 87: WA stale-replay nav inert, degraded/empty echo,
monotonic nav deadline (striker F1/F2, clock C1). Fake legs."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef
from nomorals.social.chat.whatsapp import WhatsAppAdapter

GROUP = "120363@g.us"; ADA = "234801@s.whatsapp.net"

class Wave87(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        env = {k: v for k, v in os.environ.items() if not k.startswith("NM_WA_")}
        p = mock.patch.dict(os.environ, env, clear=True); p.start()
        self.addCleanup(p.stop); self.addCleanup(self._tmp.cleanup)
        self.adapter = WhatsAppAdapter(outbox_dir=str(Path(self._tmp.name)/"o"))
        self.calls = []
        self.adapter._send_cmd = lambda cmd, timeout=25.0: (self.calls.append(dict(cmd)), {"ok": True, "message_id": "M1", "buttons_form": "list"})[1]
        self.adapter.connected.set()
        self.chat = ChatRef(platform="whatsapp", chat_id=GROUP, kind=ChatKind.GROUP)
        self.adapter._last_sender[GROUP] = ADA
        self.key = self.adapter._open_button_page_session(
            self.chat, "shop", [[(f"B{i}", f"cmd {i}")] for i in range(44)], "list")
        self.assertTrue(self.key)

    def _msg(self, text, stale=False):
        m = ChatMessage(chat=self.chat, incoming=True, sender_id=ADA, text=text)
        if stale: m.meta["stale_replay"] = True
        return m

    def test_stale_tap_and_plain_word_inert(self):
        seen = []
        for text in (f"wa_page {self.key} 2", "next"):
            self.adapter._deliver(seen.append, self._msg(text, stale=True))
        self.adapter._wait_nav_idle(2)
        self.assertEqual(len(seen), 2)          # handler owns stale
        self.assertEqual(self.calls, [])        # no render sent

    def test_fresh_plain_word_still_walks(self):
        seen = []
        self.adapter._deliver(seen.append, self._msg("next"))
        self.assertTrue(self.adapter._wait_nav_idle(5))
        self.assertTrue(self.calls)

    def test_degraded_echo_matches(self):
        self.adapter._note_own_send(GROUP, "Balance 50")
        self.assertTrue(self.adapter._was_own_reply(
            GROUP, "Balance 50\n• Shop — ```/shop```", ""))
        self.assertFalse(self.adapter._was_own_reply(GROUP, "Balance 51", ""))

    def test_empty_button_echo(self):
        self.assertFalse(self.adapter._was_own_reply(GROUP, "", ""))
        self.adapter._note_own_send(GROUP, "\x00buttons")
        self.assertTrue(self.adapter._was_own_reply(GROUP, "", ""))
        self.assertFalse(self.adapter._was_own_reply("999@g.us", "", ""))

    def test_nav_deadline_monotonic_source(self):
        src = Path("nomorals/social/chat/whatsapp.py").read_text()
        seg = src[src.index("def _wait_nav_idle"):src.index("def stop", src.index("def _wait_nav_idle"))]
        self.assertIn("time.monotonic()", seg)
        self.assertNotIn("time.time()", seg)

if __name__ == "__main__":
    unittest.main()
