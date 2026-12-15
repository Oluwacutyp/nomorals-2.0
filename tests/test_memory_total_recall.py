"""Total recall: every surface ingested, unified cross-chat retrieval."""
from types import SimpleNamespace

import pytest

from nomorals.memory import MemoryManager
from nomorals.memory import total_recall as tr
from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef
from nomorals.storage.db import Database


class Ctx:
    def __init__(self, db):
        self.db = db
        self.settings = None
        self.router = None
        self.memory = None


@pytest.fixture()
def mgr():
    db = Database(":memory:")
    db.migrate()
    ctx = Ctx(db)
    m = MemoryManager(ctx, vector_backend="legacy")
    ctx.memory = m
    return m


def msg(platform, chat_id, kind, text, sender="Adaeze", mid="1",
        title="", own=False):
    return ChatMessage(
        chat=ChatRef(platform=platform, chat_id=chat_id, kind=kind,
                     title=title),
        incoming=not own, text=text, sender=sender, message_id=mid,
        meta={"own_message": True} if own else {})


def seed_all(mgr):
    surfaces = [
        msg("telegram-bot", "111", ChatKind.DM,
            "dentist appointment Friday Lekki clinic", "owner", "a1"),
        msg("telegram", "222", ChatKind.GROUP,
            "mum birthday party Ikeja house Sunday", "Adaeze", "b1",
            title="Family"),
        msg("telegram", "333", ChatKind.CHANNEL,
            "fibre internet plan 25000 naira", "channel", "c1",
            title="Tech"),
        msg("telegram", "444", ChatKind.DM,
            "land documents lawyer Emeka Surulere", "Bola", "d1"),
        msg("whatsapp", "555", ChatKind.GROUP,
            "client invoice branding overdue", "Funmi", "e1",
            title="Work"),
        msg("telegram", "444", ChatKind.DM,
            "send the survey plan please", "owner", "d2", own=True),
    ]
    return [tr.ingest_message(mgr.db, m) for m in surfaces]


def test_every_surface_ingested_and_searchable(mgr):
    results = seed_all(mgr)
    assert all(r["stored"] for r in results)
    for query, chat in [("dentist Lekki", "telegram-bot:111"),
                        ("birthday Ikeja", "telegram:222"),
                        ("fibre naira", "telegram:333"),
                        ("lawyer Emeka", "telegram:444"),
                        ("invoice branding", "whatsapp:555"),
                        ("survey plan", "telegram:444")]:
        res = mgr.search_conversations(query, limit=5)
        assert any(m["conversation_id"] == chat
                   for m in res["messages"]), query


def test_dedupe_by_platform_message_id(mgr):
    m = msg("telegram", "222", ChatKind.GROUP, "hello family", mid="x1")
    assert tr.ingest_message(mgr.db, m)["stored"]
    m2 = msg("telegram", "222", ChatKind.GROUP, "hello family", mid="x1")
    dup = tr.ingest_message(mgr.db, m2)
    assert not dup["stored"] and dup["reason"] == "duplicate"
    assert mgr.db.scalar("SELECT COUNT(*) FROM messages") == 1


def test_unified_recall_natural_no_provenance_narration(mgr):
    seed_all(mgr)
    res = mgr.unified_recall("birthday party", current_chat="telegram-bot:111")
    lines = res["context_lines"]
    assert any("birthday" in ln for ln in lines)
    # Other-chat memories are attributed (never passed off as said
    # here); silent provenance applies within the same chat only.
    assert any("Family" in ln for ln in lines)
    # provenance still structured/on demand
    assert res["messages"][0]["conversation_id"] == "telegram:222"


def test_provenance_always_mode(mgr):
    seed_all(mgr)
    settings = SimpleNamespace(
        total_recall_provenance_mode="always",
        total_recall_cross_chat_mode="unified")
    res = tr.unified_recall(mgr, "birthday", settings=settings,
                            current_chat="telegram-bot:111")
    assert any("Family" in ln for ln in res["context_lines"])


def test_per_chat_only_and_unshared(mgr):
    seed_all(mgr)
    settings = SimpleNamespace(
        total_recall_cross_chat_mode="per-chat-only",
        total_recall_provenance_mode="silent")
    res = tr.unified_recall(mgr, "birthday", settings=settings,
                            current_chat="telegram-bot:111")
    assert res["messages"] == []
    # unshared chat: remembered for itself, invisible cross-chat
    settings2 = SimpleNamespace(
        total_recall_unshared_chats=["telegram:222"])
    tr.ingest_message(mgr.db, msg("telegram", "222", ChatKind.GROUP,
                                  "secret family recipe egusi",
                                  mid="s1"), settings=settings2)
    cross = tr.search_conversations(mgr.db, "egusi", settings=settings2)
    assert cross["messages"] == []
    own = tr.search_conversations(mgr.db, "egusi", settings=settings2,
                                  chat_key="telegram:222",
                                  cross_chat=False)
    assert own["messages"]


def test_ingest_modes_and_excluded(mgr):
    off = SimpleNamespace(total_recall_ingest_mode="off")
    assert not tr.ingest_message(
        mgr.db, msg("telegram", "1", ChatKind.DM, "hi there friend"),
        settings=off)["stored"]
    noch = SimpleNamespace(total_recall_ingest_mode="no-channels")
    assert not tr.ingest_message(
        mgr.db, msg("telegram", "2", ChatKind.CHANNEL, "post here now"),
        settings=noch)["stored"]
    excl = SimpleNamespace(total_recall_excluded_chats=["telegram:9"])
    assert not tr.ingest_message(
        mgr.db, msg("telegram", "9", ChatKind.DM, "private words here"),
        settings=excl)["stored"]
    owner_only = SimpleNamespace(total_recall_ingest_mode="owner-only")
    assert not tr.ingest_message(
        mgr.db, msg("telegram", "3", ChatKind.GROUP, "stranger words"),
        settings=owner_only, is_owner=False)["stored"]


def test_backfill_indexes_existing_log(mgr):
    from nomorals.core.ids import new_id
    from nomorals.storage.conversations import ConversationLog
    log = ConversationLog(mgr.db)
    log.ensure_conversation("whatsapp:777", title="Old", agent="partner",
                            channel="whatsapp", now=1000)
    log.append_message(row_id=new_id(), conversation_id="whatsapp:777",
                       role="user", content="old message about garri prices",
                       name="Funmi", created_at=1000)
    report = mgr.index_conversations()
    assert report["indexed"] >= 1
    res = mgr.search_conversations("garri")
    assert res["messages"][0]["conversation_id"] == "whatsapp:777"
    # idempotent
    assert mgr.index_conversations()["indexed"] == 0


def test_chats_overview_and_thread_and_person_filter(mgr):
    seed_all(mgr)
    ov = mgr.chats_overview()
    assert ov["count"] == 5 and ov["total_messages"] == 6
    thread = mgr.conversation_thread("telegram:444")
    assert thread["count"] == 2
    by_person = mgr.search_conversations("documents", person="Bola")
    assert by_person["messages"]
    ctx = mgr.chat_context("telegram:222")
    assert ctx["overview"]["title"] == "Family"


def test_retention_unlimited_default(mgr):
    seed_all(mgr)
    assert tr.purge_expired(mgr.db)["purged"] == 0
    assert mgr.db.scalar("SELECT COUNT(*) FROM messages") == 6


def test_gateway_ingests_before_rate_limit(mgr):
    from nomorals.social.chat.gateway import ChatGateway
    gw = ChatGateway({"telegram": SimpleNamespace(name="telegram")},
                     db=mgr.db, max_per_hour=1)
    seen = []
    gw._inbound = seen.append
    for i in range(3):
        gw._on_inbound(msg("telegram", "999", ChatKind.GROUP,
                           f"flood message number {i} about yam",
                           sender="Stranger", mid=f"f{i}"))
    # rate limiter dropped some from handler, all remembered
    assert mgr.db.scalar(
        "SELECT COUNT(*) FROM messages WHERE conversation_id='telegram:999'"
    ) == 3
    res = mgr.search_conversations("yam")
    assert len(res["messages"]) == 3


def test_chat_commands_search_chats_thread(mgr):
    seed_all(mgr)
    from nomorals.agents.proactive import control_memory
    ctx = SimpleNamespace(memory=mgr, settings=None)
    out = control_memory("search birthday", ctx)
    assert "birthday" in out and "`/memories thread telegram:222`" in out
    out = control_memory("chats", ctx)
    assert "Family" in out and "`/memories thread" in out
    out = control_memory("thread telegram:222", ctx)
    assert "birthday" in out and "`/memories chats`" in out
    out = control_memory("dashboard", ctx)
    assert "total recall:" in out and "6 messages" in out


def test_content_bearing_service_posts_remembered(mgr):
    peer = msg("telegram", "222", ChatKind.GROUP,
               "peer bot announced tournament results", mid="p1")
    peer.meta = {"service": "peer_post", "observe_only": True}
    assert tr.ingest_message(mgr.db, peer)["stored"]
    status = msg("whatsapp", "status@broadcast", ChatKind.DM,
                 "status selling Ankara fabrics", sender="Funmi", mid="w1")
    status.meta = {"service": "status_post"}
    assert tr.ingest_message(mgr.db, status)["stored"]
    join = msg("telegram", "222", ChatKind.GROUP, "Segun joined",
               mid="j1")
    join.meta = {"service": "join"}
    assert not tr.ingest_message(mgr.db, join)["stored"]
    assert mgr.search_conversations("tournament results")["messages"]
    assert mgr.search_conversations("Ankara fabrics")["messages"]


def test_edit_updates_remembered_text(mgr):
    assert tr.ingest_message(mgr.db, msg(
        "telegram", "222", ChatKind.GROUP, "meeting at noon tomorrow",
        mid="e1"))["stored"]
    edited = msg("telegram", "222", ChatKind.GROUP,
                 "meeting moved to evening tomorrow", mid="e1")
    edited.meta = {"edited": True}
    res = tr.ingest_message(mgr.db, edited)
    assert res["stored"] and res["reason"] == "edited"
    assert mgr.db.scalar("SELECT COUNT(*) FROM messages") == 1
    assert mgr.search_conversations("evening tomorrow")["messages"]
    assert not mgr.search_conversations("noon")["messages"]
