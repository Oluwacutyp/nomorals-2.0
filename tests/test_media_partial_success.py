"""Media slice 2 — partial success + TypeError (breaker B1+B4).

B1: media lands, a caption-remainder piece fails. The verdict
must be degraded-ok (named), never whole-send failure — a
failure verdict invites the outbox/caller retry to re-send the
landed media (duplicate).

B4: optional ``send_media`` kwargs are signature-probed before
dispatch. A ``TypeError`` raised inside an adapter (possibly
after the media landed) is never answered by re-dispatching
with fewer kwargs; it is delivery-unknown, one attempt.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest

from nomorals.social.chat.base import ChatAdapter, ChatRef, SendResult
from nomorals.social.chat.gateway import ChatGateway


class _Adapter(ChatAdapter):
    name = "telegram-bot"

    def __init__(self, *, text_ok: bool = True,
                 media_type_error: bool = False) -> None:
        super().__init__()
        self.texts: list[str] = []
        self.media: list[tuple[str, str]] = []
        self.media_kwargs: list[dict] = []
        self.text_ok = text_ok
        self.media_type_error = media_type_error

    def run(self, handler):  # pragma: no cover - unused
        pass

    def send(self, chat, text, **kw):
        self.texts.append(text)
        if not self.text_ok:
            return SendResult(ok=False, platform=self.name,
                              error="caption piece rejected")
        return SendResult(ok=True, platform=self.name,
                          message_id="t1")

    def send_media(self, chat, media, *, caption=""):
        # Declares NO optional kwargs: parse_mode/buttons/origin/
        # output must be probed away before dispatch, not
        # discovered via TypeError after it.
        self.media.append((media.path, caption))
        if self.media_type_error:
            raise TypeError("boom inside adapter after dispatch")
        return SendResult(ok=True, platform=self.name,
                          message_id="m1")


class _KwargsAdapter(_Adapter):
    def send_media(self, chat, media, *, caption="", **kw):
        self.media.append((media.path, caption))
        self.media_kwargs.append(kw)
        return SendResult(ok=True, platform=self.name,
                          message_id="m1")


def _gateway(test: unittest.TestCase, adapter: _Adapter):
    tmp = tempfile.mkdtemp(prefix="media-slice2-")
    test.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
    path = os.path.join(tmp, "pic.bin")
    with open(path, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n" + b"0" * 64)
    gw = ChatGateway({"telegram-bot": adapter})
    chat = ChatRef(platform="telegram-bot", chat_id="111")
    return gw, chat, path


class CaptionPartialSuccessTests(unittest.TestCase):
    def test_direct_caption_rest_failure_is_degraded_ok(self):
        adapter = _Adapter(text_ok=False)
        gw, chat, path = _gateway(self, adapter)
        caption = "x" * 3000  # > 1024 caption cap -> remainder
        result = gw.send_file("telegram-bot", chat, path,
                              caption=caption)
        self.assertTrue(result.ok)
        self.assertTrue(result.delivery_degraded)
        self.assertIn("caption remainder failed after media "
                      "landed", result.error)
        self.assertIn("dropped ", result.error)
        self.assertIn(" chars in ", result.error)
        self.assertEqual(result.message_id, "m1")
        self.assertEqual(len(adapter.media), 1)  # never re-sent

    def test_durable_caption_rest_failure_is_degraded_ok(self):
        adapter = _Adapter(text_ok=False)
        gw, chat, path = _gateway(self, adapter)
        payload = {
            "platform": "telegram-bot", "chat_key": chat.key,
            "chat_id": "111", "chat_kind": chat.kind,
            "kind": "chat_send_file",
            "media": {"path": path, "kind": "image",
                      "caption": "first"},
            "caption_rest": ["remainder piece", "second piece"],
        }
        result, attempts = gw._deliver_outbox_payload(payload)
        # ok -> outbox completes the row; no retry, no duplicate.
        self.assertTrue(result.ok)
        self.assertTrue(result.delivery_degraded)
        self.assertIn("caption remainder", result.error)
        # Failed piece + the piece after it, amount named.
        self.assertIn("dropped 27 chars in 2 caption piece(s)",
                      result.error)
        self.assertEqual(len(adapter.media), 1)
        self.assertGreaterEqual(attempts, 1)

    def test_caption_rest_success_stays_clean_ok(self):
        adapter = _Adapter(text_ok=True)
        gw, chat, path = _gateway(self, adapter)
        result = gw.send_file("telegram-bot", chat, path,
                              caption="x" * 3000)
        self.assertTrue(result.ok)
        self.assertFalse(result.delivery_degraded)
        self.assertEqual(result.error, "")
        self.assertEqual(len(adapter.media), 1)


class TypeErrorNoRedispatchTests(unittest.TestCase):
    def test_type_error_inside_adapter_one_attempt_unknown(self):
        adapter = _Adapter(media_type_error=True)
        gw, chat, path = _gateway(self, adapter)
        result = gw.send_file(
            "telegram-bot", chat, path, caption="hi",
            buttons=[[("Go", "go")]], origin_command="media")
        self.assertFalse(result.ok)
        self.assertTrue(result.delivery_unknown)
        self.assertIn("not re-dispatched", result.error)
        # Exactly one dispatch: no fewer-kwargs retry, no
        # send_with_retry re-entry.
        self.assertEqual(len(adapter.media), 1)

    def test_undeclared_kwargs_probed_away_before_dispatch(self):
        adapter = _Adapter()
        gw, chat, path = _gateway(self, adapter)
        result = gw.send_file(
            "telegram-bot", chat, path, caption="hi",
            buttons=[[("Go", "go")]], origin_command="media",
            output_kind="media", output_meta={})
        self.assertTrue(result.ok)
        self.assertEqual(len(adapter.media), 1)

    def test_kwargs_adapter_still_receives_options(self):
        adapter = _KwargsAdapter()
        gw, chat, path = _gateway(self, adapter)
        result = gw.send_file(
            "telegram-bot", chat, path, caption="hi",
            buttons=[[("Go", "go")]], origin_command="media")
        self.assertTrue(result.ok)
        self.assertEqual(len(adapter.media), 1)
        self.assertIn("buttons", adapter.media_kwargs[0])
        self.assertIn("origin_command", adapter.media_kwargs[0])


if __name__ == "__main__":
    unittest.main()
