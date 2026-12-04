"""Deleted messages stay retrievable (owner) + visible to mods + deeper /Devon report.

Slice 1: a sensed group deletion keeps the FULL original in a durable
store, tombstoned — never trimmed to the 200-char audit excerpt, never
evicted by the live-cache ring. The owner retrieves it via /glog deleted.
Slice 2: every bot-executed delete (moderation rule, captcha hold, manual)
is recorded in the same store with the rule that fired; mods see it,
ordinary members cannot. Slice 3: the /Devon report gains a detail block
per tool and a dive-deeper button per tool used.
"""
from __future__ import annotations

from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef
from nomorals.social.chat.group_surface import (
    GroupStore,
    GroupSurface,
)

KEY = "telegram:-100123"
OWNER_ID = "5478650254"
MEMBER_ID = "999"
AUTHOR_ID = "111"
LONG_TEXT = ("lorem ipsum dolor sit amet " * 30).strip()  # ~800 chars: proves no excerpt trim


def _surface(tmp_path) -> GroupSurface:
    return GroupSurface(GroupStore(tmp_path / "groups.json").load())


def _cache(surface, mid="77", text=LONG_TEXT, user_id=AUTHOR_ID,
           ts=1000.0):
    surface._cache_message(KEY, message_id=mid, user_id=user_id,
                           text=text, sticker_key="", now=ts)


# ── slice 1: durable deleted-message store ─────────────────────────────

def test_delete_keeps_full_original_tombstoned(tmp_path):
    surface = _surface(tmp_path)
    _cache(surface)
    out = surface.handle_delete(KEY, message_id="77",
                                by_user_id="222", ts=1001.0)
    assert out["cached"] is True
    rec = surface.deleted_message(KEY, "77")
    assert rec is not None
    assert rec["text"] == LONG_TEXT  # full original, NOT the 200-char excerpt
    assert len(rec["text"]) > 200
    assert rec["user_id"] == AUTHOR_ID
    assert rec["deleted_by"] == "222"
    assert rec["kind"] == "user"
    assert rec["recovered"] is True
    assert rec["deleted_ts"] == 1001.0
    assert rec["ts"] == 1000.0
    # The live cache entry is gone (existing behaviour kept)...
    assert surface._cached(KEY, "77") is None
    # ...but the durable store still holds it after a reload.
    again = GroupSurface(GroupStore(tmp_path / "groups.json").load())
    assert again.deleted_message(KEY, "77")["text"] == LONG_TEXT
    # ...and the audit still carries its excerpt (existing behaviour kept).
    assert any(e.get("kind") == "antidelete"
               and e.get("excerpt") for e in surface.audit(KEY))


def test_delete_unknown_id_records_unrecovered_honestly(tmp_path):
    surface = _surface(tmp_path)
    out = surface.handle_delete(KEY, message_id="404",
                                by_user_id="222", ts=1001.0)
    assert out["cached"] is False
    rec = surface.deleted_message(KEY, "404")
    assert rec is not None
    assert rec["recovered"] is False
    assert rec["text"] == ""


def test_deleted_store_caps_at_ring(tmp_path):
    surface = _surface(tmp_path)
    entry = surface.store.group(KEY)
    entry["deleted"] = [
        {"message_id": str(i), "text": f"old {i}", "user_id": "1",
         "ts": float(i), "deleted_ts": float(i), "kind": "user",
         "recovered": True}
        for i in range(200)
    ]
    surface.record_deleted(KEY, message_id="new", user_id="1",
                           text="newest", ts=9999.0, deleted_ts=9999.0,
                           kind="user")
    kept = surface.deleted_messages(KEY, limit=500)
    assert len(kept) == 200
    assert kept[0]["message_id"] == "new"  # newest first
    assert all(r["message_id"] != "0" for r in kept)  # oldest evicted


def test_deleted_list_newest_first(tmp_path):
    surface = _surface(tmp_path)
    _cache(surface, mid="1", text="first", ts=1000.0)
    _cache(surface, mid="2", text="second", ts=1001.0)
    surface.handle_delete(KEY, message_id="1", ts=1010.0)
    surface.handle_delete(KEY, message_id="2", ts=1011.0)
    listed = surface.deleted_messages(KEY)
    assert [r["message_id"] for r in listed] == ["2", "1"]


# ── slice 2: moderation deletes + retrieval gate ───────────────────────

def _runtime(tmp_home):
    tmp_home = str(tmp_home)
    from nomorals.agents.context import build_context
    from nomorals.agents.partner_runtime import PartnerRuntime
    from nomorals.core.config import load_settings
    from nomorals.social.chat.base import ChatAdapter, SendResult
    from nomorals.social.chat.gateway import ChatGateway

    class FakeAdapter(ChatAdapter):
        def __init__(self):
            super().__init__(media_dir="/tmp/nm-test-media")
            self.deleted: list[tuple[str, str]] = []
            self.fail_delete = False

        def run(self, handler):
            pass

        def send(self, chat, text, *, reply_to="", buttons=None,
                 **kwargs):
            return SendResult(ok=True, platform="telegram",
                              message_id="m1")

        def admin_member(self, chat, user_id):
            if str(user_id) == OWNER_ID:
                return {"status": "creator"}
            return {"status": "member"}

        def admin_delete(self, chat, message_id):
            self.deleted.append((str(chat.chat_id), str(message_id)))
            if self.fail_delete:
                return {"ok": False, "error": "message not found"}
            return {"ok": True}

    settings = load_settings(overrides={
        "home": tmp_home,
        "partner.platforms": "telegram",
        "partner.owner_chats": OWNER_ID,
        "partner.owner_sender_ids": OWNER_ID,
    })
    context = build_context(settings, with_executor=False,
                            with_tools=False)
    gateway = ChatGateway({"telegram": FakeAdapter()}, db=context.db)
    return PartnerRuntime(context, gateway=gateway)


def _group_msg(text="see this link https://example.com/x", mid="77",
               sender_id=AUTHOR_ID, sender="Spammer"):
    return ChatMessage(
        chat=ChatRef(platform="telegram", chat_id="-100123",
                     kind=ChatKind.GROUP, title="builders"),
        incoming=True, text=text, sender=sender, sender_id=sender_id,
        message_id=mid)


def test_moderation_delete_recorded_with_rule(tmp_path):
    rt = _runtime(tmp_path)
    surface = rt._group_surface()
    adapter = rt._group_adapter("telegram")
    msg = _group_msg()
    ok = rt._execute_group_action(
        surface, KEY, adapter, msg,
        {"kind": "delete", "rule": "link-lock",
         "reason": "links not allowed", "user_id": AUTHOR_ID})
    assert ok is True
    assert adapter.deleted == [("-100123", "77")]
    rec = surface.deleted_message(KEY, "77")
    assert rec is not None
    assert rec["kind"] == "moderation"
    assert rec["rule"] == "link-lock"
    assert rec["reason"] == "links not allowed"
    assert rec["text"] == "see this link https://example.com/x"
    assert rec["user_id"] == AUTHOR_ID


def test_failed_delete_is_not_recorded(tmp_path):
    rt = _runtime(tmp_path)
    surface = rt._group_surface()
    adapter = rt._group_adapter("telegram")
    adapter.fail_delete = True
    ok = rt._execute_group_action(
        surface, KEY, adapter, _group_msg(),
        {"kind": "delete", "rule": "link-lock",
         "reason": "links not allowed", "user_id": AUTHOR_ID})
    assert ok is False
    assert surface.deleted_message(KEY, "77") is None


def test_glog_deleted_lists_and_shows_full_original(tmp_path):
    rt = _runtime(tmp_path)
    surface = rt._group_surface()
    _cache(surface)
    surface.handle_delete(KEY, message_id="77", by_user_id="222",
                          ts=1001.0)
    admin_msg = _group_msg(text="", mid="90", sender_id=OWNER_ID,
                           sender="owner")
    out = rt._control_glog("deleted", admin_msg)
    assert "77" in out
    assert "deleted" in out.lower()
    out = rt._control_glog("deleted 77", admin_msg)
    assert LONG_TEXT in out  # the full original, not the excerpt
    assert "deleted by 222" in out or "222" in out


def test_glog_deleted_refuses_ordinary_member(tmp_path):
    rt = _runtime(tmp_path)
    surface = rt._group_surface()
    _cache(surface)
    surface.handle_delete(KEY, message_id="77", by_user_id="222",
                          ts=1001.0)
    member_msg = _group_msg(text="", mid="90", sender_id=MEMBER_ID,
                            sender="member")
    out = rt._control_glog("deleted 77", member_msg)
    assert LONG_TEXT not in out
    assert "admin" in out.lower()


def test_glog_deleted_empty_is_honest(tmp_path):
    rt = _runtime(tmp_path)
    admin_msg = _group_msg(text="", mid="90", sender_id=OWNER_ID,
                           sender="owner")
    out = rt._control_glog("deleted", admin_msg)
    assert "no deleted" in out.lower()
    out = rt._control_glog("deleted 404", admin_msg)
    assert "no deleted" in out.lower()


# ── slice 3: deeper /Devon report ──────────────────────────────────────

def test_devon_report_has_detail_and_dive_buttons(tmp_path):
    rt = _runtime(tmp_path)
    out = rt._control_devon("check the logs", "telegram:5478650254")
    assert hasattr(out, "text") and hasattr(out, "buttons")
    assert "logs_tail" in out.text or "logs" in out.text.lower()
    # One dive-deeper button per tool used in the run.
    # Buttons store the command WITHOUT the leading slash
    # (tgbot_buttons._pair strips it; the tap re-adds it).
    flat = [cmd for row in (out.buttons or []) for _, cmd in row]
    assert any(c.startswith("devon deep logs_tail") for c in flat), flat
    assert any(c.startswith("devon deep ") for c in flat)
    # Detail block: one line per tool step.
    assert "Detail" in out.text or "detail" in out.text


def test_devon_deep_logs_returns_full_tail(tmp_path):
    rt = _runtime(tmp_path)
    log_file = rt.context.settings.resolve(
        rt.context.settings.log.file)
    if log_file:
        from pathlib import Path
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        Path(log_file).write_text(
            "\n".join(f"line {i}" for i in range(30)),
            encoding="utf-8")
    out = rt.handle_control("/devon deep logs_tail",
                            "telegram:5478650254")
    text = out if isinstance(out, str) else str(out.text)
    assert "line 29" in text or "no log file" in text


def test_devon_deep_git_status(tmp_path):
    rt = _runtime(tmp_path)
    out = rt.handle_control("/devon deep git_status",
                            "telegram:5478650254")
    text = out if isinstance(out, str) else str(out.text)
    assert "branch:" in text and "commit:" in text


def test_devon_deep_unknown_tool_is_honest(tmp_path):
    rt = _runtime(tmp_path)
    out = rt.handle_control("/devon deep nosuchtool",
                            "telegram:5478650254")
    text = out if isinstance(out, str) else str(out.text)
    assert "no such tool" in text.lower()


def test_devon_redigest_unknown_run_is_honest(tmp_path):
    rt = _runtime(tmp_path)
    out = rt.handle_control("/devon redigest devon_nope123",
                            "telegram:5478650254")
    text = out if isinstance(out, str) else str(out.text)
    assert "no such run" in text.lower()


def test_devon_deep_reply_edits_report_in_place(tmp_path):
    rt = _runtime(tmp_path)
    out = rt.handle_control("/devon deep git_status",
                            "telegram:5478650254")
    assert hasattr(out, "session") and hasattr(out, "session_edit")
    assert out.session == "devon"
    assert out.session_edit is True
    flat = [cmd for row in (out.buttons or []) for _, cmd in row]
    assert any(c.startswith("devon redigest ") for c in flat)
