"""Wave 49 suite-campaign queue regressions.

- The reading pager gate matches output_router.transport_caps:
  in-place text edit + never WhatsApp; native keyboards are not
  required (the Telegram userbot renders authored buttons as
  tappable action lines), so telegram: chats page again.
- RuntimeSearchMixin stands alone: _ref_from_key is defined on
  the mixin its novel/book surfaces call it through.
"""

from nomorals.agents.partner.runtime_search import (
    RuntimeSearchMixin,
    _reading_pager_ok,
)


def test_reading_pager_ok_userbot_and_bot():
    assert _reading_pager_ok("telegram:1") is True
    assert _reading_pager_ok("telegram-bot:1") is True
    assert _reading_pager_ok("telegram-personal:1") is True
    assert _reading_pager_ok("whatsapp:1") is False
    assert _reading_pager_ok("sms:1") is False
    assert _reading_pager_ok("") is False


def test_search_mixin_ref_from_key_standalone():
    mixin = RuntimeSearchMixin.__new__(RuntimeSearchMixin)
    ref = mixin._ref_from_key("telegram:123")
    assert ref.platform == "telegram"
    assert ref.chat_id == "123"
    ref = mixin._ref_from_key("local")
    assert ref.platform == "local"
    assert ref.chat_id == "local"
