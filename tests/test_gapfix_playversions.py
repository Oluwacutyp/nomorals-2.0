"""Failing-first tests for the /play full scope (gapfix171).

1. Version BUTTONS on every delivered song (/play and /download):
   Reverb / Nightcore / Slowed / Sped up ride the file; a tap fetches
   that version source-first or renders it with the DSP chain.
2. ``/play R <song>`` — the original plus 2-3 versions, all sent.
   A normal /play sends ONLY the song (no versions unasked).
3. ``/play L`` is stuck on one album: the pick must be genuinely
   random (never the same album twice in a row for one artist), the
   album list must actually hold the artist's albums, and the tracks
   are sent SHUFFLED, not in fixed album order.
"""

import json
import math
import random
import time
import wave
from array import array
from types import SimpleNamespace
from unittest import mock

import pytest

from nomorals.media.play_album import (
    Album,
    AlbumResult,
    AlbumTrack,
    find_album_for_artist,
    search_albums,
)
from nomorals.media.resolver import ResolvedAudio

_RT_LOGGER = "nomorals.agents.partner.runtime_media"


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    from nomorals.media import download_failures as _df

    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    _df.clear_failures()
    yield
    _df.clear_failures()


@pytest.fixture(autouse=True)
def _clear_last_album():
    import nomorals.media.play_album as _pa

    # The dict exists only once the L fix lands; pre-fix there is
    # nothing to clear and the tests must still run (and fail).
    store = getattr(_pa, "_LAST_PICKED_BY_ARTIST", None)
    if store is not None:
        store.clear()
    yield
    if store is not None:
        store.clear()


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
                  buttons=None, **kw):
        self.files.append((platform, target, path, caption, buttons))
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


def _handler(chat=None):
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    rt = RuntimeMediaMixin.__new__(RuntimeMediaMixin)
    rt.context = SimpleNamespace()
    rt.gateway = _FakeGateway()
    if chat is not None:
        rt._ref_from_key = lambda key: chat
    return rt


def _chat(chat_id="12345"):
    chat = mock.Mock()
    chat.platform = "telegram"
    chat.chat_id = chat_id
    chat.key = f"telegram:{chat_id}"
    return chat


def _collect_play_job(chat_key, title, timeout=30.0):
    from nomorals.core.jobs import shared_registry

    deadline = time.monotonic() + timeout
    snaps = []
    while time.monotonic() < deadline:
        snaps = shared_registry().list(
            labels={"owner": "play", "chat": chat_key, "title": title})
        if snaps:
            break
        time.sleep(0.05)
    assert snaps, f"no play job for {chat_key}/{title}"
    job = shared_registry().collect(snaps[-1]["id"], timeout=timeout)
    assert job is not None and job.done(), \
        f"job never finished: {job.status if job else None}"
    return job


def _yt_res(title="Nightmares To Dreams", artist="Meek Mill"):
    return ResolvedAudio(
        ok=True, path_or_url="https://www.youtube.com/watch?v=abcdefghijk",
        title=title, artist=artist, kind="youtube",
        source_name="YouTube", downloadable=True,
        attempts=["youtube-search — ok (1)"])


def _yt_cand(title="Nightmares To Dreams", artist="Meek Mill",
             path="https://www.youtube.com/watch?v=abcdefghijk"):
    return ResolvedAudio(
        ok=True, path_or_url=path, title=title, artist=artist,
        kind="youtube", source_name="YouTube", downloadable=True)


def _engine_with_download(download_fn):
    engine = mock.Mock()
    engine._enqueue.side_effect = lambda p, k, t, **kw: {
        "kind": k, "path": p, "title": t,
        "artist": kw.get("artist", ""), "duration": kw.get("duration", 0.0)}
    engine.queue.return_value = []
    engine.download.side_effect = download_fn
    return engine


def _wav_file(tmp_path, name="song.wav", seconds=2.0, sr=22050):
    """A real mono WAV (sine) the DSP chain can render."""
    from nomorals.audio.dsp import write_mono_wav

    n = int(sr * seconds)
    try:
        import numpy as np

        t = np.arange(n, dtype=float) / sr
        samples = array("d", (0.5 * np.sin(2.0 * np.pi * 440.0 * t)).tolist())
    except ImportError:
        samples = array("d", [0.0]) * n
        for i in range(n):
            samples[i] = 0.5 * math.sin(2.0 * math.pi * 440.0 * i / sr)
    path = str(tmp_path / name)
    write_mono_wav(path, samples, sr)
    return path


def _wav_seconds(path):
    with wave.open(path, "rb") as w:
        return w.getnframes() / float(w.getframerate())


def _send_song(rt, engine, tmp_path, title="Nightmares To Dreams",
               artist="Meek Mill"):
    """One /play-style delivery through _play_send_in_chat_result."""
    wav = _wav_file(tmp_path)
    engine.download.side_effect = lambda item: {
        "ok": True, "path": wav, "title": item.get("title", "audio")}
    item = {"kind": "youtube",
            "path": "https://www.youtube.com/watch?v=abcdefghijk",
            "title": title, "artist": artist, "duration": 0.0}
    return rt._play_send_in_chat_result(engine, item, _chat())


def _version_buttons(files_entry):
    """The keyboard riding a delivered file, or None."""
    return files_entry[4]


def _button_token(files_entry, version):
    for row in (_version_buttons(files_entry) or []):
        for _label, data in row:
            if data.endswith(" " + version):
                return data.split()[2]
    return None


# ── 1. version buttons on a delivered song ────────────────────────────


def test_play_delivery_carries_four_version_buttons(tmp_path):
    rt = _handler(_chat())
    engine = _engine_with_download(lambda item: {"ok": True, "path": ""})
    text, sent = _send_song(rt, engine, tmp_path)
    assert sent is True
    assert len(rt.gateway.files) == 1
    keyboard = _version_buttons(rt.gateway.files[0])
    assert keyboard, "the delivered song must carry version buttons"
    labels = [label for row in keyboard for label, _data in row]
    # The four version buttons lead; lyrics/download/save rows
    # ride the same keyboard now.
    assert labels[:4] == ["Reverb", "Nightcore", "Slowed", "Sped up"]
    assert "📜 Lyrics" in labels
    for row in keyboard:
        for _label, data in row:
            assert len(data.encode("utf-8")) <= 47, data
    version_data = [data for row in keyboard for _l, data in row
                    if data.startswith("play ver ")]
    assert len(version_data) == 4
    # The token resolves to THIS song — the tap never re-derives it.
    token = _button_token(rt.gateway.files[0], "reverb")
    assert token
    record = rt._play_version_record(token)
    assert record is not None
    assert record["title"] == "Nightmares To Dreams"
    assert record["artist"] == "Meek Mill"
    # Surfaces without buttons still get the typed grammar, named.
    caption = rt.gateway.files[0][3]
    assert "/play" in caption and "reverb" in caption.lower()


def test_version_button_tap_delivers_sourced_version(tmp_path):
    rt = _handler(_chat())
    engine = _engine_with_download(lambda item: {"ok": True, "path": ""})
    _send_song(rt, engine, tmp_path)
    token = _button_token(rt.gateway.files[0], "reverb")
    assert token
    reverb_cand = _yt_cand(
        title="Nightmares To Dreams (Reverb Version)",
        path="https://www.youtube.com/watch?v=reverbver1")
    with mock.patch("nomorals.media.resolver.SourceResolver") as SR, \
            mock.patch("nomorals.media.playback.PlaybackEngine",
                       return_value=engine):
        SR.return_value.search_candidates_detailed.return_value = (
            [reverb_cand], ["youtube-search — ok (1)"])
        out = rt._control_play(f"ver {token} reverb", "chat-key")
        assert out == ""
        # The mocks must stay live until the job finishes — the worker
        # re-imports the resolver per version call, and a mock that
        # expires mid-job sends the worker at the real network.
        job = _collect_play_job(
            "chat-key", "Nightmares To Dreams (reverb version)")
    assert job.result["sent"] is True
    assert len(rt.gateway.files) == 2
    caption = rt.gateway.files[1][3]
    # The caption is what proves source-first: a render says
    # "rendered", a pull says "pulled from".
    assert "reverb version" in caption.lower()
    assert "pulled from" in caption.lower()


def test_version_button_tap_renders_when_no_source_version(tmp_path):
    rt = _handler(_chat())
    wav = _wav_file(tmp_path)

    def _dl(item):
        if item.get("kind") == "file":
            return {"ok": True, "path": item["path"],
                    "title": item.get("title", "audio")}
        return {"ok": True, "path": wav,
                "title": item.get("title", "audio")}

    engine = _engine_with_download(_dl)
    _send_song(rt, engine, tmp_path)
    # _send_song installs its own plain-WAV download mock; put the
    # file-aware one back so the render itself is what goes out.
    engine.download.side_effect = _dl
    token = _button_token(rt.gateway.files[0], "nightcore")
    assert token
    orig = _yt_cand()

    def _detailed(query, *args, **kwargs):
        if "nightcore" in str(query):
            return [], []
        return [orig], ["youtube-search — ok (1)"]

    with mock.patch("nomorals.media.resolver.SourceResolver") as SR, \
            mock.patch("nomorals.media.playback.PlaybackEngine",
                       return_value=engine):
        SR.return_value.search_candidates_detailed.side_effect = _detailed
        out = rt._control_play(f"ver {token} nightcore", "chat-key")
        assert out == ""
        # The mocks must stay live until the job finishes (see above).
        job = _collect_play_job(
            "chat-key", "Nightmares To Dreams (nightcore version)")
    assert job.result["sent"] is True
    assert len(rt.gateway.files) == 2
    sent_path = rt.gateway.files[1][2]
    caption = rt.gateway.files[1][3]
    assert "nightcore" in caption.lower()
    assert "rendered" in caption.lower()
    assert "nightcore" in sent_path.lower()
    assert sent_path != wav
    # Nightcore is tempo-up: the render is SHORTER than the original.
    assert _wav_seconds(sent_path) < _wav_seconds(wav) * 0.9


def test_version_button_expired_token_is_honest():
    rt = _handler(_chat())
    with mock.patch("nomorals.media.playback.PlaybackEngine",
                    return_value=mock.Mock()):
        out = rt._control_play("ver deadbeef reverb", "chat-key")
    assert "ran out" in out
    assert "reverb" in out.lower()


# ── 2. /play R — original + versions ──────────────────────────────────


def _r_mocks(tmp_path, engine):
    """search_candidates_detailed side effect for the R flow: the
    reverb and nightcore versions exist as uploads; slowed does not
    (render fallback); the plain query sweep returns the original."""
    reverb_cand = _yt_cand(
        title="Nightmares To Dreams (Reverb Version)",
        path="https://www.youtube.com/watch?v=reverbver1")
    nightcore_cand = _yt_cand(
        title="Nightmares To Dreams (Nightcore)",
        path="https://www.youtube.com/watch?v=nightcore1")
    orig = _yt_cand()

    def _detailed(query, *args, **kwargs):
        q = str(query)
        if "reverb version" in q:
            return [reverb_cand], ["youtube-search — ok (1)"]
        if "nightcore" in q:
            return [nightcore_cand], ["youtube-search — ok (1)"]
        if "slowed" in q:
            return [], []
        return [orig], ["youtube-search — ok (1)"]

    return _detailed


def test_play_R_sends_original_plus_versions(tmp_path):
    rt = _handler(_chat())
    wav = _wav_file(tmp_path)

    def _dl(item):
        if item.get("kind") == "file":
            return {"ok": True, "path": item["path"],
                    "title": item.get("title", "audio")}
        return {"ok": True, "path": wav,
                "title": item.get("title", "audio")}

    engine = _engine_with_download(_dl)
    with mock.patch("nomorals.media.resolver.SourceResolver") as SR, \
            mock.patch("nomorals.media.playback.PlaybackEngine",
                       return_value=engine):
        SR.return_value.resolve.return_value = _yt_res()
        SR.return_value.search_candidates_detailed.side_effect = (
            _r_mocks(tmp_path, engine))
        out = rt._control_play("R nightmares to dreams", "chat-key")
        assert out == ""
        # The mocks must stay live until the job finishes (see above).
        job = _collect_play_job("chat-key", "Nightmares To Dreams")
    assert job.result["sent"] is True
    # The original first, then the versions, each labelled.
    assert len(rt.gateway.files) == 4
    # The caption is a card now (decorative header first); the
    # title line itself carries no version label on the original.
    caption = rt.gateway.files[0][3]
    assert "Nightmares To Dreams" in caption
    # The original is not labelled a version (the hint row naming
    # the version buttons is not a version label).
    assert "reverb version" not in caption.lower()
    assert "nightcore version" not in caption.lower()
    assert "slowed version" not in caption.lower()
    assert "reverb version" in rt.gateway.files[1][3].lower()
    assert "pulled from" in rt.gateway.files[1][3].lower()
    assert "nightcore version" in rt.gateway.files[2][3].lower()
    assert "pulled from" in rt.gateway.files[2][3].lower()
    assert "slowed" in rt.gateway.files[3][3].lower()
    assert "rendered" in rt.gateway.files[3][3].lower()
    # Slowed is tempo-down: the render is LONGER than the original.
    assert _wav_seconds(rt.gateway.files[3][2]) > _wav_seconds(wav) * 1.1


def test_normal_play_sends_only_the_song(tmp_path):
    """No versions unasked: a plain /play is just the song."""
    rt = _handler(_chat())
    wav = _wav_file(tmp_path)
    engine = _engine_with_download(
        lambda item: {"ok": True, "path": wav,
                      "title": item.get("title", "audio")})
    with mock.patch("nomorals.media.resolver.SourceResolver") as SR, \
            mock.patch("nomorals.media.playback.PlaybackEngine",
                       return_value=engine):
        SR.return_value.resolve.return_value = _yt_res()
        SR.return_value.search_candidates_detailed.return_value = (
            [_yt_cand()], ["youtube-search — ok (1)"])
        out = rt._control_play("nightmares to dreams", "chat-key")
        assert out == ""
        job = _collect_play_job("chat-key", "Nightmares To Dreams")
    assert job.result["sent"] is True
    assert len(rt.gateway.files) == 1


def test_play_R_version_failures_skip_without_blocking_original(tmp_path):
    rt = _handler(_chat())
    wav = _wav_file(tmp_path)
    engine = _engine_with_download(
        lambda item: {"ok": True, "path": wav,
                      "title": item.get("title", "audio")})
    with mock.patch("nomorals.media.resolver.SourceResolver") as SR, \
            mock.patch("nomorals.media.playback.PlaybackEngine",
                       return_value=engine), \
            mock.patch("nomorals.audio.edit.apply_fx",
                       side_effect=RuntimeError("no ffmpeg")):
        SR.return_value.resolve.return_value = _yt_res()
        SR.return_value.search_candidates_detailed.return_value = (
            [], [])
        out = rt._control_play("R nightmares to dreams", "chat-key")
        assert out == ""
        # The mocks must stay live until the job finishes (see above).
        job = _collect_play_job("chat-key", "Nightmares To Dreams")
    assert job.result["sent"] is True
    assert len(rt.gateway.files) == 1
    assert "Nightmares To Dreams" in rt.gateway.files[0][3]


# ── /download deliveries ──────────────────────────────────────────────


def test_download_audio_delivery_carries_version_buttons(tmp_path):
    from nomorals.media.downloader import FetchMediaResult

    rt = _handler(_chat())
    wav = _wav_file(tmp_path)
    res = FetchMediaResult(ok=True, path=wav, title="Nightmares To Dreams",
                           kind="audio")
    with mock.patch("nomorals.media.downloader.fetch_media",
                    return_value=res):
        text, sent = rt._download_produce(
            "https://example.com/song.mp3", True, _chat())
    assert sent is True
    assert len(rt.gateway.files) == 1
    keyboard = _version_buttons(rt.gateway.files[0])
    assert keyboard
    labels = [label for row in keyboard for label, _data in row]
    assert labels == ["Reverb", "Nightcore", "Slowed", "Sped up",
                      "📜 Lyrics", "⬇️ Download", "🎬 Lyric video"]
    token = _button_token(rt.gateway.files[0], "slowed")
    assert token
    record = rt._play_version_record(token)
    assert record is not None
    assert record["title"] == "Nightmares To Dreams"


def test_download_video_delivery_has_no_version_buttons(tmp_path):
    from nomorals.media.downloader import FetchMediaResult

    rt = _handler(_chat())
    wav = _wav_file(tmp_path)
    res = FetchMediaResult(ok=True, path=wav, title="Some Video",
                           kind="video")
    with mock.patch("nomorals.media.downloader.fetch_media",
                    return_value=res):
        text, sent = rt._download_produce(
            "https://example.com/video.mp4", False, _chat())
    assert sent is True
    assert len(rt.gateway.files) == 1
    # A video delivery carries format buttons (720p/audio/gif/
    # re-fetch), never the song version buttons.
    keyboard = _version_buttons(rt.gateway.files[0]) or []
    labels = [label for row in keyboard for label, _data in row]
    assert not ({"Reverb", "Nightcore", "Slowed", "Sped up"}
                & set(labels))
    assert not any(data.startswith("play ver ")
                   for row in keyboard for _l, data in row)


# ── 3. /play L — the stuck album ──────────────────────────────────────


def _album_payload(albums):
    """Canned iTunes search payload for [(title, artist), ...]."""
    return {"results": [
        {"wrapperType": "collection", "collectionName": title,
         "artistName": artist, "trackCount": 3, "collectionId": i + 1}
        for i, (title, artist) in enumerate(albums)]}


def _lookup_payload(tracks):
    return {"results": [
        {"wrapperType": "track", "trackName": title, "trackNumber": i + 1}
        for i, title in enumerate(tracks)]}


def _canned_fetcher(albums, tracks):
    """url -> str: search returns the albums, lookup the track list."""
    search = json.dumps(_album_payload(albums))
    lookup = json.dumps(_lookup_payload(tracks))

    def fetch(url):
        if "search?" in url:
            return search
        if "lookup?" in url:
            return lookup
        return "{}"

    return fetch


_THREE_ALBUMS = [("Album A", "Test Artist"), ("Album B", "Test Artist"),
                 ("Album C", "Test Artist")]
_TRACKS = ["Song One", "Song Two", "Song Three", "Song Four"]


def test_L_repeated_picks_differ():
    fetch = _canned_fetcher(_THREE_ALBUMS, _TRACKS)
    # Same seed twice: the old code draws the same album both times.
    a1 = find_album_for_artist("Test Artist", fetcher=fetch,
                               rng=random.Random(0))
    a2 = find_album_for_artist("Test Artist", fetcher=fetch,
                               rng=random.Random(0))
    assert a1.album is not None and a2.album is not None
    assert a1.album.title != a2.album.title, \
        "the second /play L must not repeat the album just played"
    # Six calls, default randomness: never the same twice in a row,
    # and more than one album across the run.
    picked = [find_album_for_artist("Test Artist", fetcher=fetch).album.title
              for _ in range(6)]
    assert len(set(picked)) >= 2
    assert all(picked[i] != picked[i + 1] for i in range(len(picked) - 1))


def test_L_search_asks_for_fifty_albums():
    seen = []

    def fetch(url):
        seen.append(url)
        return json.dumps(_album_payload(_THREE_ALBUMS))

    search_albums("Test Artist", fetcher=fetch)
    assert seen, "the search must hit iTunes"
    assert "limit=50" in seen[0], \
        "a 25-result cap truncates the album list to singles — " \
        "Juice WRLD's Death Race for Love never appears in it"


def test_L_tracks_are_shuffled_not_album_order(tmp_path):
    rt = _handler(_chat())
    engine = mock.Mock()
    album = Album(title="Album A", artist="Test Artist", source="itunes",
                  source_id="1", kind="album", track_count=4)
    result = AlbumResult(
        album=album,
        tracks=[AlbumTrack(number=i + 1, title=t)
                for i, t in enumerate(_TRACKS)])
    sent_order = []

    def _fake_track(e, a, t, c, variant=""):
        sent_order.append(t)
        return "ok", True

    rt._play_album_track = _fake_track
    with mock.patch(
            "nomorals.media.play_album.find_album_for_artist",
            return_value=result), \
            mock.patch.object(random, "shuffle",
                              lambda xs: xs.reverse()):
        # Shuffle is opt-in now (/play L <artist> shuffle); the
        # shuffled order path is what this pin exercises.
        text, sent = rt._play_album_send(
            engine, "Test Artist", _chat(), order="shuffled")
    assert sent is True
    assert sent_order == list(reversed(_TRACKS)), \
        "tracks must go out shuffled, not in fixed album order"


def test_L_single_album_still_works():
    fetch = _canned_fetcher([("Only Album", "Solo Artist")], _TRACKS)
    result = find_album_for_artist("Solo Artist", fetcher=fetch)
    assert result.album is not None
    assert result.album.title == "Only Album"
    assert [t.title for t in result.tracks] == _TRACKS
    again = find_album_for_artist("Solo Artist", fetcher=fetch)
    assert again.album.title == "Only Album"
