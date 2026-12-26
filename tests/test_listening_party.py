"""Tests for the listening-party audio layer.

Ported from feat/listening-party (2026-12-11), unchanged — the
party's audio layer (resolve → deliver, auto-advance, skip,
radio as the auto-DJ inside the party, DJ Request fulfilment)
now lives on this branch, and these tests pin it here.
The party is extended, not replaced: ``Party``/``PartyManager``
gain real audio (resolve → deliver), auto-advance, skip, radio as
the auto-DJ inside the party, and DJ Request fulfilment.  All
network and chat delivery is faked — a fake resolver stands in
for unified search + downloader, a fake deliver hook stands in
for the gateway — so no test needs credentials or a live chat.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nomorals.community.parties import (  # noqa: E402
    PartyManager,
    PartyStore,
    control_party,
    party_buttons,
)
from nomorals.media.playback import PlaybackEngine  # noqa: E402
from nomorals.music import radio as radio_mod  # noqa: E402
from nomorals.music import tools as music_tools  # noqa: E402
from nomorals.music.track import Track  # noqa: E402
from nomorals.storage.db import Database  # noqa: E402

# -- fakes -------------------------------------------------------------------

def _catalog() -> list[Track]:
    return [
        Track(title="Lose My Mind", artist="TI Blaze",
              album="El Major", genre="afrobeats", duration_s=200,
              source="spotify"),
        Track(title="Try Me", artist="TI Blaze",
              album="El Major", genre="afrobeats", duration_s=190,
              source="soundcloud"),
        Track(title="Calm Down", artist="Rema",
              album="Rave & Roses", genre="afrobeats", duration_s=220,
              source="spotify"),
        Track(title="Essence", artist="Wizkid",
              album="Made in Lagos", genre="afrobeats", duration_s=250,
              source="spotify"),
    ]


def _fake_search(catalog: list[Track]):
    def search(query: str, limit: int) -> list[Track]:
        q = (query or "").lower()
        out = [t for t in catalog
               if q in t.artist.lower() or q in t.genre.lower()
               or q in t.album.lower() or q in t.title.lower()]
        return out[:limit]
    return search


class FakeAudio:
    """Resolver + deliver hooks that record every call."""

    def __init__(self, missing: set[str] | None = None) -> None:
        self.missing = {m.lower() for m in (missing or set())}
        self.resolved: list[str] = []
        self.delivered: list[tuple[str, str]] = []

    def resolve(self, query: str) -> dict[str, Any] | None:
        self.resolved.append(query)
        q = query.lower()
        # Title match first — an artist-only query must never
        # resolve to a different song by the same artist.
        for track in _catalog():
            if track.title.lower() in q:
                if track.title.lower() in self.missing:
                    return None
                return {"path": f"/tmp/fake-audio/{track.title}.mp3",
                        "title": track.title, "artist": track.artist,
                        "duration": float(track.duration_s),
                        "source": track.source}
        for track in _catalog():
            if track.artist.lower() in q:
                if track.title.lower() in self.missing:
                    return None
                return {"path": f"/tmp/fake-audio/{track.title}.mp3",
                        "title": track.title, "artist": track.artist,
                        "duration": float(track.duration_s),
                        "source": track.source}
        return None

    def deliver(self, path: str, caption: str) -> bool:
        self.delivered.append((path, caption))
        return True


@pytest.fixture()
def manager(tmp_path: Path):
    audio = FakeAudio()
    mgr = PartyManager(
        store=PartyStore(tmp_path / "parties"),
        audio_resolver=audio.resolve,
        deliver_audio=audio.deliver,
        radio_search=_fake_search(_catalog()),
    )
    mgr._audio = audio  # type: ignore[attr-defined]
    return mgr


def _live_party(mgr: PartyManager, group: str = "telegram:-1001"):
    party = mgr.create_party(group, "Friday Party", time.time() + 60,
                             host="host1", theme="afrobeats")
    assert party is not None
    assert mgr.start_party(party)
    return party


# -- request → resolve → deliver --------------------------------------------

def test_request_next_delivers_real_audio(manager: PartyManager) -> None:
    party = _live_party(manager)
    track = manager.request_track(party, "alice", "Lose My Mind")
    assert track is not None
    played = manager.next_track(party)
    assert played is not None
    assert played["audio_path"] == "/tmp/fake-audio/Lose My Mind.mp3"
    assert played["artist"] == "TI Blaze"
    assert played["duration_s"] == 200
    assert manager._audio.delivered == [
        ("/tmp/fake-audio/Lose My Mind.mp3", "🎵 Lose My Mind — TI Blaze")]
    assert party.current_track is not None
    assert party.playing_since > 0


def test_unresolvable_track_is_skipped_honestly(manager: PartyManager) -> None:
    manager._audio.missing = {"lose my mind"}
    party = _live_party(manager)
    manager.request_track(party, "alice", "Lose My Mind")
    manager.request_track(party, "bob", "Calm Down")
    played = manager.next_track(party)
    assert played is not None
    assert played["title"] == "Calm Down"
    assert any("lose my mind" in f.lower() for f in party.failures)


def test_no_resolver_means_title_only_not_a_crash(manager: PartyManager) -> None:
    bare = PartyManager(store=manager.store)
    party = _live_party(bare)
    bare.request_track(party, "alice", "Lose My Mind")
    played = bare.next_track(party)
    assert played is not None
    assert "audio_path" not in played
    assert any("no audio resolver" in m for m in party.outbox)


# -- auto-advance + skip ------------------------------------------------------

def test_advance_if_due_uses_duration(manager: PartyManager) -> None:
    party = _live_party(manager)
    manager.request_track(party, "alice", "Lose My Mind")
    manager.request_track(party, "bob", "Calm Down")
    manager.next_track(party)
    assert party.current_track["title"] == "Lose My Mind"
    # Not due yet: 100s into a 200s track.
    assert manager.advance_if_due(
        party, now=party.playing_since + 100) is None
    assert party.current_track["title"] == "Lose My Mind"
    # Due: past duration + grace.
    nxt = manager.advance_if_due(
        party, now=party.playing_since + 200 + 6)
    assert nxt is not None
    assert nxt["title"] == "Calm Down"


def test_no_duration_never_auto_advances(manager: PartyManager) -> None:
    party = _live_party(manager)
    manager.request_track(party, "alice", "Lose My Mind")
    manager.next_track(party)
    assert party.current_track is not None
    party.current_track["duration_s"] = 0
    assert manager.advance_if_due(
        party, now=party.playing_since + 10 ** 6) is None


def test_skip_advances_and_is_not_a_failure(manager: PartyManager) -> None:
    party = _live_party(manager)
    manager.request_track(party, "alice", "Lose My Mind")
    manager.request_track(party, "bob", "Calm Down")
    manager.next_track(party)
    skipped = manager.skip_track(party, "alice")
    assert skipped is not None
    assert skipped["title"] == "Calm Down"
    assert party.failures == []


# -- votes + DJ Request priority ----------------------------------------------

def test_vote_ordering_highest_votes_first(manager: PartyManager) -> None:
    party = _live_party(manager)
    a = manager.request_track(party, "alice", "Lose My Mind")
    b = manager.request_track(party, "bob", "Calm Down")
    assert a and b
    manager.vote_track(party, "carol", b["id"])
    manager.vote_track(party, "dave", b["id"])
    manager.vote_track(party, "carol", a["id"])
    played = manager.next_track(party)
    assert played is not None
    assert played["title"] == "Calm Down"


def test_dj_token_jumps_the_queue(manager: PartyManager) -> None:
    party = _live_party(manager)
    manager.request_track(party, "alice", "Lose My Mind")
    manager.request_track(party, "bob", "Calm Down")
    manager.vote_track(party, "carol", party.queue[1]["id"])
    manager.vote_track(party, "dave", party.queue[1]["id"])
    # Carol buys a DJ Request: her next request jumps the queue.
    assert manager.store.grant_dj_token(party.group_id, "carol") == 1
    hot = manager.request_track(party, "carol", "Essence")
    assert hot is not None and hot["priority"] is True
    assert manager.store.dj_token_count(party.group_id, "carol") == 0
    played = manager.next_track(party)
    assert played is not None
    assert played["title"] == "Essence"


def test_priority_request_flag(manager: PartyManager) -> None:
    party = _live_party(manager)
    manager.request_track(party, "alice", "Lose My Mind")
    hot = manager.request_track(party, "bob", "Calm Down", priority=True)
    assert hot is not None and hot["priority"] is True
    played = manager.next_track(party)
    assert played is not None
    assert played["title"] == "Calm Down"


# -- radio as the auto-DJ inside the party -------------------------------------

def test_radio_keeps_playing_after_queue_empties(manager: PartyManager) -> None:
    party = _live_party(manager)
    manager.request_track(party, "alice", "Lose My Mind")
    # Queue is non-empty, so radio_start only arms the radio (None).
    assert manager.radio_start(party, "Lose My Mind") is None
    assert party.radio_on is True
    # The queue had one track; play it, then the radio takes over.
    played = manager.next_track(party)
    assert played is not None
    assert played["title"] == "Lose My Mind"
    assert party.radio_on is True
    nxt = manager.next_track(party)
    assert nxt is not None
    assert nxt.get("radio") is True
    assert nxt["title"] in ("Try Me", "Calm Down", "Essence")
    assert manager._audio.delivered, "radio pick must be delivered"


def test_radio_start_unknown_seed_is_honest(manager: PartyManager) -> None:
    party = _live_party(manager)
    assert manager.radio_start(party, "zzzz no such song") is None
    assert party.radio_on is False


def test_radio_stop_and_steer(manager: PartyManager) -> None:
    party = _live_party(manager)
    manager.radio_start(party, "Lose My Mind")
    assert party.radio_on is True
    assert manager.radio_steer(party, "different") is True
    assert party.radio_direction == "different"
    assert manager.radio_stop(party) is True
    assert party.radio_on is False
    assert manager.radio_stop(party) is False
    assert manager.radio_steer(party, "like") is False


def test_party_radio_persists_across_reload(manager: PartyManager,
                                            tmp_path: Path) -> None:
    party = _live_party(manager)
    manager.radio_start(party, "Lose My Mind")
    reloaded = PartyStore(tmp_path / "parties").get(
        party.group_id, party.id)
    assert reloaded is not None
    assert reloaded.radio_on is True
    assert reloaded.radio_seed == "Lose My Mind"


# -- party buttons --------------------------------------------------------------

def test_party_buttons_match_the_display(manager: PartyManager) -> None:
    party = _live_party(manager)
    rows = party_buttons(party)
    flat = [cmd for row in rows for (_label, cmd) in row]
    assert "party skip" in flat and "party show" in flat
    assert "party radio off" not in flat  # radio is off
    manager.radio_start(party, "Lose My Mind")
    rows = party_buttons(party)
    flat = [cmd for row in rows for (_label, cmd) in row]
    assert "party radio off" in flat
    assert "party radio different" in flat


# -- control surface --------------------------------------------------------------

def _group_chat():
    return SimpleNamespace(platform="telegram", chat_id="-1001",
                           kind="group", thread_id="", key="telegram:-1001")


def _text(result: Any) -> str:
    """A control reply as text (buttoned replies carry .text)."""
    if isinstance(result, str):
        return result
    return str(getattr(result, "text", result))


def test_control_party_skip_and_radio_status(tmp_path: Path) -> None:
    ctx = SimpleNamespace(
        settings=SimpleNamespace(community_dir=str(tmp_path)))
    chat = _group_chat()
    assert "is on" in _text(control_party(
        "new Friday | afrobeats in 1h", context=ctx, chat=chat,
        sender_id="host1"))
    assert "LIVE" in _text(control_party(
        "start", context=ctx, chat=chat, sender_id="host1"))
    assert "Queued" in _text(control_party(
        "request Lose My Mind", context=ctx, chat=chat,
        sender_id="alice"))
    assert "radio is off" in _text(control_party(
        "radio status", context=ctx, chat=chat, sender_id="alice"))
    assert "already off" in _text(control_party(
        "radio off", context=ctx, chat=chat, sender_id="alice"))


def test_control_party_request_uses_live_store(tmp_path: Path) -> None:
    ctx = SimpleNamespace(
        settings=SimpleNamespace(community_dir=str(tmp_path)))
    chat = _group_chat()
    control_party("new Friday | afrobeats in 1h", context=ctx, chat=chat,
                  sender_id="host1")
    control_party("start", context=ctx, chat=chat, sender_id="host1")
    out = _text(control_party("request Calm Down", context=ctx, chat=chat,
                              sender_id="bob"))
    assert "Queued" in out and "Calm Down" in out


# -- shared radio manager ---------------------------------------------------------

def test_shared_radio_manager_is_one_per_process() -> None:
    a = radio_mod.shared_radio_manager()
    b = radio_mod.shared_radio_manager()
    assert a is b
    s1 = a.station_for("telegram:-1001")
    s2 = b.station_for("telegram:-1001")
    assert s1 is s2
    s3 = a.station_for("telegram:-1002")
    assert s3 is not s1


def test_music_radio_tool_drives_the_shared_station() -> None:
    fns: dict[str, Any] = {}

    def register(name: str, **kw: Any):
        def deco(fn: Any) -> Any:
            fns[name] = fn
            return fn
        return deco

    registry = SimpleNamespace(
        context=SimpleNamespace(settings=SimpleNamespace()),
        register=register)
    music_tools.register(registry)
    assert "music_radio" in fns
    radio = fns["music_radio"]
    out = radio(command="status", chat_id="tool-test-chat")
    assert out["ok"] is True and out["playing"] is False
    out = radio(command="stop", chat_id="tool-test-chat")
    assert out["ok"] is True and out["was_playing"] is False
    out = radio(command="skip", chat_id="tool-test-chat")
    assert out["ok"] is False  # radio is off — honest, not a fake play


# -- per-chat playback queue ------------------------------------------------------

def _playback_context():
    root = tempfile.mkdtemp(prefix="party_playback_")
    db = Database(":memory:")
    db.migrate()
    ctx = SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=root),
        db=db, tools=None, router=None, gateway=None)
    ctx._root = root
    return ctx


def test_media_queue_migration_adds_chat_id() -> None:
    db = Database(":memory:")
    db.migrate()
    cols = [r["name"] for r in db.query(
        "PRAGMA table_info(media_queue)")]
    assert "chat_id" in cols


def test_playback_queue_is_per_chat() -> None:
    ctx = _playback_context()
    try:
        eng = PlaybackEngine(ctx)
        a = Path(ctx._root) / "a.mp3"
        b = Path(ctx._root) / "b.mp3"
        a.write_bytes(b"fake-audio")
        b.write_bytes(b"fake-audio")
        eng.add(str(a), title="song A", chat_id="telegram:-1001")
        eng.add(str(b), title="song B", chat_id="telegram:-1002")
        assert [i["title"] for i in eng.queue("telegram:-1001")] == ["song A"]
        assert [i["title"] for i in eng.queue("telegram:-1002")] == ["song B"]
        # Clearing Group A's queue leaves Group B's alone.
        eng.clear("telegram:-1001")
        assert eng.queue("telegram:-1001") == []
        assert [i["title"] for i in eng.queue("telegram:-1002")] == ["song B"]
        # The global view still sees the legacy rows.
        assert len(eng.queue()) == 1
    finally:
        shutil.rmtree(ctx._root, True)
