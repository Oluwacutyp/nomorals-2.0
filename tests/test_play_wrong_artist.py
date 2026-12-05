"""Wrong-artist identity (owner report 2026-12-04): /play lose my mind
by ti blaze serves a wrong artist from SoundCloud and never tries other
sources. The real SoundCloud results for the exact search_q the /play
path sends ("ti blaze lose my mind", api-v2, fetched 2026-12-05) include
several tracks whose TITLE is the requested one while their ARTIST field
(uploader) names someone else — and today's match gate calls them
confident, because the artist half is satisfied by a token anywhere in
title ∪ artist.

Pinned here:
- the gate VETOES a candidate whose artist field contradicts the
  requested artist (the re-upload shape: Deezy Blaze, A.Ti, Nayeli
  Blaze — real SoundCloud tracks, permalinks below), while an empty
  artist field keeps the title-evidence fallback and a same-artist
  variant ("T.I BLAZE", "lil khaid" vs "Khaid") stays confident;
- the verdict REJECTS a file whose artist tag names a different artist
  than requested — a cover is pick-list material, never auto-delivery
  as the original — while a tagless file and a real-artist tag still
  verify;
- the resolver chain does NOT stop at a non-confident SoundCloud hit
  when the request parsed a title/artist: Audiomack's correct track
  wins, and without a parsed match today's first-hit behaviour is
  unchanged;
- the fall-through never attempts a confident-wrong-artist SoundCloud
  candidate: it serves the correct Audiomack track instead;
- audio downloads carry title/artist tags (FFmpegMetadata /
  --embed-metadata) so the verdict has tags to judge.
"""

from __future__ import annotations

import subprocess
from types import SimpleNamespace
from unittest import mock

import pytest

# ── real SoundCloud api-v2 results for search_q "ti blaze lose my mind"
# (the exact string /play sends; fetched 2026-12-05, limit=5). Only the
# fields summarize_track reads are kept.
SC_RAW_TOP5 = [
    {"id": 1676805831, "title": "Lose My Mind", "user": {"username": "tiLLie"},
     "duration": 30000, "policy": "SNIP", "streamable": True,
     "permalink_url": "https://soundcloud.com/whoistillie/lose-my-mind-2"},
    {"id": 987552445, "title": "Lose My Mind", "user": {"username": "tiLLie"},
     "duration": 186052, "policy": "MONETIZE", "streamable": True,
     "permalink_url": "https://soundcloud.com/whoistillie/losemymind"},
    {"id": 1944521243, "title": "Lose My Mind", "user": {"username": "A.Ti"},
     "duration": 360983, "policy": "MONETIZE", "streamable": True,
     "permalink_url": "https://soundcloud.com/alexivanovati/lose-my-mind"},
    {"id": 100185350,
     "title": "Lose My Mind Remix Ft. Yung Phantom yung blaze and young jeezy",
     "user": {"username": "Nick Harvey 12"}, "duration": 181410,
     "policy": "MONETIZE", "streamable": True,
     "permalink_url": "https://soundcloud.com/nick-harvey-13/lose-my-mind-remix-ft-yung"},
    {"id": 2311296842, "title": "BEST OF AFROBEATS 2026 MIX (Dhamiano - African Accent 21)",
     "user": {"username": "Dhamiano"}, "duration": 2792353,
     "policy": "MONETIZE", "streamable": True,
     "permalink_url": "https://soundcloud.com/dhamiano/aa21"},
]

# The sweep's next two (limit=8, same fetch): the primary proof
# candidate. Deezy Blaze's track is a different recording (2010,
# "Produced by GonZo", off "Up In The Air" — its own description),
# not the 2025 T.I. Blaze track.
SC_RAW_DEEZY = {"id": 6260837, "title": "Lose My Mind",
                "user": {"username": "Deezy Blaze"}, "duration": 238953,
                "policy": "MONETIZE", "streamable": True,
                "permalink_url": "https://soundcloud.com/deezy-blaze/lose-my-mind"}
SC_RAW_NAYELI = {"id": 2177079087, "title": "Lose My Mind",
                 "user": {"username": "Nayeli Blaze"}, "duration": 65631,
                 "policy": "MONETIZE", "streamable": True,
                 "permalink_url": "https://soundcloud.com/nayeliblaze/lose-my-mind"}

Q_TITLE = "lose my mind"
Q_ARTIST = "ti blaze"

AM_URL = "https://audiomack.com/ti-blaze/song/lose-my-mind"


def _summarized(raw):
    from nomorals.connectors.soundcloud import SoundCloudConnector

    return SoundCloudConnector.summarize_track(raw)


@pytest.fixture(autouse=True)
def _isolated_failure_memory(tmp_path, monkeypatch):
    """The fall-through records wrong-file URLs in the durable
    failure memory (NM_HOME-resolved). Each test gets a fresh home."""
    from nomorals.media import download_failures

    monkeypatch.setenv("NM_HOME", str(tmp_path / "nmhome"))
    download_failures.clear_failures()
    yield
    download_failures.clear_failures()


# ── gate: the artist field is a veto, not a token pool ────────────────


def test_gate_vetoes_deezy_blaze():
    """The primary proof candidate: exact requested title, artist
    field "Deezy Blaze" — a different artist who happens to share
    the token "blaze". Today conf 1.000; must not be confident."""
    from nomorals.media.picklist import is_confident_match

    t = _summarized(SC_RAW_DEEZY)
    assert not is_confident_match(t["title"], t["artist"],
                                  Q_TITLE, Q_ARTIST)


def test_gate_vetoes_a_ti():
    """Passes today only because the uploader name "A.Ti" carries
    the single token "ti" — one shared token clears the 0.5 artist
    half. Must not be confident."""
    from nomorals.media.picklist import is_confident_match

    t = _summarized(SC_RAW_TOP5[2])
    assert not is_confident_match(t["title"], t["artist"],
                                  Q_TITLE, Q_ARTIST)


def test_gate_vetoes_nayeli_blaze():
    from nomorals.media.picklist import is_confident_match

    t = _summarized(SC_RAW_NAYELI)
    assert not is_confident_match(t["title"], t["artist"],
                                  Q_TITLE, Q_ARTIST)


def test_gate_keeps_title_carrying_artist():
    """CHANGED 2026-12-05 (owner report: the R1 veto blocked fan
    re-uploads of the correct song — "Sailor Song slowed - Gigi
    Perez" by lvnr.eclipsaudios). The re-upload shape in general:
    the TITLE carries the requested artist while the artist field
    names someone else entirely. That is the song, not a namesake
    — the veto now fires only when the title carries no trace of
    the requested artist (see test_gate_vetoes_deezy_blaze). The
    same shape also passes on YouTube today: 'T.I Blaze - Lose My
    Mind (Lyrics)' / 'Naijahotstars TV', conf 0.667."""
    from nomorals.media.picklist import is_confident_match

    assert is_confident_match("T.I Blaze - Lose My Mind (Lyrics)",
                              "Naijahotstars TV", Q_TITLE, Q_ARTIST)
    assert is_confident_match("T.I BLAZE – Lose My Mind",
                              "New Jamz", Q_TITLE, Q_ARTIST)


def test_gate_keeps_real_artist():
    """The correct track — Audiomack/LoadedHitz shape — stays
    confident: "T.I BLAZE" is the requested artist."""
    from nomorals.media.picklist import is_confident_match

    assert is_confident_match("Lose My Mind", "T.I BLAZE",
                              Q_TITLE, Q_ARTIST)


def test_gate_keeps_empty_artist_fallback():
    """A candidate with no artist field at all (YouTube's shape)
    keeps the title-evidence fallback — the veto only fires on a
    contradicting artist, never on an absent one: a title that
    carries the artist ("Khaid - WACKO PLAY ...") still counts.
    A title with no artist evidence anywhere is still not
    confident — the veto creates no confidence, it only removes it
    where the artist field contradicts."""
    from nomorals.media.picklist import is_confident_match

    assert is_confident_match("Khaid - WACKO PLAY (Visualizer)", "",
                              "WACKO PLAY", "Khaid")
    assert not is_confident_match("Lose My Mind", "", Q_TITLE, Q_ARTIST)


def test_gate_keeps_artist_variants():
    """Leniency guards: a prefix/suffix variant of the requested
    artist is not a contradiction ("lil khaid is still Khaid";
    a channel name carrying the artist)."""
    from nomorals.media.picklist import is_confident_match

    assert is_confident_match("WACKO PLAY", "lil khaid",
                              "WACKO PLAY", "Khaid")
    assert is_confident_match("Lose My Mind", "T.I Blaze_Music",
                              Q_TITLE, Q_ARTIST)


# ── verdict: a wrong-artist tag rejects, even with matching title ─────


def test_verdict_rejects_wrong_artist_tag():
    """The downloaded Deezy Blaze file, tagged, at its own length:
    duration corroborates (239s of 239s) and the title matches, but
    the artist tag names a different artist. Today 'verified' under
    the cover rule; must be rejected."""
    from nomorals.media.library import full_track_verdict

    with mock.patch("nomorals.media.library.read_metadata",
                    return_value={"duration": 238.953,
                                  "title": "Lose My Mind",
                                  "artist": "Deezy Blaze"}):
        state, why = full_track_verdict("/tmp/deezy.mp3", 238.953,
                                        expected_title="Lose My Mind",
                                        expected_artist="ti blaze")
    assert state == "rejected"
    assert "Deezy Blaze" in why


def test_verdict_rejects_wrong_artist_tag_real_file(tmp_path):
    """End to end on real bytes: a 5s MP3 tagged Lose My Mind /
    Deezy Blaze, expected at its own 5s — duration and title both
    pass, so only the artist tag can refuse it."""
    from nomorals.media.library import full_track_verdict

    ffmpeg = pytest.importorskip("shutil").which("ffmpeg")
    if not ffmpeg:
        pytest.skip("ffmpeg absent")
    out = tmp_path / "deezy.mp3"
    subprocess.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi",
                    "-i", "sine=frequency=440:duration=5", "-b:a", "32k",
                    "-metadata", "title=Lose My Mind",
                    "-metadata", "artist=Deezy Blaze", str(out)],
                   check=True, capture_output=True, timeout=120)
    state, _why = full_track_verdict(str(out), 5.0,
                                     expected_title="Lose My Mind",
                                     expected_artist="ti blaze")
    assert state == "rejected"


def test_verdict_keeps_real_artist_tag():
    """The correct file's tag ("T.I BLAZE") is the requested artist
    ("ti blaze") — punctuation/case variants agree, not contradict."""
    from nomorals.media.library import full_track_verdict

    with mock.patch("nomorals.media.library.read_metadata",
                    return_value={"duration": 151.0,
                                  "title": "Lose My Mind",
                                  "artist": "T.I BLAZE"}):
        state, _why = full_track_verdict("/tmp/right.mp3", 151.0,
                                         expected_title="Lose My Mind",
                                         expected_artist="ti blaze")
    assert state == "verified"


def test_verdict_keeps_absent_artist_tag():
    """No artist tag is absence of evidence, not a wrong file —
    duration still decides (the tagless SoundCloud download shape)."""
    from nomorals.media.library import full_track_verdict

    with mock.patch("nomorals.media.library.read_metadata",
                    return_value={"duration": 238.953,
                                  "title": "Lose My Mind",
                                  "artist": ""}):
        state, _why = full_track_verdict("/tmp/deezy.mp3", 238.953,
                                         expected_title="Lose My Mind",
                                         expected_artist="ti blaze")
    assert state == "verified"


# ── resolver chain: a non-confident hit does not stop the chain ───────


class _FakeSC:
    """The real SoundCloud adapter's shape, returning the real
    api-v2 top-5 for the live search_q."""

    def search_tracks(self, query, limit=5):
        return [_summarized(raw) for raw in SC_RAW_TOP5[:limit]]


def _resolver(monkeypatch, audiomack=True):
    from nomorals.media.resolver import ResolutionError, ResolvedAudio, SourceResolver

    res = SourceResolver(context=None, soundcloud=_FakeSC())

    def _blog(query, cls_name, kind):
        if audiomack and cls_name == "AudiomackSource":
            return ResolvedAudio(
                ok=True, path_or_url=AM_URL, title="Lose My Mind",
                artist="T.I BLAZE", duration=151.0, kind="audiomack",
                source_name="Audiomack search")
        raise ResolutionError(f"{kind}-search", "stubbed out")

    def _raise(strategy):
        def _fn(*args, **kwargs):
            raise ResolutionError(strategy, "stubbed out")
        return _fn

    monkeypatch.setattr(res, "_s_blog_search", _blog)
    for name in ("_s_workspace_scan", "_s_netnaija_search",
                 "_s_bandcamp_search", "_s_youtube_search",
                 "_s_youtube_music_search", "_s_archiveorg_search",
                 "_s_metadata_search", "_s_boomplay_search",
                 "_s_preview_search", "_s_spotify_search"):
        monkeypatch.setattr(res, name, _raise(name))
    return res


def test_chain_skips_nonconfident_soundcloud_hit(monkeypatch):
    """With a parsed (title, artist), the chain must not win on the
    non-confident SoundCloud hit (tiLLie, 186s): it keeps going and
    Audiomack's correct track wins. On base, resolve() takes no
    match argument at all."""
    res = _resolver(monkeypatch)
    out = res.resolve("ti blaze lose my mind",
                      match=(Q_TITLE, Q_ARTIST))
    assert out.ok
    assert out.kind == "audiomack"
    assert out.artist == "T.I BLAZE"
    assert out.title == "Lose My Mind"


def test_chain_without_match_keeps_first_hit(monkeypatch):
    """No parsed match (vague query / URL path) — today's behaviour:
    the first downloadable hit wins, tiLLie included."""
    res = _resolver(monkeypatch)
    out = res.resolve("ti blaze lose my mind")
    assert out.ok
    assert out.kind == "soundcloud"
    assert out.artist == "tiLLie"


def test_chain_falls_back_to_first_nonconfident(monkeypatch):
    """Nothing confident anywhere: the first non-confident hit is
    still returned (today's pick-list fallback), not a failure."""
    res = _resolver(monkeypatch, audiomack=False)
    out = res.resolve("ti blaze lose my mind",
                      match=(Q_TITLE, Q_ARTIST))
    assert out.ok
    assert out.kind == "soundcloud"
    assert out.artist == "tiLLie"


# ── fall-through: the wrong-artist candidate is never attempted ───────


def _handler():
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    rt = RuntimeMediaMixin.__new__(RuntimeMediaMixin)
    rt.context = SimpleNamespace()
    rt.gateway = mock.Mock()
    rt.gateway.send_file.return_value = SimpleNamespace(ok=True)
    return rt


def _chat(chat_id="12345"):
    chat = mock.Mock()
    chat.platform = "telegram"
    chat.chat_id = chat_id
    return chat


def _meta_for(path):
    if "ati" in path:
        return {"duration": 361.0, "title": "Lose My Mind",
                "artist": "A.Ti"}
    return {"duration": 151.0, "title": "Lose My Mind",
            "artist": "T.I BLAZE"}


def test_fallthrough_wrong_artist_serves_audiomack():
    """First item = the confident-wrong-artist SoundCloud candidate
    (A.Ti, conf 1.000 today), fallback = the correct Audiomack
    track. The A.Ti file would verify against its own identity, so
    only the gate can stop it: it must never be attempted, and the
    Audiomack track is what gets sent."""
    rt = _handler()
    chat = _chat("99021")
    ati = {"kind": "soundcloud",
           "path": "https://soundcloud.com/alexivanovati/lose-my-mind",
           "title": "Lose My Mind", "artist": "A.Ti",
           "duration": 361.0}
    real = {"kind": "audiomack", "path": AM_URL,
            "title": "Lose My Mind", "artist": "T.I BLAZE",
            "duration": 151.0}
    engine = mock.Mock()
    engine.queue.return_value = []

    def _download(item, *args, **kwargs):
        if item.get("kind") == "soundcloud":
            return {"ok": True, "path": "/tmp/ati.mp3",
                    "title": "Lose My Mind"}
        return {"ok": True, "path": "/tmp/am.mp3",
                "title": "Lose My Mind"}

    engine.download.side_effect = _download
    with mock.patch("nomorals.media.library.read_metadata",
                    side_effect=_meta_for):
        out, sent = rt._play_send_with_fallthrough(
            engine, ati, [real], ["soundcloud-search — ok (1)"],
            chat, match=(Q_TITLE, Q_ARTIST),
            query="lose my mind by ti blaze")
    assert engine.download.call_count == 1
    assert sent is True
    rt.gateway.send_file.assert_called_once()
    assert "/tmp/am.mp3" in rt.gateway.send_file.call_args[0]
    assert "/tmp/ati.mp3" not in str(rt.gateway.send_file.call_args)
    assert "Lose My Mind" in out


# ── downloads carry the tags the verdict judges ───────────────────────


def test_audio_download_embeds_metadata_python_api(tmp_path, monkeypatch):
    """audio_only downloads via the yt-dlp Python API must embed
    title/artist tags (FFmpegMetadata) — the tagless SoundCloud
    download is what left the verdict with nothing to judge."""
    from nomorals.tools import media as media_tools

    monkeypatch.setattr("nomorals.media.cookies.ensure_ytdlp_certs",
                        lambda: None)
    monkeypatch.setattr("nomorals.media.cookies.ytdlp_cookie_opts_for",
                        lambda url: {})
    captured = {}

    class _FakeYDL:
        def __init__(self, opts):
            captured.update(opts)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def extract_info(self, url, download=True):
            return {"id": "x1", "title": "Lose My Mind", "ext": "mp3"}

        def prepare_filename(self, info):
            return str(tmp_path / "Lose My Mind [x1].mp3")

    fake_module = SimpleNamespace(YoutubeDL=_FakeYDL)
    out_path = tmp_path / "Lose My Mind [x1].mp3"
    out_path.write_bytes(b"fake-mp3")
    result = media_tools._download_python_api(
        fake_module, "https://soundcloud.com/deezy-blaze/lose-my-mind",
        tmp_path, "bestaudio", True, None, 0.0)
    assert result["path"] == str(out_path)
    pp = captured.get("postprocessors") or []
    keys = [step.get("key") for step in pp]
    assert "FFmpegMetadata" in keys
    assert "FFmpegExtractAudio" in keys


def test_audio_download_embeds_metadata_cli(tmp_path, monkeypatch):
    """Same for the CLI backend: --embed-metadata rides along with
    the audio extraction flags."""
    from nomorals.tools import media as media_tools

    monkeypatch.setattr("nomorals.media.cookies.ytdlp_cookie_args_for",
                        lambda url: [])
    captured = {}

    class _FakeProc:
        returncode = 0

        def communicate(self, timeout=None):
            dest = tmp_path / "Lose My Mind [x1].mp3"
            dest.write_bytes(b"fake-mp3")
            return ("", f"[download] Destination: {dest}\n")

    def _fake_popen(argv, **kwargs):
        captured["argv"] = list(argv)
        return _FakeProc()

    monkeypatch.setattr(media_tools.subprocess, "Popen", _fake_popen)
    result = media_tools._download_cli(
        "https://soundcloud.com/deezy-blaze/lose-my-mind", tmp_path,
        "bestaudio", True, 60.0, 0.0)
    assert "--embed-metadata" in captured["argv"]
    assert "-x" in captured["argv"]
    assert result["path"].endswith(".mp3")


# ── R2: a re-upload whose title names the artist IS the song ─────────
# (owner report 2026-12-05: the R1 veto blocked fan re-uploads of the
# correct song — "Sailor Song slowed - Gigi Perez" by lvnr.eclipsaudios
# on SoundCloud. The artist-field veto now fires only when the title
# carries no trace of the requested artist. A namesake's title names
# no one, so it stays out — and an explicit "cover" in the title is
# still never the original, even when the title names the artist.)


def test_gate_keeps_sailor_song_slowed_reupload():
    """The pasted card: correct song, fan uploader. The title names
    the requested artist, so the uploader mismatch is a re-upload
    shape — confident under either request form."""
    from nomorals.media.picklist import is_confident_match

    assert is_confident_match("Sailor Song slowed - Gigi Perez",
                              "lvnr.eclipsaudios",
                              "Sailor Song", "Gigi Perez")
    assert is_confident_match("Sailor Song slowed - Gigi Perez",
                              "lvnr.eclipsaudios",
                              "Sailor Song slowed", "Gigi Perez")


def test_gate_keeps_ti_blaze_reupload():
    """Same shape for the song the R1 lane was built on: the title
    carries "T.I. Blaze", the uploader is a fan account."""
    from nomorals.media.picklist import is_confident_match

    assert is_confident_match("T.I. Blaze - Lose My Mind", "fan123",
                              Q_TITLE, Q_ARTIST)


def test_gate_vetoes_single_token_title_artist():
    """One shared token is not naming: a title carrying only
    "Blaze" does not name "T.I. Blaze" — the namesake stays out
    even though the tokeniser drops the dotted "T.I." entirely."""
    from nomorals.media.picklist import is_confident_match

    assert not is_confident_match("Blaze - Lose My Mind", "Deezy Blaze",
                                  Q_TITLE, Q_ARTIST)


def test_gate_vetoes_explicit_cover():
    """An explicit "cover" token in the title names a cover version,
    never the original — even when the title names the requested
    artist, and even when the artist field agrees. Unless the
    request itself asked for a cover."""
    from nomorals.media.picklist import is_confident_match

    assert not is_confident_match("Gigi Perez - Sailor Song (cover)",
                                  "somefan",
                                  "Sailor Song", "Gigi Perez")
    assert not is_confident_match("Sailor Song (cover)", "Gigi Perez",
                                  "Sailor Song", "Gigi Perez")
    assert is_confident_match("Sailor Song (cover)", "Gigi Perez",
                              "Sailor Song cover", "Gigi Perez")


def test_verdict_accepts_sailor_reupload_tag():
    """The pasted card's file, tagged: title names the requested
    artist, artist tag is the fan uploader — duration decides, and
    it corroborates."""
    from nomorals.media.library import full_track_verdict

    with mock.patch("nomorals.media.library.read_metadata",
                    return_value={"duration": 151.0,
                                  "title": "Sailor Song slowed - "
                                           "Gigi Perez",
                                  "artist": "lvnr.eclipsaudios"}):
        state, _why = full_track_verdict(
            "/tmp/sailor.mp3", 151.0,
            expected_title="Sailor Song", expected_artist="Gigi Perez")
    assert state == "verified"


def test_verdict_accepts_ti_blaze_reupload_tag():
    """Same shape for the R1 song: the file's title names T.I.
    Blaze, its artist tag is a fan account."""
    from nomorals.media.library import full_track_verdict

    with mock.patch("nomorals.media.library.read_metadata",
                    return_value={"duration": 151.0,
                                  "title": "T.I. Blaze - Lose My Mind",
                                  "artist": "fan123"}):
        state, _why = full_track_verdict(
            "/tmp/ti.mp3", 151.0,
            expected_title="Lose My Mind", expected_artist="ti blaze")
    assert state == "verified"


def test_verdict_accepts_sailor_reupload_real_file(tmp_path):
    """End to end on real bytes: a 151s MP3 tagged Sailor Song slowed
    - Gigi Perez / lvnr.eclipsaudios, expected at its own 151s. (A
    5s file cannot verify: the verdict needs a full-track duration
    on record, so the short-file shape can only reject, never
    accept.)"""
    from nomorals.media.library import full_track_verdict

    ffmpeg = pytest.importorskip("shutil").which("ffmpeg")
    if not ffmpeg:
        pytest.skip("ffmpeg absent")
    out = tmp_path / "sailor.mp3"
    subprocess.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi",
                    "-i", "sine=frequency=440:duration=151", "-b:a", "32k",
                    "-metadata", "title=Sailor Song slowed - Gigi Perez",
                    "-metadata", "artist=lvnr.eclipsaudios", str(out)],
                   check=True, capture_output=True, timeout=120)
    state, _why = full_track_verdict(str(out), 151.0,
                                     expected_title="Sailor Song",
                                     expected_artist="Gigi Perez")
    assert state == "verified"


def test_verdict_rejects_explicit_cover_tag():
    """A file whose title says it is a cover is never the original
    — even when the artist tag agrees, and even when the title names
    the requested artist."""
    from nomorals.media.library import full_track_verdict

    with mock.patch("nomorals.media.library.read_metadata",
                    return_value={"duration": 151.0,
                                  "title": "Sailor Song (cover)",
                                  "artist": "Gigi Perez"}):
        state, why = full_track_verdict(
            "/tmp/sailor.mp3", 151.0,
            expected_title="Sailor Song", expected_artist="Gigi Perez")
    assert state == "rejected"
    assert "cover" in why
    with mock.patch("nomorals.media.library.read_metadata",
                    return_value={"duration": 151.0,
                                  "title": "Gigi Perez - Sailor Song "
                                           "(cover)",
                                  "artist": "somefan"}):
        state, why = full_track_verdict(
            "/tmp/sailor.mp3", 151.0,
            expected_title="Sailor Song", expected_artist="Gigi Perez")
    assert state == "rejected"
    assert "cover" in why
