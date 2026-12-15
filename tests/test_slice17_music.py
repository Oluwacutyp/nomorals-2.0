"""Slice 17 — music: radio steering memory survives a restart (C1),
plus probe-verification of the earlier rounds' music claims (C2):
MP3.pm wired + first in the pinned order, and health-aware failover
in play_via_registry.
"""

import json
from types import SimpleNamespace

import pytest

from nomorals.music.radio import (
    RadioManager, RadioStation, default_radio_state_path)
from nomorals.music.track import Track


def _pool():
    return [
        Track(title="Lose My Mind", artist="TI Blaze", genre="afrobeats",
              source="mp3pm", source_id="1"),
        Track(title="Calm Down", artist="Rema", genre="afrobeats",
              source="mp3pm", source_id="2"),
        Track(title="Essence", artist="Wizkid", genre="afrobeats",
              source="mp3pm", source_id="3"),
        Track(title="Sability", artist="Ayra Starr", genre="afrobeats",
              source="mp3pm", source_id="4"),
        Track(title="Blinding Lights", artist="The Weeknd", genre="pop",
              source="mp3pm", source_id="5"),
        Track(title="Blue in Green", artist="Miles Davis", genre="jazz",
              source="mp3pm", source_id="6"),
    ]


def _search(query, limit=8):
    # Fake search: the seed query resolves to the pool's first track;
    # every other query returns the whole pool (dedup happens in the
    # station). Mirrors the real contract fn(query, limit) -> [Track].
    pool = _pool()
    if "lose" in (query or "").lower():
        return [pool[0]] + pool[1:]
    return list(pool)


# ── C1: radio persistence ────────────────────────────────────────────


def test_radio_station_survives_manager_restart(tmp_path):
    state = tmp_path / "music-radio.json"
    first = RadioManager(search=_search, state_path=state)
    station = first.station_for("chat-1")
    seed = station.start("lose my mind")
    assert seed is not None and seed.title == "Lose My Mind"
    station.steer("different")
    station.set_theme("afrobeats")
    nxt = station.next_track()
    assert nxt is not None and nxt.key != seed.key
    assert state.exists()
    heard = list(station.history)
    assert len(heard) == 2

    second = RadioManager(search=_search, state_path=state)
    restored = second.station_for("chat-1")
    assert restored.playing is True
    assert restored.seed is not None
    assert restored.seed.title == "Lose My Mind"
    assert restored.direction == "different"
    assert restored.theme == "afrobeats"
    assert restored.history == heard
    assert restored.current is not None
    assert restored.current.title == nxt.title
    # The no-repeat memory survived: the next pick is unheard.
    following = restored.next_track()
    assert following is not None
    assert following.key not in heard


def test_radio_persistence_stopped_station_keeps_history(tmp_path):
    state = tmp_path / "music-radio.json"
    first = RadioManager(search=_search, state_path=state)
    station = first.station_for("chat-2")
    station.start("lose my mind")
    station.next_track()
    station.stop()
    assert station.playing is False
    assert len(station.history) == 2

    second = RadioManager(search=_search, state_path=state)
    restored = second.station_for("chat-2")
    assert restored.playing is False
    assert len(restored.history) == 2
    assert "chat-2" not in second.active_chats()


def test_radio_corrupt_state_starts_empty_and_quarantines(tmp_path):
    state = tmp_path / "music-radio.json"
    state.write_text("{not json", encoding="utf-8")
    manager = RadioManager(search=_search, state_path=state)
    assert manager.active_chats() == []
    assert manager.station_for("chat-1").history == []
    quarantined = list(tmp_path.glob("music-radio.json.corrupt-*"))
    assert len(quarantined) == 1


def test_radio_memory_only_writes_nothing(tmp_path):
    manager = RadioManager(search=_search, state_path="")
    assert manager.state_path is None
    station = manager.station_for("chat-1")
    station.start("lose my mind")
    assert list(tmp_path.iterdir()) == []


def test_default_radio_state_path(monkeypatch, tmp_path):
    monkeypatch.delenv("NM_MUSIC_RADIO_STATE", raising=False)
    monkeypatch.delenv("NM_HOME", raising=False)
    assert default_radio_state_path() is None
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    assert default_radio_state_path() == (
        tmp_path / "data" / "music-radio.json")
    monkeypatch.setenv("NM_MUSIC_RADIO_STATE", "off")
    assert default_radio_state_path() is None
    monkeypatch.setenv("NM_MUSIC_RADIO_STATE", str(tmp_path / "custom.json"))
    assert default_radio_state_path() == tmp_path / "custom.json"


def test_radio_station_round_trips_through_dict():
    station = RadioStation(chat_id="c", search=_search)
    station.start("lose my mind")
    station.steer("different")
    station.set_theme("afrobeats")
    station.next_track()
    data = station.to_dict()
    assert json.loads(json.dumps(data)) == data
    restored = RadioStation.from_dict(data, search=_search)
    assert restored.chat_id == "c"
    assert restored.seed.title == "Lose My Mind"
    assert restored.direction == "different"
    assert restored.theme == "afrobeats"
    assert restored.history == station.history
    with pytest.raises(ValueError):
        RadioStation.from_dict({"nope": True})


# ── C2: probe-verification (no new feature, pin the claims) ──────────


def test_mp3pm_registered_and_first_in_pinned_order():
    from nomorals.music.search import SOURCE_PRIORITY
    from nomorals.music_sources.registry import all_sources, by_id

    mp3pm = by_id("mp3pm")
    assert mp3pm is not None
    assert mp3pm.name == "MP3.pm"
    assert mp3pm.auth == "none"
    assert mp3pm.api is True
    assert "MP3" in mp3pm.formats
    assert "verified live 2026-11-20" in mp3pm.notes
    # First among direct-download sources: library (already owned) and
    # exact-identity sources (spotify, soundcloud) rank above it by
    # design — the "MP3.pm first" pin is within the download group.
    assert SOURCE_PRIORITY.index("mp3pm") == 3
    assert SOURCE_PRIORITY[3:5] == ("mp3pm", "mp3juice")
    assert any(s.id == "mp3pm" for s in all_sources())


class _FakeRegistry:
    """Minimal media-registry stand-in for the bridge's calls."""

    def __init__(self, down=()):
        self._rows = []
        self._down = set(down)

    def register(self, desc):
        self._rows.append(desc)
        return True

    def all(self):
        return list(self._rows)

    def health_for(self, desc):
        return "dead" if desc.domain in self._down else "healthy"

    def is_active(self, desc):
        return desc.domain not in self._down

    def score(self, desc):
        return 0.0 if desc.domain in self._down else 1.0

    def stats_for(self, desc):
        return {"ok": 0, "fail": 1 if desc.domain in self._down else 0}


def _play(*, registry, search_fn=None, source_id=None):
    from nomorals.music_sources.downloader import DownloadResult
    from nomorals.music_sources.play import play_via_registry

    def _stub_download(source, query):
        # Plan-only stub: no network, and action="checkout" so the
        # chain records no play outcome against the fake registry.
        return DownloadResult(
            source_id=source.id, licence=source.licence,
            downloaded=False, action="checkout",
            detail="test stub — no fetch", attempted=False)

    return play_via_registry(
        "lose my mind", registry=registry,
        search_fn=search_fn, source_id=source_id,
        download_fn=_stub_download)


def test_play_failover_skips_stood_down_source():
    from nomorals.music_sources.registry_bridge import (
        ensure_music_sources, is_source_usable, music_domain)

    down = _FakeRegistry(down={music_domain("mp3pm")})
    ensure_music_sources(down)
    assert is_source_usable(down, "mp3pm") is False
    assert is_source_usable(down, "mp3juice_fr") is True
    # Search names the stood-down source first, then a usable one:
    # the chain must fail over, not die on the first candidate.
    out = _play(
        registry=down,
        search_fn=lambda q: [
            {"source_id": "mp3pm"},
            {"source_id": "mp3juice_fr"},
        ])
    assert out.source_id == "mp3juice_fr", out


def test_play_explicit_stood_down_source_fails_fast_with_health():
    down = _FakeRegistry(down={"music-source:mp3pm"})
    out = _play(registry=down, source_id="mp3pm")
    assert out.status == "error"
    assert "not usable" in out.detail
    assert "dead" in out.detail
