"""Tests for radio mode and voice-note/hum identification.

Radio runs entirely on a fake search function (no network, no
accounts); identification runs the real SongRecon pipeline on a
synthetic tone (which must honestly report "unknown") plus canned
SongRecon results for the local and melodic stages.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nomorals.audio.dsp import write_mono_wav  # noqa: E402
from nomorals.music import identify as ident_mod  # noqa: E402
from nomorals.music import radio as radio_mod  # noqa: E402
from nomorals.music.track import Track  # noqa: E402


# -- fake catalog -------------------------------------------------------

def _catalog() -> list[Track]:
    return [
        Track(title="Lose My Mind", artist="TI Blaze",
              album="El Major", genre="afrobeats", duration_s=200,
              source="spotify"),
        Track(title="Lose My Mind (Remix)", artist="TI Blaze",
              album="El Major", genre="afrobeats", duration_s=210,
              source="youtube"),
        Track(title="Try Me", artist="TI Blaze",
              album="El Major", genre="afrobeats", duration_s=190,
              source="soundcloud"),
        Track(title="Calm Down", artist="Rema",
              album="Rave & Roses", genre="afrobeats", duration_s=220,
              source="spotify"),
        Track(title="Essence", artist="Wizkid",
              album="Made in Lagos", genre="afrobeats", duration_s=250,
              source="spotify"),
        Track(title="Blue in Green", artist="Miles Davis",
              album="Kind of Blue", genre="jazz", duration_s=330,
              source="library"),
    ]


def _fake_search(catalog: list[Track]):
    def search(query: str, limit: int) -> list[Track]:
        q = (query or "").lower()
        out = [t for t in catalog
               if q in t.artist.lower() or q in t.genre.lower()
               or q in t.album.lower() or q in t.title.lower()]
        return out[:limit]
    return search


@pytest.fixture()
def station():
    return radio_mod.RadioStation(chat_id="chat-1",
                                  search=_fake_search(_catalog()))


# -- radio: parsing -----------------------------------------------------

def test_parse_radio_commands():
    assert radio_mod.parse_radio_command(
        "radio lose my mind").action == "start"
    assert radio_mod.parse_radio_command(
        "radio lose my mind").seed == "lose my mind"
    assert radio_mod.parse_radio_command("radio skip").action == "skip"
    assert radio_mod.parse_radio_command("radio next").action == "skip"
    assert radio_mod.parse_radio_command("radio like").action == "like"
    assert radio_mod.parse_radio_command(
        "radio different").action == "different"
    assert radio_mod.parse_radio_command("radio stop").action == "stop"
    assert radio_mod.parse_radio_command("radio").action == "status"
    bad = radio_mod.parse_radio_command("play something else")
    assert not bad.ok


# -- radio: picking ------------------------------------------------------

def test_radio_starts_on_seed(station):
    seed = station.start("lose my mind")
    assert seed is not None
    assert seed.title == "Lose My Mind"
    assert station.playing
    assert station.current is seed


def test_radio_start_unknown_seed_returns_none(station):
    assert station.start("no such song at all xyz") is None
    assert not station.playing


def test_radio_next_prefers_same_artist(station):
    station.start("lose my mind")
    nxt = station.next_track()
    assert nxt is not None
    assert nxt.artist == "TI Blaze"  # same artist outranks the rest
    assert nxt.key != station.seed.key


def test_radio_never_repeats_until_pool_heard(station):
    station.start("lose my mind")
    heard = {station.seed.key}
    for _ in range(10):
        nxt = station.next_track()
        if station.pool_exhausted:
            break
        assert nxt is not None
        assert nxt.key not in heard, "radio repeated a track too soon"
        heard.add(nxt.key)
    assert station.pool_exhausted  # the small fake pool ran out


def test_radio_steer_different_discovers(station):
    station.start("lose my mind")
    station.steer("different")
    nxt = station.next_track()
    assert nxt is not None
    assert nxt.artist != "TI Blaze"  # a new voice, not the same one
    assert nxt.genre == "afrobeats"  # ... but in the same neighbourhood


def test_radio_steer_bad_direction_raises(station):
    with pytest.raises(ValueError):
        station.steer("sideways")


def test_radio_skip_advances_and_stop_ends(station):
    station.start("lose my mind")
    first = station.skip()
    assert first is not None and first.key != station.seed.key
    station.stop()
    assert not station.playing
    assert station.next_track() is None
    assert station.skip() is None


def test_radio_actions_are_play_commands(station):
    station.start("lose my mind")
    actions = station.actions()
    assert len(actions) == 4
    for label, cmd in actions:
        assert label and cmd.startswith("play radio ")


def test_radio_manager_isolates_chats():
    manager = radio_mod.RadioManager(search=_fake_search(_catalog()))
    a = manager.station_for("group-a")
    b = manager.station_for("group-b")
    a.start("lose my mind")
    assert b.playing is False
    assert manager.active_chats() == ["group-a"]
    assert manager.stop("group-a") is True
    assert manager.stop("group-a") is False
    assert manager.active_chats() == []


def test_radio_uses_personal_list_when_present():
    mine = [Track(title="My Saved Song", artist="TI Blaze",
                  genre="afrobeats", duration_s=205, source="library")]
    station = radio_mod.RadioStation(
        chat_id="me", search=_fake_search(_catalog()),
        personal_list=lambda: mine)
    station.start("lose my mind")
    pool = station._candidate_pool()
    assert any(t.title == "My Saved Song" for t in pool)


def test_radio_survives_dead_personal_list():
    def _boom():
        raise RuntimeError("list unavailable")
    station = radio_mod.RadioStation(
        chat_id="me", search=_fake_search(_catalog()),
        personal_list=_boom)
    assert station.start("lose my mind") is not None
    assert station.next_track() is not None


def test_similarity_score_direction():
    seed = Track(title="A", artist="X", genre="afrobeats",
                 duration_s=200)
    same = Track(title="B", artist="X", genre="afrobeats",
                 duration_s=200)
    other = Track(title="C", artist="Y", genre="afrobeats",
                  duration_s=200)
    assert radio_mod.similarity_score(seed, same) > \
        radio_mod.similarity_score(seed, other)
    assert radio_mod.similarity_score(seed, other,
                                      direction="different") > \
        radio_mod.similarity_score(seed, same, direction="different")


# -- identify -----------------------------------------------------------

def _tone_wav(path: Path, freq: float = 440.0,
              seconds: float = 2.0) -> None:
    import math
    samples = [int(12000 * math.sin(2 * math.pi * freq * i / 8000))
               for i in range(int(8000 * seconds))]
    write_mono_wav(str(path), samples, 8000)


def test_identify_unknown_tone_is_honest():
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "tone.wav"
        _tone_wav(wav)
        res = ident_mod.identify_audio(str(wav))
        assert res.ok is False
        assert res.stage in ("unmatched", "no_audio")
        assert res.track is None
        assert "couldn't" in res.text.lower() or "unknown" in res.text.lower()
        assert res.play_command() == ""


def test_identify_empty_path_is_honest():
    res = ident_mod.identify_audio("")
    assert res.ok is False
    assert res.stage == "no_audio"


def test_identify_local_hit_returns_track(monkeypatch):
    def _fake_recognize(path, **kwargs):
        return {"ok": True, "stage": "local",
                "text": "🎵 I know this one — TI Blaze — Lose My Mind",
                "receipt": {"artist": "TI Blaze",
                            "title": "Lose My Mind"},
                "artist": "TI Blaze", "title": "Lose My Mind",
                "reason": ""}
    monkeypatch.setattr("nomorals.audio.songrecon.recognize",
                        _fake_recognize)
    res = ident_mod.identify_audio("/tmp/whatever.wav")
    assert res.ok is True
    assert res.stage == "local"
    assert res.track is not None
    assert res.track.artist == "TI Blaze"
    assert res.track.title == "Lose My Mind"
    assert res.play_command() == "/play Lose My Mind — TI Blaze"


def test_identify_hum_returns_hypotheses_not_a_track(monkeypatch):
    def _fake_recognize(path, **kwargs):
        return {"ok": True, "stage": "melodic",
                "text": "🎶 no recording match — but the melody "
                        "points to enrolled work(s):",
                "receipt": {}, "artist": "", "title": "",
                "reason": ""}
    monkeypatch.setattr("nomorals.audio.songrecon.recognize",
                        _fake_recognize)
    monkeypatch.setattr(
        "nomorals.audio.melodic.match_melody_db",
        lambda path, **kw: {"ok": True, "hypotheses": [
            {"title": "Lose My Mind", "artist": "TI Blaze"}]})
    res = ident_mod.identify_audio("/tmp/hum.wav")
    assert res.ok is True
    assert res.stage == "melodic"
    assert res.is_hypothesis_only
    assert res.track is None  # a hum is never an identification
    assert res.hypotheses == ["Lose My Mind — TI Blaze"]
    assert res.play_command() == ""


def test_identify_never_raises_on_garbage():
    res = ident_mod.identify_audio("/tmp/does-not-exist.wav")
    assert res.ok is False
    assert res.track is None
