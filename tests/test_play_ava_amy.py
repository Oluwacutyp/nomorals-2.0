"""Ava by Amy (owner report 2026-12-06): "fast Ava by Amy" offered
Famy - Ava, Add Me Up (Fast) — amy, Amy Root - AVA, BigXthaPlug - BURN
feat. Ava Max, free sounds, Rumbling 34, bernhoftbret, next → — none of
them is "Ava" by Amy. The r2 veto (5c32edc41) never fired: the matcher
used squashed-substring artist identity ("amy" is inside "famy"), the
bare word "fast" polluted the query title so nothing could match, the
pick list had no relevance floor, and the junk filter knew only 3 exact
titles. These tests pin the exact live rows; they fail on pristine
8fca24a0 and pass only when the matching is fixed at the source.
"""

import pytest

from nomorals.media.picklist import (
    artists_contradict,
    is_confident_match,
    is_junk_track_title,
    match_confidence,
    pick_list_eligible,
    title_names_artist,
)


@pytest.fixture(autouse=True)
def _isolated_failure_memory(tmp_path, monkeypatch):
    """The fall-through records wrong-file URLs in the durable
    failure memory (NM_HOME-resolved).  Without isolation, one
    test's recording makes the next test skip the same URL as dead
    — and the record survives across processes.  Each test gets a
    fresh home."""
    from nomorals.media import download_failures

    monkeypatch.setenv("NM_HOME", str(tmp_path / "nmhome"))
    download_failures.clear_failures()
    yield
    download_failures.clear_failures()


# ── the exact live rows ───────────────────────────────────────────────

LIVE_ROWS = [
    # (title, artist) as offered in the live pick list.
    ("Famy - Ava (Speed Up TikTok Version)", "Famy"),
    ("Add Me Up (Fast)", "amy"),
    ("Amy Root - AVA", "Amy Root"),
    ("BigXthaPlug - BURN feat. Ava Max FAST", "BigXthaPlug"),
    ("free sounds", ""),
    ("Rumbling 34", ""),
    ("bernhoftbret", ""),
    ("next →", ""),
]


def test_famy_does_not_name_amy():
    # "amy" is a substring of "famy" — the squashed-substring test
    # said this names Amy. A different word is a different artist.
    assert title_names_artist(
        "Famy - Ava (Speed Up TikTok Version)", "Amy") is False


def test_amy_root_does_not_name_amy():
    # "Amy Root" is a different artist from "Amy": the name continues
    # past "Amy" with another word, so the match is not delimited.
    assert title_names_artist("Amy Root - AVA", "Amy") is False


def test_famy_contradicts_amy():
    assert artists_contradict("Famy", "Amy") is True


def test_amy_root_contradicts_amy():
    # A longer name that merely starts with the requested name is a
    # different artist — "Amy Root" is not "Amy".
    assert artists_contradict("Amy Root", "Amy") is True


def test_amy_root_ava_is_not_a_confident_match():
    # The smoking gun: on pristine this is a confident match (F1 0.5,
    # at the floor) and would be auto-delivered as "Ava" by Amy.
    assert is_confident_match(
        "Amy Root - AVA", "Amy Root", "Ava", "Amy") is False


def test_famy_ava_is_not_a_confident_match():
    assert is_confident_match(
        "Famy - Ava (Speed Up TikTok Version)", "Famy",
        "Ava", "Amy") is False


def test_fast_is_a_speed_modifier_not_part_of_the_title():
    # "fast Ava by Amy" asks for the sped-up Ava, not a song whose
    # title contains the word "fast": the real upload
    # "Ava (Speed Up Version)" must match.
    assert is_confident_match(
        "Ava (Speed Up Version)", "Amy", "fast Ava", "Amy") is True
    assert match_confidence(
        "Ava (Speed Up Version)", "Amy", "fast Ava", "Amy") >= 0.5


def test_no_live_row_is_pick_list_eligible():
    # Every row of the live pick list fails eligibility: wrong artist,
    # no shared title token, or junk — so the list is empty and the
    # owner gets an honest "couldn't find it" instead of eight wrong
    # picks.
    for title, artist in LIVE_ROWS:
        assert pick_list_eligible(
            title, artist, "Ava", "Amy") is False, (title, artist)


def test_real_ava_by_amy_is_pick_list_eligible():
    assert pick_list_eligible("Ava (Lyrics)", "Amy", "Ava", "Amy") is True
    assert pick_list_eligible("Ava", "Amy", "Ava", "Amy") is True


# ── junk shapes ───────────────────────────────────────────────────────


def test_free_sounds_and_next_arrow_are_junk():
    assert is_junk_track_title("free sounds") is True
    assert is_junk_track_title("next →") is True
    assert is_junk_track_title("next → [grown:cs1.mp3.pm]") is True


def test_bare_next_is_not_junk():
    # A real track titled "Next" has no arrow: the navigation rule
    # needs the arrow, so a bare title is never junked by shape.
    assert is_junk_track_title("Next") is False
    assert is_junk_track_title("Ocean Waves Ambience") is False


# ── sibling cases, same shape ─────────────────────────────────────────


def test_substring_artist_sibling_atomic_is_not_tom():
    # "Tom" inside "Atomic": same shape as "Amy" inside "Famy".
    assert title_names_artist("Atomic - Home", "Tom") is False
    assert artists_contradict("Atomic", "Tom") is True
    assert is_confident_match(
        "Atomic - Home", "Atomic", "Home", "Tom") is False


def test_prefix_artist_sibling_al_green_is_not_al():
    # "Al Green" merely starts with the requested name "Al".
    assert title_names_artist("Al Green - Song", "Al") is False
    assert artists_contradict("Al Green", "Al") is True
    assert is_confident_match(
        "Al Green - Song", "Al Green", "Song", "Al") is False


# ── documented agreements that must survive ───────────────────────────


def test_documented_agreements_survive():
    # "lil khaid" is still Khaid; a channel called "T.I Blaze_Music"
    # is still T.I. Blaze (artists_contradict docstring).
    assert artists_contradict("lil khaid", "Khaid") is False
    assert artists_contradict("T.I Blaze_Music", "T.I. Blaze") is False
    # "Deezy Blaze" is not "T.I Blaze"; "A.Ti" is not "ti blaze".
    assert artists_contradict("Deezy Blaze", "T.I. Blaze") is True
    assert artists_contradict("A.Ti", "ti blaze") is True


def test_documented_title_namings_survive():
    # "T.I. Blaze - Lose My Mind" names "T.I. Blaze"; "Sailor Song
    # slowed - Gigi Perez" names "Gigi Perez"; "Blaze - Lose My Mind"
    # does not name "T.I. Blaze" (title_names_artist docstring).
    assert title_names_artist(
        "T.I. Blaze - Lose My Mind", "T.I. Blaze") is True
    assert title_names_artist(
        "Sailor Song slowed - Gigi Perez", "Gigi Perez") is True
    assert title_names_artist(
        "Blaze - Lose My Mind", "T.I. Blaze") is False


def test_fast_car_still_resolves():
    # A genuine title starting with "Fast" must still match: the
    # leading "fast" is a modifier for matching, never a version
    # request, so the original Fast Car is delivered, not a sped-up
    # render of it.
    assert is_confident_match(
        "Fast Car", "Tracy Chapman",
        "Fast Car", "Tracy Chapman") is True


def test_version_markers_do_not_dilute_but_title_words_do():
    # "Ava (Speed Up Version)" is the song "Ava" — its version
    # words carry no identity. "Ava Maria (Official Video)" is a
    # DIFFERENT song: "Maria" is a title word, not a version marker.
    assert is_confident_match(
        "Ava (Speed Up Version)", "Amy", "Ava", "Amy") is True
    assert is_confident_match(
        "Ava Maria (Official Video)", "Amy", "Ava", "Amy") is False


# ── search depth: the speed hint, the version spellings, the pool ───
# Owner correction #2 (2026-12-06): the search "barely tried" — the
# fix must widen the search BEFORE falling back to a pick list, and
# the list must hold real candidates, never junk.


def _strip(rest):
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    return RuntimeMediaMixin._play_strip_speed_hint(rest)


def test_speed_hint_stripped_from_search_query():
    # "fast Ava by Amy" searches as "Ava by Amy" and seeks the sped-up
    # upload; the display keeps the user's words.
    assert _strip("fast Ava by Amy") == ("sped up", "Ava by Amy")
    assert _strip("slow Ava by Amy") == ("slowed", "Ava by Amy")
    assert _strip("Ava by Amy") == (None, "Ava by Amy")


def test_speed_hint_guard_genuine_fast_titles():
    # A genuine title starting with "Fast" ("Fast Car") is NOT a
    # speed hint: no "by <single-word artist>" shape, so the word is
    # left alone here and the original is found as the original.
    assert _strip("Fast Car by Tracy Chapman") == (
        None, "Fast Car by Tracy Chapman")
    assert _strip("fast Ava") == (None, "fast Ava")
    assert _strip("Fast Car") == (None, "Fast Car")


def test_version_marker_spellings():
    # Uploads spell the version "sped up", "speed up" and "spedup"
    # alike — all three are the same version (previously only "sped
    # up" matched, so "(Speed Up Version)" uploads were invisible to
    # the version search and unlabeled when they landed).
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    marker = RuntimeMediaMixin._play_version_marker_match
    assert marker("sped up", "Ava (Speed Up Version)") is True
    assert marker("sped up", "Ava (SpedUp)") is True
    assert marker("sped up", "Ava (Sped Up Version)") is True
    assert RuntimeMediaMixin._edit_marker_of(
        "Ava (Speed Up Version)") == "sped up"


# ── fall-through depth: version first, junk never listed ─────────────


def _handler():
    from types import SimpleNamespace
    from unittest import mock

    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    rt = RuntimeMediaMixin.__new__(RuntimeMediaMixin)
    rt.context = SimpleNamespace()
    rt.gateway = mock.Mock()
    rt.gateway.send_file.return_value = SimpleNamespace(ok=True)
    return rt


def _chat(chat_id="12345"):
    from unittest import mock

    chat = mock.Mock()
    chat.platform = "telegram"
    chat.chat_id = chat_id
    return chat


def _ava_meta(path):
    if "sped" in path or "orig" in path:
        return {"duration": 151.0, "title": "Ava", "artist": "Amy"}
    return {"duration": 211.0, "title": "Sailor Song", "artist": "Gigi"}


def _ava_pool():
    # The wide pool the deepened sweep returns for "Amy Ava": the
    # sped-up upload, the original, the exact live junk rows, and one
    # non-confident-but-eligible row (shares a title token, names no
    # different artist).
    sped = {"kind": "youtube",
            "path": "https://www.youtube.com/watch?v=SPEDAVA",
            "title": "Ava (Speed Up Version)", "artist": "Amy",
            "duration": 151.0}
    orig = {"kind": "soundcloud",
            "path": "https://soundcloud.com/amy/ava",
            "title": "Ava", "artist": "Amy", "duration": 151.0}
    eligible = {"kind": "youtube",
                "path": "https://www.youtube.com/watch?v=AVAVID",
                "title": "Ava (Official Video) [Lyrics]",
                "artist": "Amy", "duration": 151.0}
    junk = [
        {"kind": "youtube",
         "path": "https://www.youtube.com/watch?v=FAMYAVA",
         "title": "Famy - Ava (Speed Up TikTok Version)",
         "artist": "Famy", "duration": 151.0},
        {"kind": "soundcloud",
         "path": "https://soundcloud.com/amy/add-me-up",
         "title": "Add Me Up (Fast)", "artist": "amy",
         "duration": 130.0},
        {"kind": "soundcloud",
         "path": "https://soundcloud.com/reflektor/amy-root-ava",
         "title": "Amy Root - AVA", "artist": "Amy Root",
         "duration": 288.0},
        {"kind": "grown:cdn.freesound.org",
         "path": "https://cdn.freesound.org/free-sounds",
         "title": "free sounds", "artist": "", "duration": 0.0},
        {"kind": "grown:cdn.freesound.org",
         "path": "https://cdn.freesound.org/rumbling-34",
         "title": "Rumbling 34", "artist": "", "duration": 0.0},
        {"kind": "grown:cdn.freesound.org",
         "path": "https://cdn.freesound.org/bernhoftbret",
         "title": "bernhoftbret", "artist": "", "duration": 0.0},
        {"kind": "grown:cs1.mp3.pm",
         "path": "https://cs1.mp3.pm/next",
         "title": "next →", "artist": "", "duration": 0.0},
    ]
    return sped, orig, eligible, junk


def test_speed_hint_version_attempted_first():
    # With a "sped up" hint the version upload is attempted BEFORE
    # the original — the user asked for the version, so it is the
    # answer when a source holds it.
    from unittest import mock

    rt = _handler()
    chat = _chat("99101")
    sped, orig, _eligible, junk = _ava_pool()
    engine = mock.Mock()
    engine.queue.return_value = []
    engine.download.return_value = {
        "ok": True, "path": "/tmp/sped.mp3", "title": "Ava"}
    with mock.patch("nomorals.media.library.read_metadata",
                    side_effect=_ava_meta):
        out, sent = rt._play_send_with_fallthrough(
            engine, orig, [sped] + junk, ["youtube-search — ok (1)"],
            chat, match=("Ava", "Amy"), query="fast Ava by Amy",
            speed_hint="sped up")
    assert sent is True
    assert engine.download.call_count == 1
    first = engine.download.call_args_list[0][0][0]
    assert first["path"] == sped["path"]
    rt.gateway.send_file.assert_called_once()
    assert "/tmp/sped.mp3" in rt.gateway.send_file.call_args[0]
    assert "Ava" in out


def test_speed_hint_pick_list_holds_real_candidates_only():
    # When every download fails, the pick list holds the real
    # eligible candidate — never Famy, never Add Me Up, never the
    # freesound rows, never the mp3pm pagination row.
    from unittest import mock

    rt = _handler()
    chat = _chat("99102")
    sped, orig, eligible, junk = _ava_pool()
    engine = mock.Mock()
    engine.queue.return_value = []
    engine.download.return_value = {"ok": False, "reason": "blocked"}
    with mock.patch("nomorals.media.library.read_metadata",
                    side_effect=_ava_meta):
        out, sent = rt._play_send_with_fallthrough(
            engine, orig, [sped, eligible] + junk,
            ["youtube-search — ok (1)"],
            chat, match=("Ava", "Amy"), query="fast Ava by Amy",
            speed_hint="sped up")
    assert sent is False
    # The header and the row's title/artist are styled
    # (double-struck/script) by the design system, so assert on the
    # stable pick-list shape — the row's plain duration/source —
    # not the literal title words.
    assert "pick one" in out
    assert "2:31" in out and "[YouTube]" in out
    assert "pick:" in out
    for junk_title in ("Famy", "Add Me Up", "Amy Root",
                       "free sounds", "Rumbling", "bernhoftbret",
                       "next"):
        assert junk_title not in out
