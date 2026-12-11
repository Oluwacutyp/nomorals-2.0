"""Tests for ambiguous-title modes (specs 2–3).

Rules under test:
- Mode words parse off a /play tail (leading or trailing, "show
  all" included); a mode word in the middle of a title stays.
- Popular: the top match plays, and the alternatives ride along
  ("also found: …") so the user can switch with one tap.
- List: nothing is picked; every version is shown.
- Discover: the pick rotates across artists/genres/eras/sources,
  skipping what the chat just heard — the most popular version can
  still win sometimes, and the least-known version never wins by
  default.  Repeated calls with the memory recording each pick
  cover different artists and genres.
- Mode is per chat: a mode set in one chat never leaks into
  another, and plays recorded in one chat never steer another.
- "Play similar" prefers the same artist, then the same title by
  other artists, then the same genre.
"""

import random

import pytest

from nomorals.music.ambiguous import (
    AmbiguousChoice,
    RecentPlays,
    choose_ambiguous,
    find_similar,
    format_alternatives,
    normalize_candidate,
    parse_ambiguous_mode,
)
from nomorals.music.match import MatchResult
from nomorals.music.track import Track


def _cand(title, artist, *, genre="", year="", source="youtube",
          uploader="", popularity=0, score=0.8, duration=180.0):
    return {"title": title, "artist": artist, "genre": genre,
            "year": year, "source": source, "uploader": uploader,
            "duration": duration, "url": f"https://x/{artist}-{title}",
            "playback_count": popularity, "score": score}


def _rows():
    """Four versions of one title, distinct artists/genres/eras."""
    return [
        _cand("Lose My Mind", "TI Blaze", genre="afrobeats",
              year="2023", source="youtube", uploader="T.I Blaze",
              popularity=900000, score=0.95),
        _cand("Lose My Mind", "Seyi Vibez", genre="afrobeats",
              year="2022", source="audiomack", uploader="Seyi Vibez",
              popularity=400000, score=0.90),
        _cand("Lose My Mind", "Rema", genre="afropop",
              year="2019", source="spotify", uploader="Rema",
              popularity=800000, score=0.88),
        _cand("Lose My Mind", "Obscure Band", genre="indie rock",
              year="1994", source="bandcamp", uploader="obscureband",
              popularity=120, score=0.85),
    ]


# ── mode parsing ────────────────────────────────────────────────────

def test_parse_leading_discover_and_list():
    assert parse_ambiguous_mode("discover lose my mind") == (
        "discover", "lose my mind")
    assert parse_ambiguous_mode("list lose my mind") == (
        "list", "lose my mind")
    assert parse_ambiguous_mode("popular lose my mind") == (
        "popular", "lose my mind")


def test_parse_trailing_mode_words():
    assert parse_ambiguous_mode("lose my mind discover") == (
        "discover", "lose my mind")
    assert parse_ambiguous_mode("lose my mind list") == (
        "list", "lose my mind")


def test_parse_show_all_is_list():
    assert parse_ambiguous_mode("show all lose my mind") == (
        "list", "lose my mind")
    assert parse_ambiguous_mode("lose my mind show all") == (
        "list", "lose my mind")


def test_parse_mid_title_mode_word_stays():
    # A mode word in the MIDDLE of a title stays part of the title.
    assert parse_ambiguous_mode("my discover song") == (
        None, "my discover song")
    assert parse_ambiguous_mode("lose my mind") == (
        None, "lose my mind")
    assert parse_ambiguous_mode("") == (None, "")
    # …but a LEADING "discover" is the grammar: "/play discover
    # yourself" means discover-mode for the title "yourself".
    assert parse_ambiguous_mode("discover yourself") == (
        "discover", "yourself")


def test_parse_surprise_alias():
    assert parse_ambiguous_mode("surprise lose my mind") == (
        "discover", "lose my mind")


# ── popular / list ──────────────────────────────────────────────────

def test_popular_picks_top_and_carries_alternatives():
    choice = choose_ambiguous(_rows(), mode="popular")
    assert choice.mode == "popular"
    assert choice.picked["artist"] == "TI Blaze"
    assert len(choice.alternatives) == 4
    artists = {r["artist"] for r in choice.alternatives}
    assert artists == {"TI Blaze", "Seyi Vibez", "Rema", "Obscure Band"}


def test_bare_title_returns_multiple_distinct_artists():
    choice = choose_ambiguous(_rows(), mode="popular")
    artists = [r["artist"] for r in choice.alternatives]
    assert len(set(artists)) == 4


def test_list_picks_nothing_but_shows_everything():
    choice = choose_ambiguous(_rows(), mode="list")
    assert choice.picked is None
    assert len(choice.alternatives) == 4
    assert "pick one" in choice.reason


def test_alternatives_line_excludes_the_pick():
    choice = choose_ambiguous(_rows(), mode="popular")
    line = format_alternatives(choice)
    assert line.startswith("also found: ")
    assert "TI Blaze" not in line  # the pick itself is not repeated
    assert "Seyi Vibez" in line and "Rema" in line


def test_unknown_mode_reads_as_popular():
    choice = choose_ambiguous(_rows(), mode="weird")
    assert choice.mode == "popular"
    assert choice.picked["artist"] == "TI Blaze"


# ── discover ────────────────────────────────────────────────────────

def test_discover_skips_what_the_chat_just_heard(tmp_path):
    memory = RecentPlays(tmp_path / "recent.json")
    memory.record("chat:1", Track(title="Lose My Mind",
                                  artist="TI Blaze"))
    choice = choose_ambiguous(_rows(), mode="discover",
                              memory=memory, chat_key="chat:1",
                              rng=random.Random(3))
    assert choice.picked is not None
    assert choice.picked["artist"] != "TI Blaze"


def test_discover_rotation_covers_artists_and_genres(tmp_path):
    memory = RecentPlays(tmp_path / "recent.json")
    seen_artists: set[str] = set()
    seen_genres: set[str] = set()
    for i in range(10):
        choice = choose_ambiguous(_rows(), mode="discover",
                                  memory=memory, chat_key="chat:9",
                                  rng=random.Random(100 + i))
        assert choice.picked is not None
        picked = normalize_candidate(choice.picked)
        seen_artists.add(picked["artist"])
        seen_genres.add(picked["genre"])
        memory.record("chat:9", picked)
    # Rotation across dimensions: not one artist, not one genre.
    assert len(seen_artists) >= 3
    assert len(seen_genres) >= 2


def test_discover_is_not_just_the_most_obscure(tmp_path):
    """The least-known version must not dominate the draw: over
    many seeded draws it is picked sometimes, but not always —
    and the most popular version is picked sometimes too (a
    popular version can still be the discovery)."""
    memory = RecentPlays(tmp_path / "recent.json")
    picks: list[str] = []
    for seed in range(40):
        choice = choose_ambiguous(_rows(), mode="discover",
                                  memory=memory, chat_key="chat:2",
                                  rng=random.Random(seed))
        picks.append(choice.picked["artist"])
    assert picks.count("Obscure Band") < len(picks)  # not always obscure
    assert picks.count("TI Blaze") > 0  # popular can still be the pick
    assert len(set(picks)) >= 3  # real rotation, not one answer


def test_discover_prefers_the_odd_one_out(tmp_path):
    """One candidate from a different artist/genre/era than what
    the chat just heard carries the highest weight, so it wins
    the draw most of the time."""
    rows = [
        _cand("Song", "Same Artist", genre="pop", year="2020",
              source="youtube", popularity=5000, score=0.9),
        _cand("Song", "Same Artist", genre="pop", year="2021",
              source="youtube", popularity=4000, score=0.9),
        _cand("Song", "Same Artist", genre="pop", year="2022",
              source="youtube", popularity=3000, score=0.9),
        _cand("Song", "Different Artist", genre="jazz",
              year="1975", source="bandcamp", popularity=50,
              score=0.9),
    ]
    memory = RecentPlays(tmp_path / "recent.json")
    # The chat just heard the same-artist pop — that is what the
    # odd one out is different FROM.
    memory.record("chat:3", Track(title="Old Song",
                                  artist="Same Artist", genre="pop",
                                  year="2020", source="youtube"))
    wins = 0
    for seed in range(30):
        choice = choose_ambiguous(rows, mode="discover",
                                  memory=memory, chat_key="chat:3",
                                  rng=random.Random(seed))
        if choice.picked["artist"] == "Different Artist":
            wins += 1
    assert wins >= 15  # weight advantage, not a coin flip


def test_discover_alternatives_still_list_low_score_rows(tmp_path):
    rows = _rows() + [_cand("Lose My Mind", "Junk", score=0.05)]
    memory = RecentPlays(tmp_path / "recent.json")
    for seed in range(10):
        choice = choose_ambiguous(rows, mode="discover",
                                  memory=memory, chat_key="chat:4",
                                  rng=random.Random(seed))
        assert choice.picked is not None
    # The low-score row is still visible in the alternatives —
    # weighting steers the pick, it never hides a version.
    assert any(r["artist"] == "Junk"
               for r in choice.alternatives)


# ── per-chat isolation ──────────────────────────────────────────────

def test_mode_in_one_chat_does_not_change_another(tmp_path):
    memory = RecentPlays(tmp_path / "recent.json")
    assert memory.chat_mode("chat:A") == "popular"
    assert memory.set_chat_mode("chat:A", "discover") is True
    assert memory.chat_mode("chat:A") == "discover"
    assert memory.chat_mode("chat:B") == "popular"
    assert memory.set_chat_mode("chat:A", "weird") is False
    assert memory.chat_mode("chat:A") == "discover"


def test_plays_in_one_chat_do_not_steer_another(tmp_path):
    memory = RecentPlays(tmp_path / "recent.json")
    memory.record("chat:A", Track(title="Lose My Mind",
                                  artist="TI Blaze"))
    assert memory.recent_keys("chat:A") == ["ti blaze :: lose my mind"]
    assert memory.recent_keys("chat:B") == []
    assert memory.recent_for_user("user:1") == []


def test_user_heard_memory_is_separate_from_chat(tmp_path):
    memory = RecentPlays(tmp_path / "recent.json")
    memory.record_user("user:1", Track(title="X", artist="Y"))
    assert memory.recent_keys_for_user("user:1") == ["y :: x"]
    assert memory.recent_keys("chat:1") == []


def test_recent_memory_survives_reload(tmp_path):
    path = tmp_path / "recent.json"
    RecentPlays(path).record("chat:1", Track(title="X", artist="Y"))
    assert RecentPlays(path).recent_keys("chat:1") == ["y :: x"]


def test_env_default_mode(monkeypatch, tmp_path):
    monkeypatch.setenv("NM_MUSIC_AMBIGUOUS_MODE", "discover")
    assert RecentPlays(tmp_path / "r.json").default_mode() == "discover"
    monkeypatch.setenv("NM_MUSIC_AMBIGUOUS_MODE", "weird")
    assert RecentPlays(tmp_path / "r.json").default_mode() == "popular"


# ── similar ─────────────────────────────────────────────────────────

def test_similar_prefers_same_artist_other_title():
    track = Track(title="Alpha", artist="Star", genre="afrobeats")
    pool = [
        Track(title="Beta", artist="Star", genre="afrobeats"),
        Track(title="Alpha", artist="Other", genre="afrobeats"),
        Track(title="Gamma", artist="Third", genre="jazz"),
    ]
    choice = find_similar(track, pool, rng=random.Random(1))
    assert choice.picked is not None
    assert choice.picked.artist == "Star"
    assert choice.picked.title == "Beta"


def test_similar_falls_back_to_same_title_other_artist():
    track = Track(title="Alpha", artist="Star", genre="afrobeats")
    pool = [
        Track(title="Alpha", artist="Other", genre="afrobeats"),
        Track(title="Gamma", artist="Third", genre="jazz"),
    ]
    choice = find_similar(track, pool, rng=random.Random(1))
    assert choice.picked is not None
    assert choice.picked.title == "Alpha"
    assert choice.picked.artist == "Other"


def test_similar_never_returns_the_track_itself():
    track = Track(title="Alpha", artist="Star")
    pool = [Track(title="Alpha", artist="Star"),
            Track(title="Beta", artist="Star")]
    choice = find_similar(track, pool, rng=random.Random(1))
    assert choice.picked is not None
    assert choice.picked.title == "Beta"
