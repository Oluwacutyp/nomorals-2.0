"""Group-context residuals: ingest fields, non-brain sends, identity."""
from nomorals.memory import total_recall as tr
from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef
from nomorals.storage.db import Database


def _db():
    db = Database(":memory:")
    db.migrate()
    return db


def _msg(platform, chat_id, kind, text, mid, **kw):
    return ChatMessage(
        chat=ChatRef(platform=platform, chat_id=chat_id, kind=kind,
                     title="House"),
        incoming=True, text=text, sender=kw.pop("sender", "Ada"),
        sender_id="42", message_id=mid, **kw)


def test_ingest_persists_reply_username_mentioned():
    db = _db()
    m = _msg("telegram-bot", "-100123", ChatKind.GROUP,
             "yes that venue", "10", reply_to="9",
             sender_username="adaeze", mentioned=True)
    assert tr.ingest_message(db, m)["stored"]
    row = db.query_one("SELECT * FROM message_index")
    assert row["reply_to"] == "9"
    assert row["sender_username"] == "adaeze"
    assert row["mentioned"] == 1
    found = tr.search_conversations(db, "venue")["messages"][0]
    assert found["reply_to"] == "9"
    assert found["sender_username"] == "adaeze"
    assert found["mentioned"] is True


def test_telegram_bot_userbot_same_group_one_conversation():
    db = _db()
    a = _msg("telegram-bot", "-100123", ChatKind.GROUP,
             "bot saw venue Lekki", "10")
    b = _msg("telegram", "-100123", ChatKind.GROUP,
             "userbot saw banner", "11", sender="Bola")
    assert tr.ingest_message(db, a)["stored"]
    assert tr.ingest_message(db, b)["stored"]
    convs = db.query("SELECT DISTINCT conversation_id FROM messages")
    assert [c["conversation_id"] for c in convs] == ["telegram:-100123"]
    # Same platform message id via both surfaces dedupes.
    dup = _msg("telegram", "-100123", ChatKind.GROUP,
               "bot saw venue Lekki", "10")
    assert tr.ingest_message(db, dup)["reason"] == "duplicate"
    # DM identity is NOT unified (different people/contexts).
    assert tr.canonical_conversation_id(
        ChatRef(platform="telegram-bot", chat_id="42",
                kind=ChatKind.DM)) == "telegram-bot:42"


def test_gateway_logs_non_brain_send_into_history():
    from nomorals.social.chat.gateway import ChatGateway

    class Adapter:
        name = "telegram-bot"

        def send(self, chat, text, **kw):
            from nomorals.social.chat.base import SendResult
            return SendResult(ok=True, platform=self.name,
                              message_id="99")

    db = _db()
    # Real construction (wave 16): __new__ bypass left the outbox
    # lane state uninitialised and send() died on it.
    gw = ChatGateway({"telegram-bot": Adapter()}, db=db,
                     durable_outbox=False)
    gw._send_direct = lambda platform, chat, text, **kw: Adapter().send(
        chat, text)
    chat = ChatRef(platform="telegram-bot", chat_id="-100123",
                   kind=ChatKind.GROUP, title="House")
    res = gw.send("telegram-bot", chat, "game started, pick a number",
                  origin_command="/game", reply_to="10")
    assert res.ok
    rows = db.query("SELECT * FROM messages WHERE role='assistant'")
    assert len(rows) == 1
    assert rows[0]["conversation_id"] == "telegram:-100123"
    idx = db.query_one("SELECT * FROM message_index")
    assert idx["platform_message_id"] == "99"
    assert idx["reply_to"] == "10"
    assert idx["role"] == "assistant"
