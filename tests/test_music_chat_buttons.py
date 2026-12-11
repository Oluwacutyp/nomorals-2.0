"""Chat wiring for the music buttons + personal list + play L flows.

Covers the handlers added on top of the already-tested core logic
(ambiguous modes, mylist store, album sources): the track-button
taps through /play, the reply-to /save + /mylist commands, shuffle /
play of a personal list, and /play L order / variant / list / pick /
album-button flows.  The core logic lives in
tests/test_music_ambiguous.py, tests/test_music_mylist.py and
tests/test_play_album_ext.py; these tests prove the chat layer
actually reaches it.
"""

from types import SimpleNamespace

import pytest

from nomorals.media.play_album import Album, AlbumTrack
from nomorals.music.mylist import PersonalListStore, TrackMessageRegistry


# ── harness (same shape as tests/test_gapfix_playalbum.py) ──────────

@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    from nomorals.media import download_failures as _df

    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    _df.clear_failures()
    yield
    _df.clear_failures()


class _FakeGateway:
    """Records sends/files/edits; plays the adapter for edit verbs."""

    def __init__(self):
        self.sent = []
        self.files = []
        self.edits = []
        self._n = 0

    def send(self, platform, chat, text, **kw):
        self._n += 1
        self.sent.append((platform, chat, text))
        return SimpleNamespace(ok=True, platform=platform,
                               message_id=f"m{self._n}")

    def send_file(self, platform, target, path, caption="", kind=None,
                  **kw):
        self.files.append((platform, target, path, caption))
        return SimpleNamespace(ok=True, platform=platform,
                               message_id="f1")

    def _adapter_for(self, platform):
        return self

    def edit_message(self, chat, message_id, text, *, buttons=None):
        self.edits.append((str(message_id), text))
        return {"ok": True}

    def edit_progress(self, chat, message_id, text):
        self.edits.append((str(message_id), text))
        return {"ok": True}


class _FakeEngine:
    """PlaybackEngine stand-in: enqueue only, no playback, no network."""

    def __init__(self):
        self.queued = []

    def _enqueue(self, path, kind, title, artist="", duration=0.0):
        item = {"index": len(self.queued), "path": path, "kind": kind,
                "title": title, "artist": artist, "duration": duration}
        self.queued.append(item)
        return dict(item)

    def queue(self):
        return list(self.queued)

    def remove(self, idx):
        return self.queued.pop(idx)["title"]

    def play(self, index=0):
        if not self.queued:
            return {"status": "empty"}
        return {"status": "playing",
                "current": self.queued[index]["title"],
                "backend": "fake"}


def _handler():
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    rt = RuntimeMediaMixin.__new__(RuntimeMediaMixin)
    rt.context = SimpleNamespace()
    rt.gateway = _FakeGateway()
    return rt


def _chat(chat_id="12345"):
    chat = SimpleNamespace(platform="telegram", chat_id=chat_id,
                           key=f"telegram:{chat_id}")
    return chat


def _collect_job(chat_key, title, timeout=10.0):
    from nomorals.core.jobs import shared_registry

    snaps = shared_registry().list(
        labels={"owner": "play", "chat": chat_key, "title": title})
    assert snaps, f"no play job for {chat_key}/{title}"
    job = shared_registry().collect(snaps[-1]["id"], timeout=timeout)
    assert job is not None and job.done(), "job did not finish"
    return job


def _candidates():
    """Three versions of one title, three distinct artists."""
    from nomorals.music.track import track_key

    rows = [
        {"title": "Lose My Mind", "artist": "TI Blaze",
         "source": "mp3pm", "duration": 149.9, "score": 0.95,
         "popularity": 9000, "url": "https://mp3.pm/ti-blaze"},
        {"title": "Lose My Mind", "artist": "Eminem",
         "source": "youtube", "duration": 271.0, "score": 0.90,
         "popularity": 8000, "url": "https://yt/e"},
        {"title": "Lose My Mind", "artist": "Dean Lewis",
         "source": "deezer", "duration": 201.0, "score": 0.88,
         "popularity": 7000, "url": "https://deezer/dl"},
    ]
    for row in rows:
        row["key"] = track_key(row["title"], row["artist"])
    return rows


def _track_record(rt, chat_key, candidates=None):
    """Store a track record like a delivered song would, return token."""
    cands = candidates if candidates is not None else _candidates()
    return rt._play_store_track_record(
        "Lose My Mind", "TI Blaze", "Lose My Mind", "mp3pm",
        "https://mp3.pm/ti-blaze", 149.9, candidates=cands,
        chat_key=chat_key)


def _engine(monkeypatch):
    engine = _FakeEngine()
    monkeypatch.setattr("nomorals.media.playback.PlaybackEngine",
                        lambda context: engine)
    return engine


# ── track buttons ───────────────────────────────────────────────────

def test_nextver_button_plays_the_next_version(monkeypatch):
    rt = _handler()
    rt._ref_from_key = lambda key: _chat("9001")
    _engine(monkeypatch)
    token = _track_record(rt, "telegram:9001")
    seen: dict[str, str] = {}

    def _fallthrough(engine, first_item, fallbacks, merged, chat,
                     match=None, query="", **kw):
        seen["title"] = str(first_item.get("title") or "")
        seen["artist"] = str(first_item.get("artist") or "")
        # The real fall-through sends the file; the fake stands in.
        rt.gateway.files.append(
            ("telegram", "telegram:9001", "fake-path", seen["title"]))
        return f"🎵 {seen['title']} — {seen['artist']}", True

    rt._play_send_with_fallthrough = _fallthrough
    out = rt._control_play(f"nextver {token}", chat_key="telegram:9001")
    assert out == ""  # the ack already posted
    _collect_job("telegram:9001", "Lose My Mind — Eminem")
    # The record's song is TI Blaze; Next moves to the next version.
    assert seen == {"title": "Lose My Mind", "artist": "Eminem"}
    assert rt.gateway.files, "no file was sent for the next version"


def test_discover_button_does_not_repeat_the_top_hit(monkeypatch):
    rt = _handler()
    rt._ref_from_key = lambda key: _chat("9002")
    _engine(monkeypatch)
    token = _track_record(rt, "telegram:9002")
    # The chat just heard the top hit — discovery must rotate away.
    from nomorals.music.ambiguous import RecentPlays

    RecentPlays.default(None).record(
        "telegram:9002",
        {"title": "Lose My Mind", "artist": "TI Blaze"})
    seen: dict[str, str] = {}

    def _fallthrough(engine, first_item, fallbacks, merged, chat,
                     match=None, query="", **kw):
        seen["artist"] = str(first_item.get("artist") or "")
        # The real fall-through sends the file; the fake stands in.
        rt.gateway.files.append(
            ("telegram", "telegram:9002", "fake-path", seen["artist"]))
        return "🎵 sent", True

    rt._play_send_with_fallthrough = _fallthrough
    out = rt._control_play(f"discover {token}", chat_key="telegram:9002")
    assert out == ""
    # The job title is the picked version's display; it is not TI Blaze.
    job = _collect_job("telegram:9002", "Lose My Mind — Eminem") \
        if seen.get("artist") == "Eminem" else None
    if job is None:
        job = _collect_job("telegram:9002", "Lose My Mind — Dean Lewis")
    assert seen["artist"] in ("Eminem", "Dean Lewis")
    assert rt.gateway.files


def test_allver_button_shows_every_version(monkeypatch):
    rt = _handler()
    rt._ref_from_key = lambda key: _chat("9003")
    _engine(monkeypatch)
    token = _track_record(rt, "telegram:9003")
    out = rt._control_play(f"allver {token}", chat_key="telegram:9003")
    # The pick-list stylises names (𝒯ℐ ℬ𝓁𝒶𝓏ℯ), so the versions are
    # told apart by their durations and sources, not plain text.
    assert "reply with the number" in out
    assert "pick:" in out
    assert "2:29" in out  # TI Blaze version
    assert "4:31" in out  # Eminem version
    assert "3:21" in out  # Dean Lewis version
    assert "YouTube" in out
    assert "Deezer" in out


def test_expired_track_button_is_honest(monkeypatch):
    rt = _handler()
    rt._ref_from_key = lambda key: _chat("9004")
    _engine(monkeypatch)
    out = rt._control_play("nextver deadbeef", chat_key="telegram:9004")
    assert "ran out" in out
    assert "/play" in out


def test_save_button_saves_directly_when_no_preview(monkeypatch):
    rt = _handler()
    rt._ref_from_key = lambda key: _chat("9005")
    _engine(monkeypatch)
    monkeypatch.setattr("nomorals.music.mylist.preview_for",
                        lambda track: {"ok": False,
                                       "reason": "no preview"})
    token = _track_record(rt, "telegram:9005")
    out = rt._control_play(f"save {token}", chat_key="telegram:9005",
                           owner_key="alice")
    assert "saved to your list" in out
    assert "Lose My Mind" in out
    store = PersonalListStore.default(None)
    assert store.count("alice") == 1
    entry = store.list("alice")[0]
    assert entry["track"]["artist"] == "TI Blaze"


def test_saveconfirm_and_saveskip_answer_the_preview(monkeypatch):
    rt = _handler()
    rt._ref_from_key = lambda key: _chat("9006")
    _engine(monkeypatch)
    token = _track_record(rt, "telegram:9006")
    out = rt._control_play(f"saveconfirm {token}",
                           chat_key="telegram:9006", owner_key="alice")
    assert "saved to your list" in out
    assert PersonalListStore.default(None).count("alice") == 1
    out = rt._control_play(f"saveskip {token}", chat_key="telegram:9006",
                           owner_key="alice")
    assert "skipped" in out
    assert PersonalListStore.default(None).count("alice") == 1


def test_preview_button_with_no_preview_is_honest(monkeypatch):
    rt = _handler()
    rt._ref_from_key = lambda key: _chat("9007")
    _engine(monkeypatch)
    monkeypatch.setattr("nomorals.music.mylist.preview_for",
                        lambda track: {"ok": False,
                                       "reason": "no preview"})
    token = _track_record(rt, "telegram:9007")
    out = rt._control_play(f"preview {token}", chat_key="telegram:9007")
    assert "no preview" in out
    assert "Save" in out


# ── reply-to personal list ──────────────────────────────────────────

def _reply_message(reply_to, sender="alice"):
    return SimpleNamespace(sender=sender, sender_id="", reply_to=reply_to,
                           chat=_chat("9010"))


def test_reply_save_adds_to_the_replying_users_list(monkeypatch):
    rt = _handler()
    monkeypatch.setattr("nomorals.music.mylist.preview_for",
                        lambda track: {"ok": False,
                                       "reason": "no preview"})
    TrackMessageRegistry.register(
        "telegram:9010", "m1",
        {"title": "Lose My Mind", "artist": "TI Blaze",
         "source": "mp3pm", "path": "https://mp3.pm/ti-blaze",
         "duration_s": 149.9})
    out = rt._control_mylist("add", chat_key="telegram:9010",
                             message=_reply_message("m1", "alice"))
    assert "saved to your list" in out
    store = PersonalListStore.default(None)
    assert store.count("alice") == 1
    assert store.count("bob") == 0


def test_personal_lists_are_per_user_not_per_group(monkeypatch):
    rt = _handler()
    monkeypatch.setattr("nomorals.music.mylist.preview_for",
                        lambda track: {"ok": False,
                                       "reason": "no preview"})
    TrackMessageRegistry.register(
        "telegram:9010", "m1",
        {"title": "Lose My Mind", "artist": "TI Blaze",
         "source": "mp3pm", "path": "", "duration_s": 149.9})
    TrackMessageRegistry.register(
        "telegram:9010", "m2",
        {"title": "Stan", "artist": "Eminem",
         "source": "youtube", "path": "", "duration_s": 404.0})
    rt._control_mylist("add", chat_key="telegram:9010",
                       message=_reply_message("m1", "alice"))
    rt._control_mylist("add", chat_key="telegram:9010",
                       message=_reply_message("m2", "bob"))
    alice = rt._control_mylist("", chat_key="telegram:9010",
                               message=_reply_message("", "alice"))
    bob = rt._control_mylist("", chat_key="telegram:9010",
                             message=_reply_message("", "bob"))
    assert "Lose My Mind" in alice
    assert "Stan" not in alice
    assert "Stan" in bob
    assert "Lose My Mind" not in bob


def test_mylist_remove_by_reply_and_by_number(monkeypatch):
    rt = _handler()
    monkeypatch.setattr("nomorals.music.mylist.preview_for",
                        lambda track: {"ok": False,
                                       "reason": "no preview"})
    TrackMessageRegistry.register(
        "telegram:9010", "m1",
        {"title": "Lose My Mind", "artist": "TI Blaze",
         "source": "mp3pm", "path": "", "duration_s": 149.9})
    TrackMessageRegistry.register(
        "telegram:9010", "m2",
        {"title": "Stan", "artist": "Eminem",
         "source": "youtube", "path": "", "duration_s": 404.0})
    rt._control_mylist("add", chat_key="telegram:9010",
                       message=_reply_message("m1", "alice"))
    rt._control_mylist("add", chat_key="telegram:9010",
                       message=_reply_message("m2", "alice"))
    out = rt._control_mylist("remove", chat_key="telegram:9010",
                             message=_reply_message("m1", "alice"))
    assert "removed" in out
    assert PersonalListStore.default(None).count("alice") == 1
    out = rt._control_mylist("remove 1", chat_key="telegram:9010",
                             message=_reply_message("", "alice"))
    assert "removed" in out
    assert PersonalListStore.default(None).count("alice") == 0


def test_reply_to_unknown_message_is_honest():
    rt = _handler()
    out = rt._control_mylist("add", chat_key="telegram:9010",
                             message=_reply_message("old-message",
                                                    "alice"))
    assert "reply /save" in out
    assert "older than a day" in out


# ── shuffle / play of the personal list ─────────────────────────────

def _seed_list(tmp_path, user="alice"):
    store = PersonalListStore.default(None)
    files = []
    for i, (title, artist) in enumerate(
            [("Lose My Mind", "TI Blaze"), ("Stan", "Eminem")], 1):
        path = tmp_path / f"song{i}.mp3"
        path.write_bytes(b"fake-audio")
        files.append(str(path))
        store.add(user, {"title": title, "artist": artist,
                         "source": "mp3pm", "path": str(path),
                         "duration_s": 120.0})
    return files


def test_mylist_shuffle_sends_one_track_no_repeat(monkeypatch, tmp_path):
    rt = _handler()
    rt._ref_from_key = lambda key: _chat("9011")
    _engine(monkeypatch)
    files = _seed_list(tmp_path)
    msg = SimpleNamespace(sender="alice", sender_id="", reply_to="",
                          chat=_chat("9011"))
    out = rt._control_mylist("shuffle", chat_key="telegram:9011",
                             message=msg)
    assert out == ""
    _collect_job("telegram:9011", "your list (shuffled)")
    assert len(rt.gateway.files) == 1
    first = rt.gateway.files[0][2]
    assert first in files
    out = rt._control_mylist("shuffle", chat_key="telegram:9011",
                             message=msg)
    assert out == ""
    _collect_job("telegram:9011", "your list (shuffled)")
    assert len(rt.gateway.files) == 2
    # No repeats until the list is exhausted.
    assert rt.gateway.files[1][2] != first
    assert rt.gateway.files[1][2] in files


def test_mylist_play_sends_in_order(monkeypatch, tmp_path):
    rt = _handler()
    rt._ref_from_key = lambda key: _chat("9012")
    _engine(monkeypatch)
    files = _seed_list(tmp_path)
    msg = SimpleNamespace(sender="alice", sender_id="", reply_to="",
                          chat=_chat("9012"))
    out = rt._control_mylist("play", chat_key="telegram:9012",
                             message=msg)
    assert out == ""
    _collect_job("telegram:9012", "your list")
    assert [f[2] for f in rt.gateway.files] == files


def test_mylist_shuffle_empty_list_is_honest(monkeypatch):
    rt = _handler()
    rt._ref_from_key = lambda key: _chat("9013")
    _engine(monkeypatch)
    msg = SimpleNamespace(sender="alice", sender_id="", reply_to="",
                          chat=_chat("9013"))
    out = rt._control_mylist("shuffle", chat_key="telegram:9013",
                             message=msg)
    assert out == ""
    job = _collect_job("telegram:9013", "your list (shuffled)")
    assert job is not None
    assert rt.gateway.files == []
    assert any("empty" in text for _p, _c, text in rt.gateway.sent) \
        or any("empty" in text for _m, text in rt.gateway.edits)


# ── play L flows ────────────────────────────────────────────────────

def _album_result():
    return SimpleNamespace(
        album=Album(title="Alpha", artist="Test Artist", source="itunes",
                    source_id="11", kind="album", track_count=3),
        tracks=[AlbumTrack(number=1, title="First Song"),
                AlbumTrack(number=2, title="Second Song"),
                AlbumTrack(number=3, title="Third Song")],
        error="")


def test_play_L_list_mode_lists_albums(monkeypatch):
    rt = _handler()
    rt._ref_from_key = lambda key: _chat("9020")
    _engine(monkeypatch)
    monkeypatch.setattr(
        "nomorals.media.play_album.list_albums",
        lambda artist, **kw: [
            Album(title="Alpha", artist="Test Artist", source="itunes",
                  source_id="11", kind="album", year=2020),
            Album(title="Beta", artist="Test Artist", source="deezer",
                  source_id="22", kind="album", year=2021)])
    out = rt._control_play("L list Test Artist", chat_key="telegram:9020")
    assert "1. Alpha (2020)" in out
    assert "2. Beta (2021)" in out
    assert "/play L pick" in out


def test_play_L_pick_plays_the_chosen_album(monkeypatch):
    rt = _handler()
    rt._ref_from_key = lambda key: _chat("9021")
    _engine(monkeypatch)
    monkeypatch.setattr(
        "nomorals.media.play_album.list_albums",
        lambda artist, **kw: [
            Album(title="Alpha", artist="Test Artist", source="itunes",
                  source_id="11", kind="album", track_count=3),
            Album(title="Beta", artist="Test Artist", source="deezer",
                  source_id="22", kind="album", track_count=2)])
    monkeypatch.setattr(
        "nomorals.media.play_album.album_tracks",
        lambda album, **kw: _album_result().tracks)
    calls: list[str] = []
    rt._play_album_track = \
        lambda e, a, t, c, variant="": (calls.append(t), "🎵 " + t)[1] \
        and (f"🎵 {t}", True)
    out = rt._control_play("L list Test Artist", chat_key="telegram:9021")
    token = out.split("/play L pick ")[1].split()[0]
    out = rt._control_play(f"L pick {token} 2", chat_key="telegram:9021")
    assert out == ""
    _collect_job("telegram:9021", "album: Beta")
    assert calls == ["First Song", "Second Song", "Third Song"]
    assert any("Beta" in t for _p, _c, t in rt.gateway.sent)


def test_play_L_variant_renders_every_track_in_that_variant(monkeypatch):
    rt = _handler()
    rt._ref_from_key = lambda key: _chat("9022")
    _engine(monkeypatch)
    monkeypatch.setattr(
        "nomorals.media.play_album.find_album_for_artist",
        lambda artist, **kw: _album_result())
    variants: list[str] = []
    rt._play_album_track = \
        lambda e, a, t, c, variant="": (variants.append(variant),
                                       (f"🎵 {t}", True))[1]
    out = rt._control_play("L Test Artist reverb",
                           chat_key="telegram:9022")
    assert out == ""
    _collect_job("telegram:9022", "album: Test Artist")
    assert variants == ["reverb", "reverb", "reverb"]
    assert any("reverb version" in t
               for _p, _c, t in rt.gateway.sent)


def test_play_L_albumnext_button_picks_another_album(monkeypatch):
    rt = _handler()
    rt._ref_from_key = lambda key: _chat("9023")
    _engine(monkeypatch)
    monkeypatch.setattr(
        "nomorals.media.play_album.find_album_for_artist",
        lambda artist, **kw: SimpleNamespace(
            album=Album(title="Gamma", artist="Test Artist",
                        source="deezer", source_id="33", kind="album",
                        track_count=1),
            tracks=[AlbumTrack(number=1, title="Only Song")],
            error=""))
    rt._play_album_track = \
        lambda e, a, t, c, variant="": (f"🎵 {t}", True)
    token = rt._play_store_album_record(
        "Test Artist",
        Album(title="Alpha", artist="Test Artist", source="itunes",
              source_id="11", kind="album", track_count=3),
        "in-order", "", chat_key="telegram:9023")
    assert token
    out = rt._control_play(f"albumnext {token}", chat_key="telegram:9023")
    assert out == ""
    _collect_job("telegram:9023", "album: Test Artist")
    assert any("Gamma" in t for _p, _c, t in rt.gateway.sent)


def test_play_L_albumver_button_re_renders_same_album(monkeypatch):
    rt = _handler()
    rt._ref_from_key = lambda key: _chat("9024")
    _engine(monkeypatch)
    monkeypatch.setattr(
        "nomorals.media.play_album.album_tracks",
        lambda album, **kw: _album_result().tracks)
    variants: list[str] = []
    rt._play_album_track = \
        lambda e, a, t, c, variant="": (variants.append(variant),
                                       (f"🎵 {t}", True))[1]
    token = rt._play_store_album_record(
        "Test Artist",
        Album(title="Alpha", artist="Test Artist", source="itunes",
              source_id="11", kind="album", track_count=3),
        "in-order", "", chat_key="telegram:9024")
    out = rt._control_play(f"albumver {token} slowed",
                           chat_key="telegram:9024")
    assert out == ""
    _collect_job("telegram:9024", "album: Alpha")
    assert variants == ["slowed", "slowed", "slowed"]
    assert any("slowed version" in t
               for _p, _c, t in rt.gateway.sent)


def test_play_L_combo_variant_is_one_registered_variant(monkeypatch):
    # "slowed + reverb" is a first-class variant in the canonical
    # registry (varispeed + reverb chain), not two variants — the
    # album renders in the combo, every track, and the artist name
    # is clean (the album was found).
    rt = _handler()
    rt._ref_from_key = lambda key: _chat("9025")
    _engine(monkeypatch)
    monkeypatch.setattr(
        "nomorals.media.play_album.find_album_for_artist",
        lambda artist, **kw: _album_result())
    variants: list[str] = []
    rt._play_album_track = \
        lambda e, a, t, c, variant="": (variants.append(variant),
                                       (f"🎵 {t}", True))[1]
    out = rt._control_play("L Test Artist slowed + reverb",
                           chat_key="telegram:9025")
    assert out == ""
    _collect_job("telegram:9025", "album: Test Artist")
    assert variants == ["slowed + reverb"] * 3
    assert any("slowed + reverb version" in t
               for _p, _c, t in rt.gateway.sent)
