"""Merlin review gaps: exactly-once, stable mapping, tenant
scope, pagination/search counts, plain-word entry, museum
provenance, plurals gate."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef  # noqa: E402
from tests.test_convtxt_picker import (  # noqa: E402
    DM,
    _callback_of,
    _cmd,
    _FakeWA,
    _number_of,
    _picker_lines,
    _runtime,
    _seeded,
)


def _pick(rt, out, needle, chat=DM, sender_id="777"):
    data = _callback_of(out, needle)
    kind, _, tail = data.partition(" ")
    msg = ChatMessage(chat=chat, incoming=True,
                      text=f"/{kind} {tail}", sender="Owner",
                      sender_id=sender_id, message_id="p1")
    return rt._control_chatops(kind, tail, msg)


def test_duplicate_tap_exactly_once_other_pick_still_works(tmp_path):
    rt, _p, _v, files = _seeded(tmp_path)
    out = _cmd(rt, "convtxt", "")
    first = _pick(rt, out, "Life Sim")
    assert len(files) == 1 and "2 message(s)" in first
    dup = _pick(rt, out, "Life Sim")
    assert len(files) == 1, "duplicate tap exported twice"
    assert "already" in dup.lower()
    # a different selection on same list still pulls (re-arm)
    other = _pick(rt, out, "WA Builders")
    assert len(files) == 2 and "2 message(s)" in other
    # typed number duplicate also consumed
    n = _number_of(out, "WA Builders")
    dup2 = _cmd(rt, "convtxt", str(n))
    assert len(files) == 2 and "already" in dup2.lower()


def test_stable_mapping_snapshot_and_refresh_invalidates(tmp_path):
    rt, personal, _v, files = _seeded(tmp_path)
    out = _cmd(rt, "convtxt", "")
    n = _number_of(out, "Life Sim")
    # store changes after listing: snapshot mapping must not move
    personal.observe_channel_text(
        "telegram", channel_id="-100999", channel_name="AAA New",
        text="new post", source_id="99", ts=1762000000.0)
    summary = _cmd(rt, "convtxt", str(n))
    assert "gm all" in files[-1]["body"], summary
    # refresh: new token, old token stale, numbers re-derived
    out2 = _cmd(rt, "convtxt", "")
    assert "AAA New" in out2.text
    stale = _pick(rt, out, "WA Builders")
    assert "expired" in stale or "replaced" in stale
    assert len(files) == 1


def test_tenant_scope_other_owner_and_chat_cannot_pick(tmp_path):
    rt, _p, _v, files = _seeded(tmp_path)
    out = _cmd(rt, "convtxt", "")
    # same chat, different sender (tenant) cannot spend picker
    summary = _pick(rt, out, "dev-room", sender_id="424242")
    assert files == []
    assert "expired" in summary or "replaced" in summary
    # owner in another chat cannot either; WA/DC entries included
    other = ChatRef(platform="whatsapp", chat_id="23480@s.whatsapp.net",
                    kind=ChatKind.DM, title="Else", peer="23480")
    summary = _pick(rt, out, "WA Builders", chat=other)
    assert files == []
    # enumeration scope: no DMs from any platform
    for dm in ("Precious", "Nina", "Ada"):
        assert dm not in out.text


def test_pagination_real_counts_page_size(tmp_path):
    chats = [{"id": f"120363000000000{i:03d}@g.us",
              "title": f"Group {i:02d}", "kind": "group"}
             for i in range(25)]
    rt, _p, _v, files = _runtime(tmp_path, wa=_FakeWA(chats=chats))
    out = _cmd(rt, "convtxt", "")
    assert "25" in out.text
    assert "page 1" in out.text.lower()
    lines = _picker_lines(out)
    assert len(lines) == 20, lines  # page size 20
    assert any("next" in label.lower()
               for row in out.buttons for label, _ in row)
    # page 2 via typed verb: remaining 5, global numbers 21-25
    out2 = _cmd(rt, "convtxt", "page 2")
    lines2 = _picker_lines(out2)
    assert len(lines2) == 5
    assert lines2[0].startswith("21.")
    assert "page 2" in out2.text.lower()
    assert files == []


def test_search_filters_with_real_counts(tmp_path):
    rt, _p, _v, files = _seeded(tmp_path)
    out = _cmd(rt, "convtxt", "search signals")
    assert "Gold Signals" in out.text
    assert "WA Signals" in out.text
    assert "Life Sim" not in out.text
    assert "2" in out.text and "5" in out.text  # 2 of 5
    assert files == []
    # search pick still exports the right entry
    summary = _pick(rt, out, "Gold Signals")
    assert "tg post one" in files[-1]["body"], summary
    # no match honest
    out2 = _cmd(rt, "convtxt", "search zzznope")
    text = out2 if isinstance(out2, str) else out2.text
    assert "no" in text.lower() and "zzznope" in text


def test_plain_word_entry_examples_documented_and_tools_exist():
    # Plain words reach these via brain tools (NL DM full
    # pipeline); examples must be in command details so the
    # brain/catalog can route them, tools must be registered.
    from nomorals.social.chat import control
    for kind, phrase in (("convtxt", "list my channels"),
                         ("museum", "show me the museum"),
                         ("library", "show my library"),
                         ("artifact", "show my artifacts")):
        detail = control.COMMAND_DETAILS[kind]
        blob = " ".join(detail.values()).lower()
        assert phrase in blob, (kind, phrase)
    # brain tools for museum/library exist in registry source
    import pathlib
    root = pathlib.Path(__file__).resolve().parent.parent
    hits = ""
    for p in (root / "nomorals").rglob("*.py"):
        t = p.read_text(errors="ignore")
        if "museum_library" in t and "museum_census" in t:
            hits += str(p)
    assert hits


def test_museum_artifact_provenance_fields():
    from types import SimpleNamespace

    from nomorals.museum.core import artifacts_exhibitor, render_card_detail
    art = SimpleNamespace(
        id="abc123", type="report", creator="analyst",
        created_at=1762000000.0, content_hash="f" * 64, size=1234,
        mime="text/markdown", mission_id="m1", task_id="t1",
        metadata={"title": "Q3 report", "source": "chat:777"},
        provenance=SimpleNamespace(
            source_type="tool", source_id="report_writer",
            source_timestamp=1761990000.0, confidence=0.9,
            derived_from=["x1"], supersedes=[], contradicts=[],
            verification_state="verified"))
    store = SimpleNamespace(search=lambda limit=0: [art],
                            aliases=lambda: {})
    cards = artifacts_exhibitor(store)
    assert len(cards) == 1
    prov = cards[0]["provenance"]
    assert prov["creator"] == "analyst"
    assert prov["source"] == "chat:777"
    assert prov["source_type"] == "tool"
    assert prov["source_id"] == "report_writer"
    assert prov["stored_at"] == 1762000000.0
    assert prov["content_hash"] == "f" * 64
    detail = render_card_detail(cards[0])
    for needle in ("analyst", "report_writer", "chat:777",
                   "f" * 16):
        assert needle in detail, needle


def test_plurals_gated_owner_only_documented():
    from nomorals.social.chat import control
    for plural, singular in (("museums", "museum"),
                             ("libraries", "library"),
                             ("artifacts", "artifact")):
        assert control.LEGACY_COMMAND_ALIASES[plural] == singular
        assert not control.caller_may_run(plural, is_owner=False)
        assert control.caller_may_run(plural, is_owner=True)
        assert plural not in control.PUBLIC_COMMANDS
        assert plural not in control.CONTROL_COMMANDS  # hidden alias
    # why documented in source comment near aliases
    import pathlib
    src = (pathlib.Path(__file__).resolve().parent.parent
           / "nomorals/social/chat/control.py").read_text()
    idx = src.index('"museums"')
    assert "owner" in src[max(0, idx - 400):idx].lower()
