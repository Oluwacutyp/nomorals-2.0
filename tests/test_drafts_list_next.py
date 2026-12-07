"""The /drafts board: a long list arrives in parts, truncated, with no Next
and no approve/discard (owner 2026-12-07, screenshot 1003666081_1_cr6v.jpg).

The live DM carried a numbered ideas list (items 19-45 visible) split into
5 parts tagged (1/5)...(5/5), each item cut to 70 chars with "…", buttons
for the first 8 drafts only ("drafts show {i}"), no approve/discard, no Next.
The fix: the board is ONE live message — full details per item, 8 items per
page with Prev/Next, per-item approve/discard, live-edited in place on tap.
"""
from __future__ import annotations

import html
import re
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.social.drafts import DraftQueue, reviewable_drafts
from tests.test_double_send_apps import (
    _TEST_TMPDIR,
    OWNER_TG_ID,
    TgPersonalAdapter,
    _clean_fake_group_claims,
    _context,
    _dm_msg,
    _runtime,
    _texts,
    _uniq_id,
)

PAGE_SIZE = 8
N_DRAFTS = 45

_PART_LABEL_RE = re.compile(r"\(\d+/\d+\)\s*$")


def _draft_text(i: int) -> str:
    """One realistic long idea — over 70 chars, so the base preview cuts it."""
    topics = [
        "Unpopular opinion: Everyone's hyped, but I'm watching what breaks first when the market turns and the leverage unwinds.",
        "Building in public this week — what's one thing you shipped that you're quietly proud of, even if nobody noticed it yet?",
        "What's the hardest lesson you learned building your thing? Mine: nobody cares about the product until the distribution works.",
        "Worth your attention: What's your take — hype or real shift? The new model wave looks like infrastructure, not a demo.",
    ]
    return f"{topics[i % len(topics)]} (idea {i})"


class EditingAdapter(TgPersonalAdapter):
    """The personal bot adapter, with a live-like edit verb: an edit
    replaces the recorded send in place and is logged, so the test can
    tell an in-place live edit from a fresh follow-up send."""

    def __init__(self) -> None:
        super().__init__()
        self.edits: list[tuple[str, str, object]] = []

    def edit_message(self, chat, message_id, text, *, buttons=None,
                     parse_mode=""):
        n = int(str(message_id)[1:])
        self.sent[n - 1] = (text, buttons)
        self.edits.append((str(message_id), text, buttons))
        return {"ok": True, "message_id": str(message_id)}


@pytest.fixture()
def board(monkeypatch):
    """One personal-bot runtime over a per-test draft queue, 45 long drafts."""
    _clean_fake_group_claims()
    tmp = tempfile.TemporaryDirectory(prefix="nm-drafts-list-",
                                      dir=_TEST_TMPDIR)
    ctx = _context(tmp.name)
    ad = {"telegram-personal": EditingAdapter()}
    rt = _runtime(ctx, ad)
    qpath = Path(tmp.name) / "drafts.db"

    def _queue():
        return DraftQueue(qpath)

    rt._draft_queue = _queue  # type: ignore[method-assign]
    seed = DraftQueue(qpath)
    ids = []
    try:
        for i in range(1, N_DRAFTS + 1):
            ids.append(seed.create_draft(
                _draft_text(i), platforms=["telegram"]).id)
    finally:
        seed.close()
    yield rt, ad, ids
    tmp.cleanup()


def _drive(rt, text, *, tapped: str = ""):
    msg = _dm_msg(text, _uniq_id(), platform="telegram-personal",
                  chat_id=OWNER_TG_ID)
    if tapped:
        # The live adapters' synthetic tap message (telegram.py
        # _handle_callback / _handle_callback_query): the tap rides
        # as "/"+data with the tapped message stamped in meta.
        msg.meta["callback_query"] = True
        msg.meta["tapped_message_id"] = tapped
    rt._process_inner(msg)


def _answers(ad):
    """The board's sends, excluding the ⏳ working message."""
    return [t for t in _texts(ad["telegram-personal"])
            if not t.startswith("⏳")]


def _board_id(ad):
    """Message id of the first non-⏳ send (the board)."""
    for i, (t, _b) in enumerate(ad["telegram-personal"].sent):
        if not t.startswith("⏳"):
            return f"m{i + 1}"
    raise AssertionError("no board send")


def _all_button_data(ad):
    out = []
    for _t, b in ad["telegram-personal"].sent:
        if not b:
            continue
        for row in b:
            for _label, data in row:
                out.append(data)
    return out


def test_long_list_is_one_message_with_next_not_parts(board):
    """The live shape: 45 drafts arrived as 5 labelled parts. The board
    must be ONE message with a Next button, never (i/n) parts — and the
    board owns its page (not a reader intro: the reader cannot carry
    per-page approve/discard, its authored buttons die on page-turn)."""
    rt, ad, _ids = board
    _drive(rt, "/drafts")
    texts = _answers(ad)
    assert not any(_PART_LABEL_RE.search(t) for t in texts), texts
    assert len(texts) == 1, [t[:80] for t in texts]
    assert "📄" not in texts[0], texts[0][:300]
    data = _all_button_data(ad)
    assert any(d == "drafts page 2" or d.endswith(" n") for d in data), data


def _plain(text: str) -> str:
    """The board's render as the owner reads it. (A stale comment
    here used to claim `card_for_text` HTML-escapes the text
    (`'` → `&#x27;`) and "Telegram unescapes it on display" — FALSE:
    Telegram's HTML parser does NOT decode `&#x27;`, proven by the
    owner screenshot 2026-12-07. The render no longer emits `&#x27;`
    at all (quote=False content escaping); the unescape below is a
    no-op safety net for any legacy escaped text.)"""
    return html.unescape(text)


def _board_order(rt):
    """The board's own order (reviewable_drafts: pending order, newest
    first) — derived from the same source the board reads, so the test
    never assumes a seed order."""
    q = rt._draft_queue()
    try:
        return reviewable_drafts(q)
    finally:
        q.close()


def test_items_carry_full_details(board):
    """No 70-char preview cut: a long draft's FULL text rides the board."""
    rt, ad, _ids = board
    _drive(rt, "/drafts")
    joined = _plain("\n".join(_answers(ad)))
    full = _board_order(rt)[0].content
    assert full in joined, joined[:600]
    assert full.split("(idea")[0].strip() in joined


def test_board_has_approve_discard_per_item(board):
    """The page's items each carry approve (= post) and discard buttons."""
    rt, ad, _ids = board
    _drive(rt, "/drafts")
    data = _all_button_data(ad)
    for draft in _board_order(rt)[:PAGE_SIZE]:
        assert f"draft:post:{draft.id}" in data, data
        assert f"draft:discard:{draft.id}" in data, data


def test_next_pages_the_same_message(board):
    """Tapping Next edits the ONE board message to page 2 (global numbers
    9-16) — no fresh send."""
    rt, ad, _ids = board
    _drive(rt, "/drafts")
    adapter = ad["telegram-personal"]
    assert len(_answers(ad)) == 1
    _drive(rt, "/drafts page 2", tapped=_board_id(ad))
    assert len(_answers(ad)) == 1, _texts(adapter)
    assert len(adapter.edits) == 1, adapter.edits
    edited = _plain(adapter.edits[0][1])
    assert _board_order(rt)[PAGE_SIZE].content in edited, edited[:600]
    assert "9." in edited


def test_approve_live_edits_the_board(board, monkeypatch):
    """Tapping approve posts the draft AND live-edits the board in place:
    the item is marked, its buttons gone, no fresh send."""
    rt, ad, _ids = board
    first = _board_order(rt)[0]
    monkeypatch.setattr(
        "nomorals.social.SocialManager",
        lambda _ctx: SimpleNamespace(
            register_builtins=lambda: SimpleNamespace()))

    def _fake_post(manager, content, *, platforms=None, draft_id=None,
                   queue=None, **_kw):
        if queue is not None and draft_id:
            queue.mark_posted(draft_id)
        return SimpleNamespace(posted=list(platforms or ["telegram"]))

    monkeypatch.setattr("nomorals.social.drafts.execute_post", _fake_post)
    _drive(rt, "/drafts")
    adapter = ad["telegram-personal"]
    assert len(_answers(ad)) == 1
    _drive(rt, f"/draft:post:{first.id}", tapped=_board_id(ad))
    assert len(_answers(ad)) == 1, _texts(adapter)
    assert len(adapter.edits) == 1, adapter.edits
    edited = adapter.edits[0][1]
    assert "✅" in edited, edited[:600]
    data = _all_button_data(ad)
    assert f"draft:post:{first.id}" not in data
    assert f"draft:discard:{first.id}" not in data
    check = rt._draft_queue()
    try:
        assert check.get(first.id).status in ("approved", "posted")
    finally:
        check.close()


def test_discard_live_edits_the_board(board):
    """Tapping discard discards the draft AND live-edits the board in place."""
    rt, ad, _ids = board
    first = _board_order(rt)[0]
    _drive(rt, "/drafts")
    adapter = ad["telegram-personal"]
    assert len(_answers(ad)) == 1
    _drive(rt, f"/draft:discard:{first.id}", tapped=_board_id(ad))
    assert len(_answers(ad)) == 1, _texts(adapter)
    assert len(adapter.edits) == 1, adapter.edits
    edited = adapter.edits[0][1]
    assert "🗑" in edited, edited[:600]
    data = _all_button_data(ad)
    assert f"draft:post:{first.id}" not in data
    assert f"draft:discard:{first.id}" not in data
    check = rt._draft_queue()
    try:
        assert check.get(first.id).status == "discarded"
    finally:
        check.close()
