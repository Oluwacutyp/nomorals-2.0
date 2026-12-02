"""T.I. Blaze "Lose My Mind" — the 2026-12-02 live defect.

``/play "Lose my mind By T. I BLAZE"`` returned 8 SoundCloud
results, not one T.I. Blaze, and the owner's pick then died on a
transient site_error the download guard refused to retry.  The fix:
- the sweep caps each source to 3 of the 8 slots (one source can
  no longer crowd the confident match out of the list);
- Audiomack searches for real (OAuth1-signed v1 API) and LoadedHitz
  searches its WordPress REST API for the direct MP3;
- a single transient download failure condemns a URL for 10
  minutes, not 6 hours (a repeat inside the window earns the
  full 6h);
- a pick falls through to the other list entries that are
  confidently the same track instead of dying on one dead link.

No live network here: the Audiomack / LoadedHitz responses are
the shapes the live APIs returned on 2026-12-02, replayed
through mocks.  The live run is prove.py in
~/workspace/music-tiblaze-verify/.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest import mock

import pytest

from nomorals.media import download_failures as df
from nomorals.media.picklist import is_confident_match, parse_title_artist
from nomorals.media.resolver import ResolvedAudio, SourceResolver
from nomorals.media.sources import (
    AudiomackSource,
    LoadedHitzSource,
    _split_dash_title,
)

QUERY = "Lose my mind By T. I BLAZE"
TITLE, ARTIST = "Lose my mind", "T. I BLAZE"


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    # The failure memory is durable per NM_HOME — never the real home.
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    df.clear_failures()
    yield
    df.clear_failures()


# ── parse + match ────────────────────────────────────────────────────

def test_parse_title_artist_tiblaze():
    assert parse_title_artist(QUERY) == (TITLE, ARTIST)


def test_confident_match_audiomack_and_youtube():
    # The two sources that hold the real track — candidate first,
    # query second (the matcher's calling convention).
    assert is_confident_match("Lose My Mind", "T.I BLAZE",
                              TITLE, ARTIST)
    assert is_confident_match("Lose My Mind", "T.I Blaze_Music",
                              TITLE, ARTIST)


def test_confident_match_rejects_the_soundcloud_list():
    # Every entry the owner was actually shown: same title, wrong
    # artist — none of them is the track he asked for.
    assert not is_confident_match("Lose My Mind", "I&T", TITLE, ARTIST)
    assert not is_confident_match("Lose My Mind", "Young Jeezy",
                                  TITLE, ARTIST)
    assert not is_confident_match("Lose My Mind", "machine girl",
                                  TITLE, ARTIST)
    assert not is_confident_match("Lose My Mind", "Vincent T.",
                                  TITLE, ARTIST)
    assert not is_confident_match("Lose My Mind", "T-Rock",
                                  TITLE, ARTIST)


# ── sweep: one source cannot fill the list ───────────────────────────

_ALL_MANY = ("_netnaija_search_many", "_notjustok_search_many",
             "_tooxclusive_search_many", "_loadedhitz_search_many",
             "_mp3pm_search_many", "_mp3juice_search_many",
             "_soundcloud_search_many", "_audiomack_search_many",
             "_bandcamp_search_many", "_youtube_search_many",
             "_youtube_music_search_many", "_mdundo_search_many",
             "_archiveorg_search_many", "_jamendo_search_many",
             "_fma_search_many", "_jiosaavn_search_many",
             "_musicbrainz_search_many", "_openverse_search_many",
             "_wikimedia_search_many", "_itunes_search_many",
             "_deezer_search_many")


def _cand(kind, url, title="Lose My Mind", artist="T.I BLAZE"):
    return ResolvedAudio(ok=True, path_or_url=url, title=title,
                         artist=artist, kind=kind,
                         source_name=f"{kind} search")


def _sweep(resolver, **overrides):
    """Run the detailed sweep with every source mocked to [] except
    the named overrides (an unmocked source runs live — never)."""
    patches = []
    try:
        for name in _ALL_MANY:
            patches.append(mock.patch.object(
                resolver, name,
                return_value=overrides.get(name, [])))
        for p in patches:
            p.start()
        return resolver.search_candidates_detailed(QUERY, limit=8)
    finally:
        for p in patches:
            p.stop()


def test_sweep_caps_one_source_to_three_slots():
    # The defect, replayed with stubs: SoundCloud returns a full
    # page of wrong songs, YouTube + Audiomack hold the real one.
    r = SourceResolver(SimpleNamespace(), soundcloud=None, spotify=None)
    cands, _attempts = _sweep(
        r,
        _soundcloud_search_many=[
            _cand("soundcloud",
                  f"https://soundcloud.com/wrong{i}/lose-my-mind",
                  artist=f"Wrong {i}") for i in range(8)],
        _youtube_search_many=[
            _cand("youtube",
                  "https://www.youtube.com/watch?v=vUA3yA1Jx8Y")],
        _audiomack_search_many=[
            _cand("audiomack",
                  "https://audiomack.com/ti-blaze/song/lose-my-mind-2919092")])
    kinds = [c.kind for c in cands]
    # No kind holds more than 3 of the 8 slots; the confident
    # match's sources both survive; chain order holds within a kind.
    assert kinds.count("soundcloud") == 3
    assert "youtube" in kinds and "audiomack" in kinds
    assert len(cands) == 5
    # Sweep order: audiomack runs before youtube.
    assert kinds.index("audiomack") < kinds.index("youtube")


def test_sweep_cap_keeps_per_source_copies():
    # The cap is per KIND, not per song: three copies of the same
    # track from three sources still survive for the fall-through.
    r = SourceResolver(SimpleNamespace(), soundcloud=None, spotify=None)
    cands, _attempts = _sweep(
        r,
        _soundcloud_search_many=[
            _cand("soundcloud",
                  "https://soundcloud.com/ti-blaze/lose-my-mind")],
        _youtube_search_many=[
            _cand("youtube",
                  "https://www.youtube.com/watch?v=vUA3yA1Jx8Y")],
        _loadedhitz_search_many=[
            _cand("loadedhitz",
                  "https://cdn.loadedhitz.com.ng/music/uploads/2025/11/"
                  "TI_BLAZE_-_Lose_My_Mind-loadedhitz.com.ng.mp3")])
    # Sweep order: loadedhitz runs before soundcloud, youtube last.
    assert [c.kind for c in cands] == ["loadedhitz", "soundcloud",
                                       "youtube"]


# ── Audiomack: real search ───────────────────────────────────────────

# The live v1/search payload for this query, 2026-12-02 (trimmed to
# the fields the parser reads; a second, unrelated song rides along
# and a non-song row proves the type filter).
_AUDIOMACK_JSON = {
    "results": [
        {"type": "song", "id": 77923352, "title": "Lose My Mind",
         "artist": "T.I BLAZE", "duration": "151",
         "url_slug": "lose-my-mind-2919092", "album": "El-Chapo",
         "uploader": {"url_slug": "ti-blaze"}},
        {"type": "song", "id": 1, "title": "Lose My Mind",
         "artist": "Somebody Else", "duration": "200",
         "url_slug": "lose-my-mind-1", "album": "",
         "uploader": {"url_slug": "somebody-else"}},
        {"type": "album", "id": 9, "title": "El-Chapo",
         "artist": "T.I BLAZE", "url_slug": "el-chapo"},
    ]
}


def test_audiomack_search_parses_live_shape(monkeypatch):
    src = AudiomackSource()
    monkeypatch.setattr(src, "_api_get",
                        lambda params: _AUDIOMACK_JSON)
    out = src.search("T.I. Blaze Lose My Mind", limit=8)
    assert len(out) == 2  # the album row is not a song
    first = out[0]
    assert first.title == "Lose My Mind"
    assert first.artist == "T.I BLAZE"
    assert first.url == ("https://audiomack.com/ti-blaze/song/"
                         "lose-my-mind-2919092")
    assert first.duration == 151.0
    assert first.extra.get("album") == "El-Chapo"


def test_audiomack_search_artist_slug_fallback(monkeypatch):
    # No uploader slug anywhere in the row: the artist name is
    # slugified instead of dropping the candidate.
    src = AudiomackSource()
    monkeypatch.setattr(src, "_api_get", lambda params: {
        "results": [{"type": "song", "id": 5, "title": "Lose My Mind",
                     "artist": "T.I BLAZE", "duration": "151",
                     "url_slug": "lose-my-mind-2919092"}]})
    out = src.search("T.I. Blaze Lose My Mind")
    assert len(out) == 1
    assert out[0].url == ("https://audiomack.com/t-i-blaze/song/"
                          "lose-my-mind-2919092")


def test_audiomack_search_failed_fetch_is_empty(monkeypatch):
    src = AudiomackSource()
    monkeypatch.setattr(src, "_api_get", lambda params: None)
    assert src.search("T.I. Blaze Lose My Mind") == []


def test_audiomack_search_collapses_spaced_initials(monkeypatch):
    # "T. I BLAZE" (as the owner typed it) ranks an edit + a
    # re-upload on Audiomack; "T.I BLAZE" ranks the official
    # upload first (verified live 2026-12-02).  The search
    # collapses spaced dotted initials before the call.
    seen: dict[str, str] = {}

    def _capture(params):
        seen.update(params)
        return {"results": []}

    src = AudiomackSource()
    monkeypatch.setattr(src, "_api_get", _capture)
    assert src.search("T. I BLAZE Lose my mind") == []
    assert seen["q"] == "T.I BLAZE Lose my mind"
    assert src.search("T.I. Blaze Lose My Mind") == []
    assert seen["q"] == "T.I. Blaze Lose My Mind"


def test_audiomack_oauth1_url_signs():
    url = AudiomackSource._oauth1_url(
        AudiomackSource._SEARCH_API, {"q": "T.I. Blaze Lose My Mind"})
    assert url.startswith(AudiomackSource._SEARCH_API + "?")
    assert "oauth_consumer_key=audiomack-web" in url
    assert "oauth_signature_method=HMAC-SHA1" in url
    assert "oauth_signature=" in url
    assert "q=T.I.%20Blaze%20Lose%20My%20Mind" in url


# ── LoadedHitz: WP-REST search ───────────────────────────────────────

# The live wp-json payload for this query, 2026-12-02 (trimmed):
# one post, title "ARTIST – Title", content carrying the direct
# MP3 — built with json.dumps so the fixture is valid JSON.
_LOADEDHITZ_JSON = json.dumps([
    {"id": 1813,
     "link": "https://loadedhitz.com.ng/t-i-blaze-lose-my-mind/",
     "title": {"rendered": "T.I BLAZE \u2013 Lose My Mind"},
     "content": {"rendered": (
         "<p>Download T.I BLAZE Lose My Mind below.</p>"
         "<p><a href=\"https://cdn.loadedhitz.com.ng/music/uploads/"
         "2025/11/TI_BLAZE_-_Lose_My_Mind-loadedhitz.com.ng.mp3"
         "?_=1\">Download</a></p>"
         "<p><a href=\"https://cdn.loadedhitz.com.ng/music/uploads/"
         "2025/11/TI_BLAZE_-_Lose_My_Mind-loadedhitz.com.ng.mp3"
         "\">Mirror</a></p>")}},
    {"id": 9999,
     "link": "https://loadedhitz.com.ng/no-mp3-here/",
     "title": {"rendered": "Some Post Without Audio"},
     "content": {"rendered": "<p>Just words, no file.</p>"}},
])


def test_loadedhitz_search_parses_live_shape(monkeypatch):
    src = LoadedHitzSource()
    monkeypatch.setattr(src, "_get", lambda url: _LOADEDHITZ_JSON)
    out = src.search("Lose My Mind", limit=8)
    assert len(out) == 1  # the post without an MP3 is skipped
    first = out[0]
    assert first.title == "Lose My Mind"
    assert first.artist == "T.I BLAZE"
    # The bare file URL (the cache-buster on the first href is
    # stripped); the candidate IS the file.
    assert first.url == ("https://cdn.loadedhitz.com.ng/music/uploads/"
                         "2025/11/TI_BLAZE_-_Lose_My_Mind-"
                         "loadedhitz.com.ng.mp3")
    assert first.extra.get("post_url") == (
        "https://loadedhitz.com.ng/t-i-blaze-lose-my-mind/")
    assert src.download_url(first) == first.url


def test_loadedhitz_search_dead_fetch_is_empty(monkeypatch):
    src = LoadedHitzSource()
    monkeypatch.setattr(src, "_get", lambda url: "")
    assert src.search("Lose My Mind") == []


def test_split_dash_title():
    assert _split_dash_title("T.I BLAZE \u2013 Lose My Mind") == (
        "Lose My Mind", "T.I BLAZE")
    assert _split_dash_title("Burna Boy - Last Last") == (
        "Last Last", "Burna Boy")
    assert _split_dash_title("Just A Title") == ("Just A Title", "")


# ── download guard: transient failures ───────────────────────────────

_SC_URL = "https://soundcloud.com/it50102/lose-my-mind"


def _age_all(seconds: float) -> None:
    for entry in df._ledger:  # noqa: SLF001 — tests age entries directly
        entry["ts"] -= seconds


def test_single_transient_failure_expires_in_ten_minutes():
    df.record_url_failure(_SC_URL, "site_error", source="soundcloud")
    assert df.is_url_dead(_SC_URL)
    _age_all(601)
    assert not df.is_url_dead(_SC_URL)
    assert df.dead_kind_for_url(_SC_URL) is None


def test_repeat_transient_failure_escalates_to_six_hours():
    df.record_url_failure(_SC_URL, "site_error", source="soundcloud")
    _age_all(601)
    assert not df.is_url_dead(_SC_URL)
    df.record_url_failure(_SC_URL, "site_error", source="soundcloud")
    assert df.is_url_dead(_SC_URL)
    _age_all(601)
    # Two transient failures inside the window: the full 6h rule.
    assert df.is_url_dead(_SC_URL)
    assert df.dead_kind_for_url(_SC_URL) == "site_error"
    _age_all(7 * 3600)
    assert not df.is_url_dead(_SC_URL)


def test_persistent_failure_still_condemns_immediately():
    df.record_url_failure(_SC_URL, "http_404", source="soundcloud")
    assert df.is_url_dead(_SC_URL)
    _age_all(601)
    assert df.is_url_dead(_SC_URL)
    assert df.dead_kind_for_url(_SC_URL) == "http_404"


def test_transient_kinds_cover_timeout_and_5xx():
    for kind in ("timeout", "http_5xx"):
        df.clear_failures()
        df.record_url_failure(_SC_URL, kind, source="soundcloud")
        _age_all(601)
        assert not df.is_url_dead(_SC_URL), kind


# ── pick fall-through selection ──────────────────────────────────────

def _pick_cands():
    # The list as the fixed sweep now returns it: the real track
    # on three sources, plus the two wrong SoundCloud entries the
    # owner was shown.
    return [
        _cand("youtube", "https://www.youtube.com/watch?v=vUA3yA1Jx8Y"),
        _cand("audiomack",
              "https://audiomack.com/ti-blaze/song/lose-my-mind-2919092"),
        _cand("loadedhitz",
              "https://cdn.loadedhitz.com.ng/music/uploads/2025/11/"
              "TI_BLAZE_-_Lose_My_Mind-loadedhitz.com.ng.mp3"),
        _cand("soundcloud", "https://soundcloud.com/it50102/lose-my-mind",
              artist="I&T"),
        _cand("soundcloud",
              "https://soundcloud.com/youngjeezy/lose-my-mind",
              artist="Young Jeezy"),
    ]


def test_pick_fallbacks_same_track_in_list_order():
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    out = RuntimeMediaMixin._pick_fallbacks(_pick_cands(), 0)
    assert [c.kind for c in out] == ["youtube", "audiomack",
                                     "loadedhitz"]
    # The wrong-artist entries are not the same track.
    assert all(c.artist == "T.I BLAZE" for c in out)


def test_pick_fallbacks_skip_dead_pick_and_dead_copies():
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    cands = _pick_cands()
    # The picked YouTube copy is condemned: the next confident
    # match leads instead of the pick dying outright.
    df.record_url_failure(cands[0].path_or_url, "site_error",
                          source="youtube")
    out = RuntimeMediaMixin._pick_fallbacks(cands, 0)
    assert [c.kind for c in out] == ["audiomack", "loadedhitz"]
    # The LoadedHitz copy is condemned too: one source remains.
    df.record_url_failure(cands[2].path_or_url, "http_404",
                          source="loadedhitz")
    out = RuntimeMediaMixin._pick_fallbacks(cands, 0)
    assert [c.kind for c in out] == ["audiomack"]


def test_pick_fallbacks_empty_when_nothing_matches():
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    cands = _pick_cands()
    for c in cands[:3]:
        df.record_url_failure(c.path_or_url, "http_404",
                              source=c.kind)
    # Only the two wrong-artist entries are left, and neither is
    # the track — the pick says so plainly instead of queueing a
    # download the guard will refuse.
    assert RuntimeMediaMixin._pick_fallbacks(cands, 0) == []
