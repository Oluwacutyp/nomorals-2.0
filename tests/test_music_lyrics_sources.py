"""More real lyric sources: Genius, Musixmatch, Vagalume, notjustok.

The chain in nomorals/media/lyrics.py is lrclib, lyrics.ovh, Genius,
Musixmatch, Vagalume, notjustok (first hit wins). The three keyed
rungs activate on NM_*_API_KEY and skip with no HTTP call when the
key is absent; the skip is recorded, never silent.

Every test here is hermetic — the HTTP seams (``_get_json``,
``_get_json_auth``, ``_get_text``) are stubbed. Live proof (real
fetches: T.I Blaze "Lose My Mind" via lrclib, 2Baba "Kogbagidi"
via notjustok, Coldplay "Yellow") lives in
~/workspace/music-lyrics-verify/prove.py, not in this file.
"""

import pytest

from nomorals.media import lyrics as lyrics_mod


@pytest.fixture(autouse=True)
def _clear_cache(monkeypatch):
    lyrics_mod._cache.clear()
    for var in ("NM_GENIUS_API_KEY", "NM_MUSIXMATCH_API_KEY",
                "NM_VAGALUME_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    yield
    lyrics_mod._cache.clear()


def _stub_all_miss(monkeypatch, text_body=""):
    """Every source misses: JSON APIs 404, pages 404."""
    def _fake_json(url: str):
        if "musixmatch" in url:
            return 200, {"message": {"header": {"status_code": 404},
                                     "body": {}}}
        if "vagalume" in url:
            return 200, {"type": "notfound"}
        return 404, None

    monkeypatch.setattr(lyrics_mod, "_get_json", _fake_json)
    monkeypatch.setattr(lyrics_mod, "_get_json_auth",
                        lambda url, token: (404, None))
    monkeypatch.setattr(lyrics_mod, "_get_text",
                        lambda url: (404, text_body))


# ── slugs ──────────────────────────────────────────────────────────


def test_slug_drops_dots_and_collapses_spaces():
    assert lyrics_mod._slug("T.I BLAZE") == "ti-blaze"
    assert lyrics_mod._slug("Lose My Mind") == "lose-my-mind"
    assert lyrics_mod._slug("  Kogbagidi  ") == "kogbagidi"


# ── Genius ─────────────────────────────────────────────────────────


_GENIUS_SEARCH = {
    "meta": {"status": 200},
    "response": {
        "hits": [
            {"type": "song",
             "result": {"id": 1, "title": "Lose My Mind (Remix)",
                        "primary_artist": {"name": "Someone Else"},
                        "url": "https://genius.com/wrong-song-lyrics"}},
            {"type": "song",
             "result": {"id": 2, "title": "Lose My Mind",
                        "primary_artist": {"name": "T.I BLAZE"},
                        "url": "https://genius.com/Ti-blaze-lose-my-mind-lyrics"}},
        ],
    },
}

# Mirrors the public Genius page structure: lyrics in
# <div data-lyrics-container="true"> blocks, lines separated by
# <br>, annotation links and section spans inline. The live page is
# Cloudflare-gated from this box (403, verified 2026-12-02), so the
# scraper is proven against this fixture and the live page read is
# attempted honestly at runtime.
_GENIUS_PAGE = """
<html><body>
<div data-lyrics-container="true">[Verse 1]<br>Pick your poison ko nurse e<br>
Nobody is an angel<br><a href="/annotations/1">What you posting go define you</a></div>
<div data-lyrics-container="true">[Chorus]<br>I don&rsquo;t wanna lose my mind<br>
I just wanna drop lamba</div>
</body></html>
"""


def test_genius_page_parser_reads_containers():
    lines = lyrics_mod._parse_genius_page(_GENIUS_PAGE)
    assert lines[0] == "[Verse 1]"
    assert "Pick your poison ko nurse e" in lines
    assert "What you posting go define you" in lines
    assert "I don’t wanna lose my mind" in lines
    assert "[Chorus]" in lines


def test_genius_rung_picks_the_matching_hit(monkeypatch):
    from nomorals.media.lyrics import fetch_lyrics

    monkeypatch.setenv("NM_GENIUS_API_KEY", "test-token")
    calls: list[str] = []

    def _fake_auth(url: str, token: str):
        calls.append(url)
        assert token == "test-token"
        assert "api.genius.com/search" in url
        return 200, _GENIUS_SEARCH

    monkeypatch.setattr(lyrics_mod, "_get_json_auth", _fake_auth)
    monkeypatch.setattr(lyrics_mod, "_get_json",
                        lambda url: (404, None))
    monkeypatch.setattr(lyrics_mod, "_get_text",
                        lambda url: (200, _GENIUS_PAGE)
                        if "genius.com" in url else (404, ""))
    result = fetch_lyrics("Lose My Mind", "T.I BLAZE")
    assert result.ok is True
    assert result.source == "genius"
    assert "Pick your poison ko nurse e" in result.plain_lines
    assert "genius" in result.attempted


def test_genius_search_miss_is_a_miss_not_a_verdict(monkeypatch):
    from nomorals.media.lyrics import _genius_attempt

    monkeypatch.setenv("NM_GENIUS_API_KEY", "test-token")
    monkeypatch.setattr(
        lyrics_mod, "_get_json_auth",
        lambda url, token: (200, {"meta": {"status": 200},
                                  "response": {"hits": []}}))
    assert _genius_attempt("No Such Song", "Nobody") is None


def test_genius_found_but_page_blocked_is_noted_honestly(monkeypatch):
    from nomorals.media.lyrics import fetch_lyrics

    monkeypatch.setenv("NM_GENIUS_API_KEY", "test-token")
    monkeypatch.setattr(lyrics_mod, "_get_json_auth",
                        lambda url, token: (200, _GENIUS_SEARCH))
    monkeypatch.setattr(lyrics_mod, "_get_json",
                        lambda url: (404, None))
    # The Genius page is bot-blocked (403); notjustok also 404s.
    monkeypatch.setattr(lyrics_mod, "_get_text",
                        lambda url: (403, ""))
    result = fetch_lyrics("Lose My Mind", "T.I BLAZE")
    assert result.ok is False
    assert "found on Genius but the lyrics page" in result.reason
    assert "genius" in result.attempted


# ── Musixmatch ─────────────────────────────────────────────────────


def test_musixmatch_rung_strips_the_disclaimer(monkeypatch):
    from nomorals.media.lyrics import _musixmatch_attempt

    monkeypatch.setenv("NM_MUSIXMATCH_API_KEY", "test-key")
    body = ("Look at the stars\nLook how they shine for you\n\n"
            "******* This Lyrics is NOT for Commercial use *******\n"
            "Visit www.musixmatch.com")
    monkeypatch.setattr(
        lyrics_mod, "_get_json",
        lambda url: (200, {"message": {
            "header": {"status_code": 200},
            "body": {"lyrics": {"lyrics_body": body}}}}))
    result = _musixmatch_attempt("Yellow", "Coldplay")
    assert result is not None and result.ok
    assert result.source == "musixmatch"
    assert result.plain_lines == ["Look at the stars",
                                  "Look how they shine for you"]
    assert "NOT for Commercial use" not in result.plain_text


def test_musixmatch_404_header_is_a_miss(monkeypatch):
    from nomorals.media.lyrics import _musixmatch_attempt

    monkeypatch.setenv("NM_MUSIXMATCH_API_KEY", "test-key")
    monkeypatch.setattr(
        lyrics_mod, "_get_json",
        lambda url: (200, {"message": {"header": {"status_code": 404},
                                     "body": {}}}))
    assert _musixmatch_attempt("No Such Song", "Nobody") is None


# ── Vagalume ───────────────────────────────────────────────────────


def test_vagalume_rung_returns_the_text(monkeypatch):
    from nomorals.media.lyrics import _vagalume_attempt

    monkeypatch.setenv("NM_VAGALUME_API_KEY", "test-key")
    monkeypatch.setattr(
        lyrics_mod, "_get_json",
        lambda url: (200, {"type": "exact",
                           "art": {"name": "Coldplay"},
                           "mus": [{"name": "Yellow",
                                    "text": "Look at the stars\n"
                                            "Look how they shine for you",
                                    "lang": 1}]}))
    result = _vagalume_attempt("Yellow", "Coldplay")
    assert result is not None and result.ok
    assert result.source == "vagalume"
    assert result.plain_lines[0] == "Look at the stars"


def test_vagalume_notfound_is_a_miss(monkeypatch):
    from nomorals.media.lyrics import _vagalume_attempt

    monkeypatch.setenv("NM_VAGALUME_API_KEY", "test-key")
    monkeypatch.setattr(lyrics_mod, "_get_json",
                        lambda url: (200, {"type": "notfound"}))
    assert _vagalume_attempt("No Such Song", "Nobody") is None


# ── notjustok ──────────────────────────────────────────────────────


_NOTJUSTOK_PAGE = """
<html><head><title>Kogbagidi Lyrics by 2Baba | Notjustok</title></head>
<body><p class="has-text-align-center"><strong>2Baba - Kogbagidi Lyrics</strong></p>
<p class="has-text-align-center">Kogbagidi, ko easy (Ejebeleje)<br>Ko easy<br>
Burst dem party with the ginger</p>
<p class="has-text-align-center">Put the vibe on cylinder<br>Hala my people, nakupenda</p>
<p class="has-text-align-center">Check Lyrics of latest songs here <a href="/lyrics/">here</a></p>
</body></html>
"""


def test_notjustok_page_parses_real_structure():
    result = lyrics_mod._notjustok_from_page(
        _NOTJUSTOK_PAGE, "Kogbagidi", "2Baba")
    assert result is not None and result.ok
    assert result.source == "notjustok"
    assert result.plain_lines[0] == "Kogbagidi, ko easy (Ejebeleje)"
    assert "Hala my people, nakupenda" in result.plain_lines
    assert not any("Check Lyrics" in ln for ln in result.plain_lines)


def test_notjustok_wrong_song_page_is_a_miss():
    page = _NOTJUSTOK_PAGE.replace("Kogbagidi Lyrics by 2Baba",
                                  "Other Song Lyrics by Someone")
    assert lyrics_mod._notjustok_from_page(
        page, "Kogbagidi", "2Baba") is None


def test_notjustok_header_without_lyrics_is_a_miss():
    page = ("<html><head><title>Kogbagidi Lyrics by 2Baba</title></head>"
            "<body><p><strong>2Baba - Kogbagidi Lyrics</strong></p>"
            "<p>Only one line here</p></body></html>")
    assert lyrics_mod._notjustok_from_page(
        page, "Kogbagidi", "2Baba") is None


def test_notjustok_attempt_builds_the_permalink(monkeypatch):
    from nomorals.media.lyrics import _notjustok_attempt

    seen: list[str] = []
    monkeypatch.setattr(
        lyrics_mod, "_get_text",
        lambda url: (seen.append(url), (200, _NOTJUSTOK_PAGE))[1])
    result = _notjustok_attempt("Kogbagidi", "2Baba")
    assert result is not None and result.ok
    assert seen == ["https://notjustok.com/lyrics/kogbagidi-lyrics-by-2baba/"]


# ── the chain ──────────────────────────────────────────────────────


def test_chain_reaches_notjustok_when_the_apis_miss(monkeypatch):
    from nomorals.media.lyrics import fetch_lyrics

    _stub_all_miss(monkeypatch)
    monkeypatch.setattr(
        lyrics_mod, "_get_text",
        lambda url: (200, _NOTJUSTOK_PAGE)
        if "kogbagidi" in url else (404, ""))
    result = fetch_lyrics("Kogbagidi", "2Baba")
    assert result.ok is True
    assert result.source == "notjustok"
    # The keyed rungs were skipped (no keys); the no-key rungs ran.
    assert result.skipped == ["genius", "musixmatch", "vagalume"]
    assert result.attempted == ["lrclib", "lyrics.ovh", "notjustok"]


def test_keyed_rungs_make_no_call_without_keys(monkeypatch):
    from nomorals.media.lyrics import fetch_lyrics

    calls: list[str] = []

    def _fake_json(url: str):
        calls.append(url)
        return 404, None

    monkeypatch.setattr(lyrics_mod, "_get_json", _fake_json)
    monkeypatch.setattr(lyrics_mod, "_get_json_auth",
                        lambda url, token: calls.append(url) or (404, None))
    monkeypatch.setattr(lyrics_mod, "_get_text",
                        lambda url: (404, ""))
    result = fetch_lyrics("Deep Wounds", "TBANKZZ")
    assert result.ok is False
    assert not any("genius.com" in u for u in calls)
    assert not any("musixmatch" in u for u in calls)
    assert not any("vagalume" in u for u in calls)
    assert result.skipped == ["genius", "musixmatch", "vagalume"]


def test_all_miss_names_every_source_and_the_missing_keys(monkeypatch):
    from nomorals.media.lyrics import fetch_lyrics

    _stub_all_miss(monkeypatch)
    result = fetch_lyrics("Deep Wounds", "TBANKZZ")
    assert result.ok is False
    for name in ("lrclib", "lyrics.ovh", "genius", "musixmatch",
                 "vagalume", "notjustok"):
        assert name in result.reason, name
    assert "need API keys" in result.reason
    assert "Deep Wounds" in result.reason
    assert result.attempted == ["lrclib", "lyrics.ovh", "notjustok"]
    assert result.skipped == ["genius", "musixmatch", "vagalume"]


def test_all_miss_with_keys_names_tried_sources_only(monkeypatch):
    from nomorals.media.lyrics import fetch_lyrics

    monkeypatch.setenv("NM_GENIUS_API_KEY", "test-token")
    monkeypatch.setenv("NM_MUSIXMATCH_API_KEY", "test-key")
    monkeypatch.setenv("NM_VAGALUME_API_KEY", "test-key")
    _stub_all_miss(monkeypatch)
    result = fetch_lyrics("Deep Wounds", "TBANKZZ")
    assert result.ok is False
    assert result.skipped == []
    assert result.attempted == ["lrclib", "lyrics.ovh", "genius",
                                "musixmatch", "vagalume", "notjustok"]
    assert "need API keys" not in result.reason


def test_empty_artist_skips_ovh_and_notjustok(monkeypatch):
    from nomorals.media.lyrics import fetch_lyrics

    calls: list[str] = []

    def _fake_json(url: str):
        calls.append(url)
        return 404, None

    monkeypatch.setattr(lyrics_mod, "_get_json", _fake_json)
    monkeypatch.setattr(lyrics_mod, "_get_text",
                        lambda url: (404, ""))
    result = fetch_lyrics("Yellow", "")
    assert result.ok is False
    assert not any("lyrics.ovh" in u for u in calls)
    assert result.attempted == ["lrclib"]
