"""Tests for personal lists (specs 4–5).

Rules under test:
- Reply-to save: a track goes into the replying user's list;
  lists are PER USER — saving from a group chat never mixes
  into anyone else's list, and one user's list never shows
  another's tracks.
- A saved entry carries the full track identity (artist + title
  + source + match evidence + preview URL), so a saved repost
  still resolves later.
- Remove by reply (track identity) and by number.
- Preview before saving: a source preview URL wins; otherwise
  the first seconds of the audio clip; nothing lands unheard
  when a preview exists.
- Shuffle is a real shuffle: no repeats until the list is
  exhausted, and a fresh deck skips what the "heard it" memory
  says just played.
- The track-message registry resolves a reply to the track the
  bot sent (and misses cleanly for unknown messages).
"""

import random
import wave

import pytest

from nomorals.music.mylist import (
    PersonalListStore,
    ShuffleDeck,
    TrackMessageRegistry,
    format_mylist,
    preview_for,
)
from nomorals.music.track import Track


def _track(title, artist, **kw):
    return Track(title=title, artist=artist, **kw)


# ── per-user lists ──────────────────────────────────────────────────

def test_save_is_per_user_not_per_group(tmp_path):
    store = PersonalListStore(tmp_path / "lists.json")
    entry, added = store.add(
        "user:alice", _track("Lose My Mind", "TI Blaze",
                             source="youtube"),
        evidence={"score": 0.9, "uploader": "randomdude"},
        origin_chat="group:1")
    assert added is True
    assert store.count("user:alice") == 1
    assert store.count("user:bob") == 0
    assert store.list("user:bob") == []
    store.add("user:bob", _track("Other Song", "Someone Else"))
    assert store.count("user:alice") == 1
    assert store.count("user:bob") == 1
    assert store.list("user:alice")[0]["track"]["title"] == "Lose My Mind"


def test_group_list_is_separate_from_personal(tmp_path):
    store = PersonalListStore(tmp_path / "lists.json")
    store.add("group:99", _track("Group Song", "DJ Shared"))
    assert store.count("user:alice") == 0
    assert store.count("group:99") == 1


def test_duplicate_save_does_not_duplicate(tmp_path):
    store = PersonalListStore(tmp_path / "lists.json")
    _, added1 = store.add("user:a", _track("Song", "Artist"))
    _, added2 = store.add("user:a", _track("Song", "Artist"))
    assert added1 is True and added2 is False
    assert store.count("user:a") == 1


def test_saved_entry_carries_full_identity(tmp_path):
    store = PersonalListStore(tmp_path / "lists.json")
    track = _track("Lose My Mind", "TI Blaze", source="youtube",
                   source_id="abc123",
                   url="https://www.youtube.com/watch?v=abc123",
                   preview_url="https://preview/x.mp3",
                   duration_s=150.0)
    entry, _ = store.add(
        "user:a", track,
        evidence={"score": 0.9, "uploader": "randomdude",
                  "match_source": "youtube"},
        origin_chat="group:1")
    saved = entry["track"]
    assert saved["title"] == "Lose My Mind"
    assert saved["artist"] == "TI Blaze"
    assert saved["source"] == "youtube"
    assert saved["source_id"] == "abc123"
    assert saved["url"] == "https://www.youtube.com/watch?v=abc123"
    assert saved["preview_url"] == "https://preview/x.mp3"
    assert entry["evidence"]["uploader"] == "randomdude"
    assert entry["origin_chat"] == "group:1"
    # Reloaded from disk, the identity survives.
    again = PersonalListStore(tmp_path / "lists.json")
    assert again.list("user:a")[0]["track"]["url"] == saved["url"]


def test_remove_by_track_and_by_number(tmp_path):
    store = PersonalListStore(tmp_path / "lists.json")
    store.add("user:a", _track("One", "A"))
    store.add("user:a", _track("Two", "B"))
    store.add("user:a", _track("Three", "C"))
    assert store.remove_by_track("user:a", _track("Two", "B")) is True
    assert [e["track"]["title"] for e in store.list("user:a")] == [
        "One", "Three"]
    assert store.remove("user:a", index=1) is True
    assert [e["track"]["title"] for e in store.list("user:a")] == [
        "Three"]
    assert store.remove("user:a", index=9) is False
    assert store.remove_by_track("user:a", _track("Nope", "Z")) is False


def test_format_mylist_numbers_rows(tmp_path):
    store = PersonalListStore(tmp_path / "lists.json")
    store.add("user:a", _track("One", "A", duration_s=61.0))
    store.add("user:a", _track("Two", "B"))
    text = format_mylist(store.list("user:a"))
    assert text.startswith("🎵 your list (2 tracks):")
    assert "1. One — A (1:01)" in text
    assert "2. Two — B" in text
    assert format_mylist([]).startswith("your list is empty")


# ── shuffle ─────────────────────────────────────────────────────────

def _entries(n):
    return [{"track": _track(f"Song {i}", f"Artist {i}").to_dict()}
            for i in range(n)]


def test_shuffle_no_repeats_until_exhausted(tmp_path):
    deck = ShuffleDeck(tmp_path / "deck.json")
    entries = _entries(5)
    seen = []
    for _ in range(5):
        nxt = deck.next_track("user:a", entries,
                              rng=random.Random(7))
        assert nxt is not None
        seen.append(nxt["track"]["title"])
    assert sorted(seen) == [f"Song {i}" for i in range(5)]
    assert len(set(seen)) == 5
    # The deck is spent: the next call reshuffles and plays again.
    assert deck.remaining("user:a") == 0
    assert deck.next_track("user:a", entries,
                           rng=random.Random(7)) is not None


def test_shuffle_deck_survives_reload(tmp_path):
    path = tmp_path / "deck.json"
    entries = _entries(4)
    ShuffleDeck(path).next_track("user:a", entries,
                                 rng=random.Random(7))
    assert ShuffleDeck(path).remaining("user:a") == 3


def test_shuffle_fresh_deck_skips_just_heard(tmp_path):
    deck = ShuffleDeck(tmp_path / "deck.json")
    entries = _entries(5)
    heard = ["artist 0 :: song 0", "artist 1 :: song 1",
             "artist 2 :: song 2", "artist 3 :: song 3"]
    first = deck.next_track("user:a", entries, heard_keys=heard,
                            rng=random.Random(7))
    assert first is not None
    assert first["track"]["title"] == "Song 4"


def test_shuffle_empty_list_returns_none(tmp_path):
    deck = ShuffleDeck(tmp_path / "deck.json")
    assert deck.next_track("user:a", []) is None


# ── preview ─────────────────────────────────────────────────────────

def test_preview_url_wins_without_download():
    res = preview_for(_track("Song", "Artist",
                             preview_url="https://cdn/preview.mp3"))
    assert res["ok"] is True
    assert res["kind"] == "preview_url"
    assert res["url"] == "https://cdn/preview.mp3"


def test_preview_without_source_or_file_is_honest():
    res = preview_for(_track("Song", "Artist"))
    assert res["ok"] is False
    assert "no preview" in res["reason"]


def _make_wav(path):
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(8000)
        wf.writeframes(b"\x00\x00" * 8000 * 5)  # 5 seconds of silence


def test_preview_clip_from_downloaded_file(tmp_path):
    src = tmp_path / "song.wav"
    _make_wav(src)
    res = preview_for(_track("Song", "Artist", path=str(src)))
    assert res["ok"] is True
    assert res["kind"] == "clip"
    assert res["path"]  # a clip path, or the full file when no ffmpeg


# ── track-message registry (reply-to) ───────────────────────────────

def test_reply_resolves_the_track_the_bot_sent():
    TrackMessageRegistry.register(
        "chat:1", "m42",
        _track("Lose My Mind", "TI Blaze", source="youtube"))
    found = TrackMessageRegistry.lookup("chat:1", "m42")
    assert found is not None
    assert found["title"] == "Lose My Mind"
    assert found["artist"] == "TI Blaze"
    assert found["source"] == "youtube"


def test_reply_misses_cleanly_for_unknown_messages():
    assert TrackMessageRegistry.lookup("chat:1", "nope") is None
    assert TrackMessageRegistry.lookup("chat:other", "m42") is None
    assert TrackMessageRegistry.lookup("", "") is None


def test_reply_registry_expires():
    TrackMessageRegistry.register("chat:9", "m1",
                                  _track("Song", "A"), ttl=0)
    assert TrackMessageRegistry.lookup("chat:9", "m1") is None
