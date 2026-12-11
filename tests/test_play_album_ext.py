"""Tests for the /play L extensions (specs 6–7, audit gaps).

Rules under test:
- More album sources: MusicBrainz and TheAudioDB merge in
  (keyless); Discogs stays gated on its token and is never called
  without one.  Track lists resolve per source.
- In-order is the default; shuffle is an option.
- prefer_full=False lets singles/EPs join the pick pool.
- The last-picked memory persists to disk: a second AlbumMemory
  on the same path still excludes the album, so a restart does
  not repeat it.
- list_albums returns the merged list, unpicked.
- Whole-album variants: every track renders in the variant, the
  cache reuses a render on the second request, and the original
  files are untouched.
"""

import hashlib
import json
import random
import wave
from pathlib import Path

import pytest

from nomorals.media.play_album import (
    Album,
    AlbumMemory,
    album_tracks,
    find_album_for_artist,
    format_album_summary,
    list_albums,
    pick_random_album,
    search_albums,
)
from nomorals.music.variants import render_album

MB_GROUPS = {
    "release-groups": [
        {"id": "mb-1", "title": "Afro Nights", "primary-type": "Album",
         "artist-credit": [{"artist": {"name": "Test Artist"}}],
         "count": 9},
        {"id": "mb-2", "title": "One Song - Single",
         "primary-type": "Single",
         "artist-credit": [{"artist": {"name": "Test Artist"}}],
         "count": 1},
        {"id": "mb-3", "title": "Other Band Album",
         "primary-type": "Album",
         "artist-credit": [{"artist": {"name": "Other Band"}}],
         "count": 8},
    ],
}

MB_GROUP = {"releases": [{"id": "mb-rel-1"}]}

MB_RELEASE = {
    "media": [{"tracks": [
        {"position": "2", "title": "Second",
         "recording": {"title": "Second"}},
        {"position": "1", "title": "First",
         "recording": {"title": "First"}},
    ]}],
}

TADB_ALBUMS = {
    "album": [
        {"idAlbum": "tadb-1", "strAlbum": "Lagos Nights",
         "strArtist": "Test Artist", "intTracks": "11"},
        {"idAlbum": "tadb-2", "strAlbum": "Wrong Artist Album",
         "strArtist": "Someone Else", "intTracks": "5"},
    ],
}

TADB_TRACKS = {
    "track": [
        {"strTrack": "T One", "intTrackNumber": "1"},
        {"strTrack": "T Two", "intTrackNumber": "2"},
    ],
}

DISCOGS_SEARCH = {
    "results": [
        {"id": 777, "title": "Test Artist - Vinyl Days",
         "type": "release"},
        {"id": 778, "title": "Other Band - Not This",
         "type": "release"},
    ],
}

DISCOGS_RELEASE = {
    "tracklist": [
        {"position": "A1", "title": "D One", "type_": "track"},
        {"position": "A2", "title": "D Two", "type_": "track"},
        {"position": "", "title": "Side B", "type_": "heading"},
        {"position": "B1", "title": "D Three", "type_": "track"},
    ],
}

ITUNES_ALBUMS = {
    "resultCount": 2,
    "results": [
        {"wrapperType": "collection", "collectionType": "Album",
         "collectionId": 11, "collectionName": "Alpha",
         "artistName": "Test Artist", "trackCount": 10},
        {"wrapperType": "collection", "collectionType": "Album",
         "collectionId": 33, "collectionName": "Gamma",
         "artistName": "Test Artist", "trackCount": 12},
    ],
}

ITUNES_TRACKS = {
    "resultCount": 3,
    "results": [
        {"wrapperType": "track", "trackId": 1,
         "trackName": "First Song", "trackNumber": 1},
        {"wrapperType": "track", "trackId": 2,
         "trackName": "Second Song", "trackNumber": 2},
    ],
}


def _fetcher(*, mb_groups=MB_GROUPS, tadb_albums=TADB_ALBUMS,
             discogs_search=DISCOGS_SEARCH,
             itunes_albums=ITUNES_ALBUMS,
             itunes_tracks=ITUNES_TRACKS):
    """Serves canned payloads by URL; anything else → empty JSON."""
    calls: list[str] = []

    def fetch(url: str) -> str:
        calls.append(url)
        if "musicbrainz.org/ws/2/release-group/?query=" in url:
            return json.dumps(mb_groups)
        if "musicbrainz.org/ws/2/release-group/mb-1" in url:
            return json.dumps(MB_GROUP)
        if "musicbrainz.org/ws/2/release/mb-rel-1" in url:
            return json.dumps(MB_RELEASE)
        if "theaudiodb.com" in url and "searchalbum.php" in url:
            return json.dumps(tadb_albums)
        if "theaudiodb.com" in url and "track.php" in url:
            return json.dumps(TADB_TRACKS)
        if "api.discogs.com/database/search" in url:
            return json.dumps(discogs_search)
        if "api.discogs.com/releases/777" in url:
            return json.dumps(DISCOGS_RELEASE)
        if "itunes.apple.com/search" in url:
            return json.dumps(itunes_albums)
        if "itunes.apple.com/lookup" in url:
            return json.dumps(itunes_tracks)
        return "{}"

    fetch.calls = calls  # type: ignore[attr-defined]
    return fetch


def _failing(url: str) -> str:
    raise ConnectionError("network down")


# ── new sources ─────────────────────────────────────────────────────

def test_musicbrainz_search_parses_and_filters():
    albums = search_albums("Test Artist",
                           fetcher=_fetcher(itunes_albums={
                               "resultCount": 0, "results": []},
                               tadb_albums={"album": []}))
    titles = [(a.title, a.source, a.kind) for a in albums]
    assert ("Afro Nights", "musicbrainz", "album") in titles
    assert ("One Song - Single", "musicbrainz", "single") in titles
    assert not any(a.title == "Other Band Album" for a in albums)


def test_theaudiodb_search_parses_and_filters():
    albums = search_albums("Test Artist",
                           fetcher=_fetcher(
                               itunes_albums={"resultCount": 0,
                                              "results": []},
                               mb_groups={"release-groups": []}))
    assert [(a.title, a.source) for a in albums] == [
        ("Lagos Nights", "theaudiodb")]


def test_sources_merge_and_dedupe():
    albums = search_albums("Test Artist", fetcher=_fetcher())
    titles = [a.title for a in albums]
    assert titles == ["Alpha", "Gamma", "Afro Nights", "Lagos Nights",
                      "One Song - Single"]
    assert len(set(titles)) == len(titles)


def test_discogs_gated_without_token():
    fetch = _fetcher()
    search_albums("Test Artist", fetcher=fetch)
    assert not any("discogs.com" in u for u in fetch.calls)


def test_discogs_merges_with_token(monkeypatch):
    monkeypatch.setenv("NM_DISCOGS_TOKEN", "tok123")
    albums = search_albums("Test Artist", fetcher=_fetcher())
    assert any(a.title == "Vinyl Days" and a.source == "discogs"
               for a in albums)


def test_musicbrainz_tracklist_orders():
    album = Album(title="Afro Nights", artist="Test Artist",
                  source="musicbrainz", source_id="mb-1")
    tracks = album_tracks(album, fetcher=_fetcher())
    assert [t.title for t in tracks] == ["First", "Second"]
    assert [t.number for t in tracks] == [1, 2]


def test_theaudiodb_tracklist_orders():
    album = Album(title="Lagos Nights", artist="Test Artist",
                  source="theaudiodb", source_id="tadb-1")
    tracks = album_tracks(album, fetcher=_fetcher())
    assert [t.title for t in tracks] == ["T One", "T Two"]


def test_discogs_tracklist_skips_headings():
    album = Album(title="Vinyl Days", artist="Test Artist",
                  source="discogs", source_id="777")
    tracks = album_tracks(album, fetcher=_fetcher())
    assert [t.title for t in tracks] == ["D One", "D Two", "D Three"]


# ── pick: order, prefer-full, persisted memory ──────────────────────

def test_find_album_default_is_in_order(tmp_path):
    memory = AlbumMemory(tmp_path / "last.json")
    result = find_album_for_artist(
        "Test Artist", fetcher=_fetcher(), rng=random.Random(1),
        memory=memory)
    assert result.error == ""
    assert result.album is not None
    assert [t.title for t in result.tracks] == [
        "First Song", "Second Song"]


def test_find_album_shuffled_keeps_every_track(tmp_path):
    memory = AlbumMemory(tmp_path / "last.json")
    result = find_album_for_artist(
        "Test Artist", fetcher=_fetcher(), rng=random.Random(1),
        memory=memory, order="shuffled")
    assert result.error == ""
    assert sorted(t.title for t in result.tracks) == [
        "First Song", "Second Song"]


def test_prefer_full_false_lets_singles_win(tmp_path):
    albums = [Album(title="Full", artist="A", source="itunes",
                    source_id="1", kind="album"),
              Album(title="S1 - Single", artist="A", source="itunes",
                    source_id="2", kind="single"),
              Album(title="S2 - Single", artist="A", source="itunes",
                    source_id="3", kind="single")]
    singles_won = 0
    for seed in range(30):
        picked = pick_random_album(albums, rng=random.Random(seed),
                                   prefer_full=False)
        if picked is not None and picked.kind == "single":
            singles_won += 1
    assert singles_won > 0
    # …and prefer_full (the default) never picks a single here.
    for seed in range(30):
        picked = pick_random_album(albums, rng=random.Random(seed))
        assert picked is not None and picked.kind == "album"


def test_last_picked_memory_persists_across_restarts(tmp_path):
    path = tmp_path / "last.json"
    fetch = _fetcher()
    first = find_album_for_artist(
        "Test Artist", fetcher=fetch, rng=random.Random(1),
        memory=AlbumMemory(path))
    assert first.album is not None
    # A brand-new memory object on the same file still knows.
    second = find_album_for_artist(
        "Test Artist", fetcher=fetch, rng=random.Random(1),
        memory=AlbumMemory(path))
    assert second.album is not None
    assert second.album.title != first.album.title
    # …and a third call can come back around (pool exhausted).
    third = find_album_for_artist(
        "Test Artist", fetcher=fetch, rng=random.Random(1),
        memory=AlbumMemory(path))
    assert third.album is not None


def test_last_picked_memory_is_per_chat(tmp_path):
    path = tmp_path / "last.json"
    mem = AlbumMemory(path)
    album = Album(title="Alpha", artist="Test Artist")
    mem.record("Test Artist", album, chat_key="chat:1")
    assert mem.last("Test Artist", chat_key="chat:1") is not None
    # Another chat does not see chat:1's pick — and a caller with
    # no chat does not see a chat-keyed pick either.
    assert mem.last("Test Artist", chat_key="chat:2") is None
    assert mem.last("Test Artist") is None
    # …but a pick recorded with no chat IS the fallback for a chat
    # caller that has no pick of its own.
    mem.record("Test Artist", album)
    assert mem.last("Test Artist", chat_key="chat:2") is not None


def test_list_albums_returns_merged_list_unpicked():
    albums = list_albums("Test Artist", fetcher=_fetcher())
    assert [a.title for a in albums] == [
        "Alpha", "Gamma", "Afro Nights", "Lagos Nights",
        "One Song - Single"]


def test_summary_names_order_and_variant():
    album = Album(title="Alpha", artist="Test Artist")
    text = format_album_summary(album, ["A", "B"], [])
    assert "in album order" in text
    text = format_album_summary(album, ["A", "B"], [],
                                order="shuffled", variant="reverb")
    assert "shuffled" in text
    assert "(reverb version)" in text


# ── whole-album variants ────────────────────────────────────────────

def _make_wav(path, *, seconds=1):
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(8000)
        wf.writeframes(b"\x10\x00" * 8000 * seconds)


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def test_album_variant_renders_every_track_and_caches(tmp_path):
    srcs = []
    before = {}
    for i in range(3):
        p = tmp_path / f"track{i}.wav"
        _make_wav(p)
        srcs.append(str(p))
        before[str(p)] = _sha(p)
    first = render_album(srcs, "echo")
    assert len(first) == 3
    assert all(r["ok"] for r in first)
    assert all(r["variant"] == "echo" for r in first)
    assert all(r["cached"] is False for r in first)
    assert all(Path(r["output"]).is_file() for r in first)
    # Originals untouched.
    assert all(_sha(p) == before[p] for p in srcs)
    # Second request reuses the renders.
    second = render_album(srcs, "echo")
    assert all(r["cached"] is True for r in second)
    assert [r["output"] for r in second] == [
        r["output"] for r in first]


def test_album_variant_unknown_variant_is_honest(tmp_path):
    p = tmp_path / "track.wav"
    _make_wav(p)
    results = render_album([str(p)], "notavariant")
    assert len(results) == 1
    assert results[0]["ok"] is False
    assert "unknown version" in results[0]["reason"]
