"""Wrong-song identity (owner screenshot, 2026-12-04): /play wacko play
by khaid served a 211s file that is actually Sailor Song by Gigi under
the title "Khaid - WACKO PLAY (Visualizer)" — the video A1jXCPAJbaw is
only 151s. The full-track verdict was one-sided (it only rejected files
SHORTER than expected, so a much-LONGER file "verified") and nothing
compared the file's own tags against the request.

Pinned here:
- a much-longer file is REJECTED (duration is two-sided now);
- a file whose tags name a different track is REJECTED;
- a same-title file whose tags name a different artist is
  REJECTED — a cover is pick-list material, never auto-delivery
  as the original (changed 2026-12-05, owner report: Deezy
  Blaze's "Lose My Mind" served for T.I. Blaze);
- a refused file falls through to the next candidate, never sent;
- when no candidate verifies, the reply is the honest absence, never
  a wrong song served;
- a matching file still sends; a preview-length file still rejects.
"""

from __future__ import annotations

import subprocess
from types import SimpleNamespace
from unittest import mock

import pytest

YT_URL = "https://www.youtube.com/watch?v=A1jXCPAJbaw"
YT_URL2 = "https://www.youtube.com/watch?v=B2kYDQBKbzx"
AM_URL = "https://audiomack.com/khaid/song/wacko-play"

WRONG_TITLE = "Sailor Song"
WRONG_ARTIST = "Gigi"
RIGHT_TITLE = "WACKO PLAY"
RIGHT_ARTIST = "Khaid"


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


def _ffmpeg():
    ffmpeg = pytest.importorskip("shutil").which("ffmpeg")
    if not ffmpeg:
        pytest.skip("ffmpeg absent")
    return ffmpeg


def _sine_mp3(tmp_path, name, seconds, title="", artist=""):
    """A real MP3 of `seconds` with ID3 title/artist tags."""
    ffmpeg = _ffmpeg()
    out = tmp_path / name
    cmd = [ffmpeg, "-y", "-v", "error", "-f", "lavfi",
           "-i", f"sine=frequency=440:duration={seconds}",
           "-b:a", "32k"]
    if title:
        cmd += ["-metadata", f"title={title}"]
    if artist:
        cmd += ["-metadata", f"artist={artist}"]
    cmd += [str(out)]
    subprocess.run(cmd, check=True, capture_output=True, timeout=120)
    return str(out)


# ── verdict level: two-sided duration + tag identity ────────────────


def test_verdict_rejects_much_longer_file():
    """The defect, at the verdict: 211s against a 151s expectation is
    a different track, not a corroboration."""
    from nomorals.media.library import full_track_verdict

    with mock.patch("nomorals.media.library.read_metadata",
                    return_value={"duration": 211.0, "title": "",
                                  "artist": ""}):
        state, why = full_track_verdict("/tmp/x.mp3", 151.0)
    assert state == "rejected"
    assert "211" in why


def test_verdict_still_rejects_preview_length_file():
    from nomorals.media.library import full_track_verdict

    with mock.patch("nomorals.media.library.read_metadata",
                    return_value={"duration": 30.0, "title": "",
                                  "artist": ""}):
        state, why = full_track_verdict("/tmp/x.mp3", 151.0)
    assert state == "rejected"
    assert "preview" in why


def test_verdict_still_verifies_matching_file():
    from nomorals.media.library import full_track_verdict

    with mock.patch("nomorals.media.library.read_metadata",
                    return_value={"duration": 150.0,
                                  "title": "WACKO PLAY",
                                  "artist": "Khaid"}):
        state, _why = full_track_verdict(
            "/tmp/x.mp3", 151.0,
            expected_title="Khaid - WACKO PLAY (Visualizer)",
            expected_artist="Khaid")
    assert state == "verified"


def test_verdict_rejects_file_whose_tags_name_a_different_track():
    """Same length, wrong identity: tags say Sailor Song by Gigi."""
    from nomorals.media.library import full_track_verdict

    with mock.patch("nomorals.media.library.read_metadata",
                    return_value={"duration": 150.0,
                                  "title": "Sailor Song",
                                  "artist": "Gigi"}):
        state, why = full_track_verdict(
            "/tmp/x.mp3", 151.0,
            expected_title="WACKO PLAY", expected_artist="Khaid")
    assert state == "rejected"
    assert "Sailor Song" in why


def test_verdict_rejects_wrong_tags_even_without_duration():
    """No expected duration to compare, but the tags still name a
    different track — positive evidence of a wrong file."""
    from nomorals.media.library import full_track_verdict

    with mock.patch("nomorals.media.library.read_metadata",
                    return_value={"duration": 211.0,
                                  "title": "Sailor Song",
                                  "artist": "Gigi"}):
        state, _why = full_track_verdict(
            "/tmp/x.mp3", 0.0,
            expected_title="WACKO PLAY", expected_artist="Khaid")
    assert state == "rejected"


def test_verdict_does_not_reject_on_absent_tags():
    """No tags at all is absence of evidence, not a wrong file —
    duration still decides."""
    from nomorals.media.library import full_track_verdict

    with mock.patch("nomorals.media.library.read_metadata",
                    return_value={"duration": 150.0, "title": "",
                                  "artist": ""}):
        state, _why = full_track_verdict(
            "/tmp/x.mp3", 151.0,
            expected_title="WACKO PLAY", expected_artist="Khaid")
    assert state == "verified"


def test_verdict_rejects_a_cover_on_artist_alone():
    """CHANGED 2026-12-05 (owner report: "Lose My Mind" by Deezy
    Blaze served for T.I. Blaze): same title, different artist is
    a cover — and a cover is pick-list material, never auto-delivery
    as the original.  The old pin ("duration decides, tags alone do
    not refuse it") WAS the hole: a wrong-artist file of its own
    length verified.  Duration still decides when there is no
    artist tag to judge (see
    test_verdict_does_not_reject_on_absent_tags)."""
    from nomorals.media.library import full_track_verdict

    with mock.patch("nomorals.media.library.read_metadata",
                    return_value={"duration": 150.0,
                                  "title": "WACKO PLAY",
                                  "artist": "Someone Else"}):
        state, why = full_track_verdict(
            "/tmp/x.mp3", 151.0,
            expected_title="WACKO PLAY", expected_artist="Khaid")
    assert state == "rejected"
    assert "Someone Else" in why


def test_verdict_still_unverified_with_nothing_to_check_against():
    from nomorals.media.library import full_track_verdict

    state, _why = full_track_verdict("/tmp/x.mp3", 0.0)
    assert state == "unverified"


# ── real files, no mocks: ffprobe reads the tags the verdict uses ───


def test_real_wrong_file_rejected(tmp_path):
    """End to end on real bytes: a 211s MP3 tagged Sailor Song / Gigi
    against a 151s Wacko Play / Khaid request."""
    from nomorals.media.library import full_track_verdict

    wrong = _sine_mp3(tmp_path, "wrong.mp3", 211,
                      title=WRONG_TITLE, artist=WRONG_ARTIST)
    state, why = full_track_verdict(
        wrong, 151.0, expected_title=RIGHT_TITLE,
        expected_artist=RIGHT_ARTIST)
    assert state == "rejected"
    assert "211" in why or "Sailor Song" in why


def test_real_right_file_verified(tmp_path):
    from nomorals.media.library import full_track_verdict

    right = _sine_mp3(tmp_path, "right.mp3", 151,
                      title="Khaid - WACKO PLAY (Visualizer)",
                      artist=RIGHT_ARTIST)
    state, _why = full_track_verdict(
        right, 151.0,
        expected_title="Khaid - WACKO PLAY (Visualizer)",
        expected_artist=RIGHT_ARTIST)
    assert state == "verified"


# ── acceptance threading: title/artist reach the verdict ─────────────


def test_accept_artifact_rejects_wrong_tags(tmp_path):
    from nomorals.media.download_orchestrator import accept_artifact

    wrong = _sine_mp3(tmp_path, "wrong.mp3", 211,
                      title=WRONG_TITLE, artist=WRONG_ARTIST)
    acc = accept_artifact(wrong, "song", expected_duration=151.0,
                          expected_title=RIGHT_TITLE,
                          expected_artist=RIGHT_ARTIST)
    assert not acc.ok
    assert acc.facts.get("verify_state") == "rejected"


def test_accept_artifact_accepts_right_file(tmp_path):
    from nomorals.media.download_orchestrator import accept_artifact

    right = _sine_mp3(tmp_path, "right.mp3", 151,
                      title="Khaid - WACKO PLAY (Visualizer)",
                      artist=RIGHT_ARTIST)
    acc = accept_artifact(right, "song", expected_duration=151.0,
                          expected_title="Khaid - WACKO PLAY "
                          "(Visualizer)",
                          expected_artist=RIGHT_ARTIST)
    assert acc.ok, acc.reason


# ── runtime harness (same seams as test_play_preview_never_*) ────────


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


def _wrong_meta(path):
    if "wrong" in path:
        return {"duration": 211.0, "title": WRONG_TITLE,
                "artist": WRONG_ARTIST}
    return {"duration": 151.0, "title": "WACKO PLAY",
            "artist": RIGHT_ARTIST}


# ── fall-through: wrong file refused, next candidate tried ───────────


def test_fallthrough_wrong_song_falls_through_to_real_track():
    rt = _handler()
    chat = _chat("99011")
    wrong = {"kind": "youtube", "path": YT_URL,
             "title": "Khaid - WACKO PLAY (Visualizer)",
             "artist": "Khaid", "duration": 151.0}
    real = {"kind": "audiomack", "path": AM_URL,
            "title": "WACKO PLAY", "artist": "Khaid",
            "duration": 151.0}
    engine = mock.Mock()
    engine.queue.return_value = []
    engine.download.side_effect = [
        {"ok": True, "path": "/tmp/wrong.mp3", "title": "WACKO PLAY"},
        {"ok": True, "path": "/tmp/right.mp3", "title": "WACKO PLAY"},
    ]
    with mock.patch("nomorals.media.library.read_metadata",
                    side_effect=_wrong_meta):
        out, sent = rt._play_send_with_fallthrough(
            engine, wrong, [real], ["youtube-search — ok (1)"],
            chat, match=("WACKO PLAY", "Khaid"),
            query="wacko play by khaid")
    assert engine.download.call_count == 2
    assert sent is True
    rt.gateway.send_file.assert_called_once()
    assert "/tmp/right.mp3" in rt.gateway.send_file.call_args[0]
    assert "/tmp/wrong.mp3" not in str(rt.gateway.send_file.call_args)
    assert "WACKO PLAY" in out


def test_fallthrough_wrong_song_only_candidate_is_honest_absence():
    rt = _handler()
    chat = _chat("99012")
    wrong = {"kind": "youtube", "path": YT_URL2,
             "title": "Khaid - WACKO PLAY (Visualizer)",
             "artist": "Khaid", "duration": 151.0}
    engine = mock.Mock()
    engine.queue.return_value = []
    engine.download.return_value = {
        "ok": True, "path": "/tmp/wrong.mp3", "title": "WACKO PLAY"}
    with mock.patch("nomorals.media.library.read_metadata",
                    side_effect=_wrong_meta):
        out, sent = rt._play_send_with_fallthrough(
            engine, wrong, [], ["youtube-search — ok (1)"],
            chat, match=("WACKO PLAY", "Khaid"),
            query="wacko play by khaid")
    assert sent is False
    rt.gateway.send_file.assert_not_called()
    assert "couldn't download" in out
    assert "211" in out or "Sailor Song" in out


# ── single-send path: the wrong file is never sent ───────────────────


def test_single_send_refuses_wrong_song():
    rt = _handler()
    chat = _chat("99013")
    engine = mock.Mock()
    engine.queue.return_value = []
    engine.download.return_value = {
        "ok": True, "path": "/tmp/wrong.mp3", "title": "WACKO PLAY"}
    item = {"kind": "youtube", "path": YT_URL,
            "title": "Khaid - WACKO PLAY (Visualizer)",
            "artist": "Khaid", "duration": 151.0}
    with mock.patch("nomorals.media.library.read_metadata",
                    side_effect=_wrong_meta):
        out, sent = rt._play_send_in_chat_result(engine, item, chat)
    assert sent is False
    rt.gateway.send_file.assert_not_called()
    assert "wasn't the song" in out
