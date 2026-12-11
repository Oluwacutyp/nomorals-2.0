"""Tests for the wired music sources (nomorals.music.sources).

Every source is exercised against a stub transport — no network,
no accounts: the media-chain adapter maps real
``SourceCandidate`` rows, each new keyless source parses a canned
API payload, the gated ones refuse honestly when unconfigured,
and a dead transport degrades to [] instead of raising.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nomorals.media.sources import SourceCandidate  # noqa: E402
from nomorals.music import search as search_mod  # noqa: E402
from nomorals.music import sources as src_mod  # noqa: E402
from nomorals.music.track import Track  # noqa: E402


# ── helpers ──────────────────────────────────────────────────────────

class _FakeMediaSource:
    """Stand-in for a media.sources class: .search returns rows."""

    name = "mp3pm"

    def __init__(self, rows):
        self._rows = rows

    def search(self, query, limit=8):
        return list(self._rows[:limit])


def _fake_json(payload):
    def fetch(url):
        return payload
    return fetch


def _fake_text(pages):
    def fetch(url):
        return pages.get(url, "")
    return fetch


def _raising_fetch(url):
    raise RuntimeError("network down")


# ── media-chain adapter ──────────────────────────────────────────────

def test_media_adapter_maps_full_preview_metadata_page():
    rows = [
        SourceCandidate(source="mp3pm", title="Song A", artist="X",
                        url="https://mp3.pm/song/1",
                        direct_url="https://cdn.mp3.pm/a.mp3",
                        duration=200.0, downloadable=True),
        SourceCandidate(source="itunes", title="Song B", artist="Y",
                        url="https://itunes.apple.com/x",
                        direct_url="https://audio.itunes.com/preview.mp3",
                        duration=30.0, downloadable=True,
                        extra={"preview_only": True}),
        SourceCandidate(source="boomplay", title="Song C", artist="Z",
                        url="https://boomplay.com/songs/1",
                        duration=180.0, downloadable=False),
        SourceCandidate(source="bandcamp", title="Song D", artist="W",
                        url="https://w.bandcamp.com/track/d",
                        duration=0.0, downloadable=True),
    ]
    fn = src_mod.media_source_fn(_FakeMediaSource(rows))
    tracks = fn("song", 10)
    assert [t.source for t in tracks] == \
        ["mp3pm", "itunes", "boomplay", "bandcamp"]
    assert tracks[0].extra["asset_class"] == "full"
    assert tracks[0].extra["direct_url"] == "https://cdn.mp3.pm/a.mp3"
    assert tracks[1].extra["asset_class"] == "preview"
    assert tracks[1].preview_url == "https://audio.itunes.com/preview.mp3"
    assert tracks[2].extra["asset_class"] == "metadata"
    assert tracks[3].extra["asset_class"] == "page"
    assert tracks[3].url == "https://w.bandcamp.com/track/d"


def test_media_adapter_dead_source_returns_empty():
    class _Dead:
        name = "mp3pm"

        def search(self, query, limit=8):
            raise RuntimeError("boom")

    assert src_mod.media_source_fn(_Dead())("x", 5) == []


def test_media_source_names_cover_main_chain():
    # Every class in main's MUSIC_SEARCH_SOURCES chain that has a
    # media.sources implementation is adapted — none silently dropped.
    classes = src_mod._media_source_classes()
    for name in ("mp3pm", "mp3juice", "netnaija", "notjustok",
                 "tooxclusive", "loadedhitz", "mdundo", "audiomack",
                 "bandcamp", "archiveorg", "jamendo", "fma",
                 "jiosaavn", "boomplay", "itunes", "deezer",
                 "musicbrainz", "openverse", "wikimedia"):
        assert name in classes, name
        assert name in src_mod.MEDIA_SOURCES, name
    # ... and each one constructs with no arguments.
    for name, cls in classes.items():
        cls()


# ── new keyless sources (stub transports) ─────────────────────────────

CCMIXTER_ROWS = [
    {"upload_id": 71567, "upload_name": "Weather Station",
     "user_name": "Javolenus"},
    {"upload_id": 71568, "upload_name": "Night Drive",
     "user_name": "Javolenus"},
]
CCMIXTER_PAGE = ('<a href="https://ccmixter.org/content/Javolenus/'
                 'Javolenus_-_Weather_Station_1.mp3">mp3</a>')


def test_ccmixter_search_resolves_direct_mp3():
    tracks = src_mod.ccmixter_search(
        "weather station", 5,
        fetch_json=_fake_json(CCMIXTER_ROWS),
        fetch_text=_fake_text(
            {"https://ccmixter.org/files/Javolenus/71567": CCMIXTER_PAGE,
             "https://ccmixter.org/files/Javolenus/71568": ""}))
    assert len(tracks) == 2
    assert tracks[0].title == "Weather Station"
    assert tracks[0].artist == "Javolenus"
    assert tracks[0].extra["asset_class"] == "full"
    assert tracks[0].extra["direct_url"] == \
        "https://ccmixter.org/content/Javolenus/Javolenus_-_Weather_Station_1.mp3"
    # Second row's page had no media link: still identified, page only.
    assert tracks[1].extra["asset_class"] == "page"
    assert tracks[1].url == "https://ccmixter.org/files/Javolenus/71568"


def test_ccmixter_dead_transport_returns_empty():
    assert src_mod.ccmixter_search("x", 5, fetch_json=_raising_fetch,
                                   fetch_text=_raising_fetch) == []


IMSLP_PAYLOAD = {"query": {"search": [
    {"title": "Brandenburg Concerto No.3 in G major, BWV 1048 "
              "(Bach, Johann Sebastian)"},
    {"title": "Goldberg Variations, BWV 988 (Bach, Johann Sebastian)"},
]}}
IMSLP_PAGE = ('<a href="https:\\/\\/ks15.imslp.org\\/files\\/imglnks'
              '\\/usimg\\/1\\/17\\/IMSLP83286-PMLP82079-5Bach3.mp3">mp3</a>')


def test_imslp_search_splits_composer_and_resolves_mp3():
    tracks = src_mod.imslp_search(
        "brandenburg", 5,
        fetch_json=_fake_json(IMSLP_PAYLOAD),
        fetch_text=_fake_text(
            {"https://imslp.org/wiki/Brandenburg%20Concerto%20No.3%20"
             "in%20G%20major%2C%20BWV%201048%20%28Bach%2C%20Johann%20"
             "Sebastian%29": IMSLP_PAGE}))
    assert tracks[0].title == "Brandenburg Concerto No.3 in G major, BWV 1048"
    assert tracks[0].artist == "Bach, Johann Sebastian"
    assert tracks[0].extra["asset_class"] == "full"
    assert tracks[0].extra["direct_url"] == \
        "https://ks15.imslp.org/files/imglnks/usimg/1/17/IMSLP83286-PMLP82079-5Bach3.mp3"
    assert tracks[0].extra["licence"] == "Public domain"


def test_imslp_dead_transport_returns_empty():
    assert src_mod.imslp_search("x", 5, fetch_json=_raising_fetch,
                                fetch_text=_raising_fetch) == []


AUDIODB_PAYLOAD = {"track": [
    {"idTrack": "32724184", "strTrack": "Yellow",
     "strArtist": "Coldplay", "strAlbum": "Parachutes",
     "intDuration": "269240", "strGenre": "Pop-Rock",
     "strTrackThumb": "https://example.com/yellow.jpg"},
]}


def test_theaudiodb_search_is_metadata_only():
    tracks = src_mod.theaudiodb_search(
        "Coldplay - Yellow", 5, fetch_json=_fake_json(AUDIODB_PAYLOAD))
    assert len(tracks) == 1
    t = tracks[0]
    assert (t.title, t.artist, t.album) == ("Yellow", "Coldplay",
                                            "Parachutes")
    assert t.duration_s == pytest.approx(269.24)
    assert t.extra["asset_class"] == "metadata"
    assert t.url == "" and t.extra["direct_url"] == ""


def test_theaudiodb_dead_transport_returns_empty():
    assert src_mod.theaudiodb_search("x", 5,
                                     fetch_json=_raising_fetch) == []


AUDIUS_PAYLOAD = {"data": [
    {"id": "mWB22", "title": "Ambient Snow", "duration": 509,
     "genre": "Experimental", "permalink": "/blopin/ambient-snow",
     "is_streamable": True,
     "user": {"handle": "blopin"},
     "artwork": {"150x150": "https://example.com/art.jpg"}},
    {"id": "mWB23", "title": "Locked Track", "duration": 100,
     "genre": "Pop", "permalink": "/someone/locked",
     "is_streamable": False, "user": {"handle": "someone"},
     "artwork": {}},
]}


def test_audius_search_resolves_stream_url():
    tracks = src_mod.audius_search("ambient", 5,
                                   fetch_json=_fake_json(AUDIUS_PAYLOAD))
    assert len(tracks) == 2
    assert tracks[0].title == "Ambient Snow"
    assert tracks[0].artist == "blopin"
    assert tracks[0].url == "https://audius.co/blopin/ambient-snow"
    assert tracks[0].extra["asset_class"] == "full"
    assert tracks[0].extra["direct_url"] == \
        ("https://discoveryprovider.audius.co/v1/tracks/mWB22/stream"
         "?app_name=nomorals")
    assert tracks[0].art_url == "https://example.com/art.jpg"
    # Not streamable: identified, no direct audio.
    assert tracks[1].extra["asset_class"] == "page"
    assert tracks[1].extra["direct_url"] == ""


def test_audius_dead_transport_returns_empty():
    assert src_mod.audius_search("x", 5,
                                 fetch_json=_raising_fetch) == []


MIXCLOUD_PAYLOAD = {"data": [
    {"name": "Positively ambient",
     "url": "https://www.mixcloud.com/lowlight/positively-ambient/",
     "audio_length": 3600, "user": {"name": "lowlight"}},
]}


def test_mixcloud_search_returns_cloudcast_page():
    tracks = src_mod.mixcloud_search("ambient", 5,
                                     fetch_json=_fake_json(MIXCLOUD_PAYLOAD))
    assert len(tracks) == 1
    t = tracks[0]
    assert t.title == "Positively ambient" and t.artist == "lowlight"
    assert t.duration_s == 3600
    assert t.extra["asset_class"] == "page"
    assert t.url.startswith("https://www.mixcloud.com/")


class _FakeRadioClient:
    def search(self, name, *, limit=20):
        from nomorals.music_sources.radio import Station
        return [Station(name="Cool FM", city="Lagos",
                        country="Nigeria", lat=6.45, lon=3.39,
                        stream_url="https://example.com/cool.mp3",
                        genres=["afrobeats"])]


def test_radio_browser_search_returns_station_tracks():
    tracks = src_mod.radio_browser_search("cool", 5,
                                          client=_FakeRadioClient())
    assert len(tracks) == 1
    t = tracks[0]
    assert t.source == "radio-browser"
    assert t.title == "Cool FM"
    assert t.url == "https://example.com/cool.mp3"
    assert t.extra["direct_url"] == "https://example.com/cool.mp3"


# ── gated sources ────────────────────────────────────────────────────

FREESOUND_PAYLOAD = {"results": [
    {"id": 123, "name": "Rain loop", "username": "freesounder",
     "duration": 60.0, "url": "https://freesound.org/s/123/",
     "previews": {"preview-hq-mp3": "https://cdn.freesound.org/pre.mp3"}},
]}


def test_freesound_unconfigured_returns_empty(monkeypatch):
    monkeypatch.delenv("NM_FREESOUND_TOKEN", raising=False)
    assert src_mod.freesound_search("rain", 5,
                                    fetch_json=_fake_json(
                                        FREESOUND_PAYLOAD)) == []


def test_freesound_configured_returns_previews():
    tracks = src_mod.freesound_search(
        "rain", 5, fetch_json=_fake_json(FREESOUND_PAYLOAD),
        token="test-token")
    assert len(tracks) == 1
    assert tracks[0].extra["asset_class"] == "preview"
    assert tracks[0].preview_url == "https://cdn.freesound.org/pre.mp3"


def test_lastfm_unconfigured_returns_empty(monkeypatch):
    monkeypatch.delenv("NM_LASTFM_API_KEY", raising=False)
    assert src_mod.lastfm_search("hello", 5,
                                 fetch_json=_fake_json({})) == []


def test_lastfm_configured_returns_metadata():
    payload = {"results": {"trackmatches": {"track": [
        {"name": "Hello", "artist": "Adele",
         "url": "https://www.last.fm/music/Adele/_/Hello",
         "image": [{"#text": ""}, {"#text": "https://ex.com/a.jpg"}]},
    ]}}}
    tracks = src_mod.lastfm_search("hello", 5,
                                   fetch_json=_fake_json(payload),
                                   api_key="test-key")
    assert len(tracks) == 1
    assert (tracks[0].title, tracks[0].artist) == ("Hello", "Adele")
    assert tracks[0].extra["asset_class"] == "metadata"
    assert tracks[0].art_url == "https://ex.com/a.jpg"


def test_discogs_unconfigured_returns_empty(monkeypatch):
    monkeypatch.delenv("NM_DISCOGS_TOKEN", raising=False)
    assert src_mod.discogs_search("hello", 5,
                                  fetch_json=_fake_json({})) == []


def test_discogs_configured_returns_metadata():
    payload = {"results": [
        {"title": "Adele - 25", "year": "2015",
         "genre": ["Pop"], "uri": "/release/123-Adele-25",
         "cover_image": "https://ex.com/c.jpg"},
    ]}
    tracks = src_mod.discogs_search("adele 25", 5,
                                    fetch_json=_fake_json(payload),
                                    token="test-token")
    assert len(tracks) == 1
    assert (tracks[0].title, tracks[0].artist) == ("25", "Adele")
    assert tracks[0].extra["asset_class"] == "metadata"
    assert tracks[0].url == "https://www.discogs.com/release/123-Adele-25"


# ── registry + unified search ────────────────────────────────────────

def test_external_sources_registers_keyless_and_omits_gated(monkeypatch):
    for var in ("NM_FREESOUND_TOKEN", "NM_LASTFM_API_KEY",
                "NM_DISCOGS_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    sources = src_mod.external_sources()
    for name in list(src_mod.MEDIA_SOURCES) + list(src_mod.NEW_SOURCES):
        assert name in sources, name
    for name in ("freesound", "lastfm", "discogs"):
        assert name not in sources
    # Gated stores are never registered — no public search API.
    for name in src_mod.GATED_STORES:
        assert name not in sources


def test_external_sources_registers_gated_when_configured(monkeypatch):
    monkeypatch.setenv("NM_FREESOUND_TOKEN", "tok")
    monkeypatch.setenv("NM_LASTFM_API_KEY", "key")
    monkeypatch.setenv("NM_DISCOGS_TOKEN", "tok")
    sources = src_mod.external_sources()
    for name in ("freesound", "lastfm", "discogs"):
        assert name in sources


def test_source_status_names_everything_honestly(monkeypatch):
    monkeypatch.delenv("NM_JAMENDO_CLIENT_ID", raising=False)
    rows = {r["id"]: r for r in src_mod.source_status()}
    assert rows["mp3pm"]["wired"] is True
    assert rows["mp3pm"]["configured"] is True
    assert rows["jamendo"]["configured"] is False
    assert "NM_JAMENDO_CLIENT_ID" in rows["jamendo"]["detail"]
    assert rows["qobuz"]["wired"] is False
    assert rows["freesound"]["configured"] is False
    assert len(rows) == (len(src_mod.MEDIA_SOURCES)
                         + len(src_mod.NEW_SOURCES)
                         + len(src_mod.GATED_API_SOURCES)
                         + len(src_mod.GATED_STORES))


def test_unified_search_fan_out_includes_external_sources():
    def mp3pm(q, n):
        return [Track(title="Song", artist="X", source="mp3pm",
                      url="https://mp3.pm/song/1")]

    def ccmixter(q, n):
        return [Track(title="Song", artist="X", source="ccmixter",
                      url="https://ccmixter.org/files/x/1")]

    def dead(q, n):
        raise RuntimeError("down")

    res = search_mod.UnifiedSearch(
        {"mp3pm": mp3pm, "ccmixter": ccmixter,
         "audius": dead}).search("song")
    # Same song found twice dedupes to one track; the dead source
    # is named, not fatal.
    assert len(res.tracks) == 1
    assert res.tracks[0].source == "mp3pm"  # priority wins
    assert res.tracks[0].extra.get("also_on") == ["ccmixter"]
    assert "audius" in res.errors


def test_default_sources_include_external(monkeypatch):
    for var in ("NM_FREESOUND_TOKEN", "NM_LASTFM_API_KEY",
                "NM_DISCOGS_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    sources = search_mod.default_sources(None)
    for name in ("mp3pm", "ccmixter", "imslp", "audius",
                 "theaudiodb", "mixcloud", "radio-browser"):
        assert name in sources, name
    assert "spotify" in sources and "youtube" in sources
