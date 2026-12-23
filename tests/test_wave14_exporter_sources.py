"""Wave-14 exporter corpus: chat-export source importers."""

from __future__ import annotations

import json

import pytest

from nomorals.exporter.corpus import sources
from nomorals.exporter.corpus.sources import (
    import_csv,
    import_discord_json,
    import_file,
    import_jsonl,
    import_whatsapp,
    merge_imports,
)


def test_whatsapp_both_shapes_multiline_and_system():
    text = (
        "[12/03/2024, 09:41:22] Friend: hey there\n"
        "second line of same message\n"
        "[12/03/2024, 09:42:01] Owner: hello\n"
        "12/03/2024, 09:43 - Friend: lunch?\n"
        "12/03/2024, 09:44 - Owner: <Media omitted>\n"
        "12/03/2024, 09:45 - Owner: yes at noon\n")
    result = import_whatsapp(text, owner_names=["Owner"])
    assert result.messages == 4
    entries = result.dialogs[0][1]
    assert entries[0] == (False, "hey there\nsecond line of same message")
    assert entries[1] == (True, "hello")
    assert result.skipped_rows == 1  # media omitted counted


def test_discord_shapes_and_bad_json():
    payload = json.dumps({
        "channel": {"name": "general"},
        "messages": [
            {"author": {"name": "Friend"}, "content": "hi"},
            {"author": {"name": "Owner"}, "content": "hello"},
            {"author": {"name": "Bot"}, "content": ""},
        ]})
    result = import_discord_json(payload, owner_names=["Owner"])
    assert result.dialogs[0][0] == "general"
    assert result.messages == 2 and result.skipped_rows == 1
    bad = import_discord_json("{nope", owner_names=[])
    assert bad.dialogs == [] and bad.errors


def test_jsonl_csv_grouping_and_accounting():
    jsonl = import_jsonl(
        '{"sender": "friend", "text": "hi", "dialog": "a"}\n'
        '{"role": "assistant", "text": "hello", "dialog": "a"}\n'
        '{"sender": "friend", "text": "yo", "dialog": "b"}\n'
        'not json\n')
    assert [t for t, _ in jsonl.dialogs] == ["a", "b"]
    assert jsonl.skipped_rows == 1
    csv_result = import_csv(
        "sender,text,dialog\nfriend,hi,a\nAlex,hello,a\n")
    assert csv_result.messages == 2
    assert csv_result.dialogs[0][1][1][0] is False  # no owner names
    csv_owner = import_csv(
        "sender,text\nfriend,hi\nAlex,hello\n",
        owner_names=["Alex"])
    assert csv_owner.dialogs[0][1][1][0] is True
    assert import_csv("foo,bar\n1,2\n").errors


def test_import_file_detection_and_merge(tmp_path):
    path = tmp_path / "chat.jsonl"
    path.write_text(
        '{"role": "user", "text": "hi"}\n'
        '{"role": "assistant", "text": "hello"}\n',
        encoding="utf-8")
    result = import_file(path)
    assert result.source == "jsonl" and result.messages == 2
    with pytest.raises(ValueError):
        import_file(tmp_path / "chat.xyz")
    merged = merge_imports([result, result])
    assert len(merged) == 2
    assert set(sources.SOURCES) == {
        "whatsapp", "discord", "jsonl", "csv"}
