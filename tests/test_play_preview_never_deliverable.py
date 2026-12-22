"""Preview law (owner screenshot, 2026-11-05): /play fear by nf.

The bug: the resolver chain WON on iTunes, whose only audio asset is
a 30-second AudioPreview clip; the chat path then queued a download
job for the preview, failed to fetch it like a song, and offered a
pick-list of five more "[iTunes · 30s preview]" entries as if they
were tracks.  Owner: "still downloading previews instead of full
song".

The law pinned here:
- iTunes/Deezer candidates are preview-class from the source's own
  fields (iTunes ``previewUrl`` / Deezer ``preview`` — the ONLY audio
  fields those APIs return): never download candidates, never
  pick-list entries.  They identify a track; they never supply audio.
- The full-track ladder wins when any full source has the track.
- A previews-only world gets the honest absence reply and ZERO
  download jobs — queueing a job for a preview is the defect.
- A download that arrives preview-length for a full-length track is
  a FAILED download (duration verified on arrival), never sent.
- Reply copy carries no raw asset URLs and no doubled failure
  wording.  (The tried-list and the [job <id>] ack reference are a
  separate, deliberate owner design and are NOT touched here.)
"""

import re
import time
from contextlib import ExitStack
from types import SimpleNamespace
from unittest import mock

import pytest

from nomorals.media.picklist import PickCache
from nomorals.media.resolver import ResolvedAudio, SourceResolver

PREVIEW_URL = (
    "https://audio-ssl.itunes.apple.com/itunes-assets-autolink/"
    "AudioPreview211/v4/ab/cd/fear.m4a")
ITUNES_PAGE = "https://music.apple.com/us/song/fear/1440857781"
DEEZER_PREVIEW_URL = "https://cdns-preview-9.dzcdn.net/stream/fear.mp3"
YT_URL = "https://www.youtube.com/watch?v=abcdefghijk"

# The delivered line since the version-buttons pass, now the designed
# music card (owner correction 2026-11-30 — the card is design art in
# the message text, never an image): the fancy-font "DEVON MUSIC
# ENGINE" header + song/artist in script + the version hint and the
# house footer.  The old plain song line (musical-note emoji + FEAR
# — NF) is the pre-card shape; render_music_caption is the current
# contract.
_FEAR_LINE = (
    "✦•┈๑⋅⋯ ⋯⋅๑┈•✦\n"
    "💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥\n"
    "✦•┈๑⋅⋯ ⋯⋅๑┈•✦\n"
    "♪ ℱℰ𝒜ℛ ♫\n"
    "🎤 𝒩ℱ\n"
    "(^～^;ゞ ♪\n"
    "✦•┈๑⋅⋯ ⋯⋅๑┈•✦\n"
    "\n"
    "🎛 Versions: Reverb · Nightcore · Slowed · Sped up — tap below, "
    "or type /play FEAR reverb\n"
    "📜 Lyrics: tap below, or type /play lyrics FEAR\n"
    "💾 Save · ▶️ Similar · ▶️ Preview: tap below, or reply /save "
    "to this song\n"
    "Powered by peacethefirst")


@pytest.fixture(autouse=True)
def _isolated_download_failure_home(tmp_path, monkeypatch):
    # Same seam as tests/test_download_scenarios.py (slice 244): the
    # fall-through consults the durable download-failure memory
    # (dead_kind_for_url) before attempting a candidate, and the
    # real-home ledger in this cell already records these very
    # fixture URLs as failed (the YouTube fixture URL, the
    # archive.org fixture URL — recorded by earlier suite runs), so
    # without per-test isolation the fall-through skips the
    # candidates before any download is attempted and the tests see
    # a generic failure instead of the preview/clip behaviour they
    # pin.  The store resolves NM_HOME per call, so redirecting it
    # per test + clearing the ledger is enough; nothing about the
    # guard itself changes.
    from nomorals.media import download_failures as _df

    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    _df.clear_failures()
    yield
    _df.clear_failures()

ITUNES_PAYLOAD = (
    '{"results": [{"trackName": "FEAR", "artistName": "NF",'
    f' "previewUrl": "{PREVIEW_URL}",'
    f' "trackViewUrl": "{ITUNES_PAGE}",'
    ' "trackTimeMillis": 213000}]}')
DEEZER_PAYLOAD = (
    '{"data": [{"title": "FEAR",'
    f' "preview": "{DEEZER_PREVIEW_URL}",'
    ' "link": "https://www.deezer.com/track/123",'
    ' "artist": {"name": "NF"}, "duration": 213}]}')


def _resolver():
    return SourceResolver(SimpleNamespace(), soundcloud=None,
                          spotify=None)


# ── source level: the asset IS a preview, proven by the fields ───────


def test_itunes_candidate_is_preview_class_not_downloadable():
    from nomorals.media.sources import ITunesSource, candidate_asset_class

    with mock.patch.object(ITunesSource, "_get",
                           return_value=ITUNES_PAYLOAD):
        rows = ITunesSource().search("nf fear")
    assert len(rows) == 1
    c = rows[0]
    # The only audio field iTunes returns is previewUrl (30s); the
    # full trackTimeMillis is identification metadata, not audio.
    assert c.downloadable is False
    assert c.extra["preview_only"] is True
    assert candidate_asset_class(c) == "preview"
    assert c.duration == 213.0


def test_deezer_candidate_is_preview_class_not_downloadable():
    from nomorals.media.sources import DeezerSource, candidate_asset_class

    with mock.patch.object(DeezerSource, "_get",
                           return_value=DEEZER_PAYLOAD):
        rows = DeezerSource().search("nf fear")
    assert len(rows) == 1
    c = rows[0]
    assert c.downloadable is False
    assert c.extra["preview_only"] is True
    assert candidate_asset_class(c) == "preview"
    assert c.duration == 213.0


def test_candidate_asset_class_metadata_and_full():
    from nomorals.media.sources import SourceCandidate, candidate_asset_class

    meta = SourceCandidate(
        title="FEAR", artist="NF", url="https://musicbrainz.org/x",
        source="musicbrainz", downloadable=False)
    assert candidate_asset_class(meta) == "metadata"
    full = SourceCandidate(
        title="FEAR", artist="NF", url=YT_URL, source="youtube")
    assert candidate_asset_class(full) == "full"


# ── resolver level: chain + sweep never surface a preview as audio ──


def test_preview_strategy_is_found_but_blocked():
    from nomorals.media.sources import ITunesSource

    r = _resolver()
    with mock.patch.object(ITunesSource, "_get",
                           return_value=ITUNES_PAYLOAD):
        res = r._s_preview_search("nf fear", "ITunesSource", "itunes")
    assert res.ok is True
    assert res.downloadable is False
    assert res.preview_only is True
    # Identification points at the store PAGE — never the preview
    # asset — so nothing downstream can fetch the clip by accident.
    assert res.path_or_url == ITUNES_PAGE
    assert "AudioPreview" not in res.path_or_url


def test_chain_never_wins_on_a_preview():
    r = _resolver()
    preview = ResolvedAudio(
        ok=True, path_or_url=ITUNES_PAGE, title="FEAR", artist="NF",
        duration=213.0, kind="itunes", downloadable=False,
        preview_only=True)
    full = ResolvedAudio(
        ok=True, path_or_url=YT_URL, title="FEAR", artist="NF",
        duration=213.0, kind="youtube")

    def fail():
        raise RuntimeError("no results")

    base = ResolvedAudio(ok=False)
    out = r._run_chain(base, [("a-search", fail),
                              ("itunes-search", lambda: preview),
                              ("youtube-search", lambda: full)])
    assert out is full or (out.ok and out.kind == "youtube")
    # Preview alone: the chain result is the blocked preview shape,
    # so the caller can report honestly instead of downloading it.
    base2 = ResolvedAudio(ok=False)
    out2 = r._run_chain(base2, [("a-search", fail),
                                ("itunes-search", lambda: preview)])
    assert out2.ok is True
    assert out2.downloadable is False
    assert out2.preview_only is True


def test_sweep_excludes_previews_keeps_full_and_attempts():
    r = _resolver()
    itunes_hit = ResolvedAudio(
        ok=True, path_or_url=ITUNES_PAGE, title="FEAR", artist="NF",
        duration=213.0, kind="itunes", source_name="ITunesSource search",
        downloadable=False, preview_only=True)
    yt_hit = ResolvedAudio(
        ok=True, path_or_url=YT_URL, title="FEAR", artist="NF",
        duration=213.0, kind="youtube",
        source_name="YouTube search (yt-dlp)")
    # The mock list must cover EVERY source in search_candidates_detailed's
    # sweep, in sweep order: an unmocked source runs live, and Mdundo did
    # (returning 8 real hits that filled the limit before YouTube).
    # LoadedHitz and Audiomack joined the sweep after this test was
    # written (slice 245): unmocked, they ran live in the sandbox and
    # returned real hits that crowded the list before YouTube.
    # (ExitStack, not one long `with`: CPython 3.12 refuses more
    # than ~20 statically nested blocks in one function, and the
    # 21-source list already exceeds that as a single `with` chain.)
    _sweep_mocks = [
        ("_itunes_search_many", [itunes_hit]),
        ("_deezer_search_many", []),
        ("_youtube_search_many", [yt_hit]),
        ("_netnaija_search_many", []),
        ("_notjustok_search_many", []),
        ("_tooxclusive_search_many", []),
        ("_loadedhitz_search_many", []),
        ("_audiomack_search_many", []),
        ("_mp3pm_search_many", []),
        ("_mp3juice_search_many", []),
        ("_mdundo_search_many", []),
        ("_soundcloud_search_many", []),
        ("_bandcamp_search_many", []),
        ("_youtube_music_search_many", []),
        ("_archiveorg_search_many", []),
        ("_jamendo_search_many", []),
        ("_fma_search_many", []),
        ("_jiosaavn_search_many", []),
        ("_musicbrainz_search_many", []),
        ("_openverse_search_many", []),
        ("_wikimedia_search_many", []),
    ]
    with ExitStack() as _stack:
        for _name, _ret in _sweep_mocks:
            _stack.enter_context(
                mock.patch.object(r, _name, return_value=_ret))
        cands, attempts = r.search_candidates_detailed(
            "nf fear", limit=8)
    assert [c.kind for c in cands] == ["youtube"]
    joined = " | ".join(attempts)
    assert "itunes-search" in joined  # the source was still consulted


# ── runtime harness ───────────────────────────────────────────────────


def _handler():
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    rt = RuntimeMediaMixin.__new__(RuntimeMediaMixin)
    rt.context = SimpleNamespace()
    rt.gateway = mock.Mock()
    return rt


def _chat(chat_id="12345"):
    chat = mock.Mock()
    chat.platform = "telegram"
    chat.chat_id = chat_id
    return chat


def _wait_play_job(chat_key, timeout=10.0):
    from nomorals.core.jobs import shared_registry

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for snap in shared_registry().list():
            labels = snap.get("labels") or {}
            if labels.get("owner") == "play" \
                    and labels.get("chat") == chat_key:
                job = shared_registry().collect(
                    snap["id"], timeout=max(0.1, deadline - time.monotonic()))
                if job is not None and job.done():
                    return job
        time.sleep(0.05)
    raise AssertionError("play job never appeared/finished")


def _followup_texts(rt):
    return [c.args[2] for c in rt.gateway.send.call_args_list
            if len(c.args) > 2]


def _edit_texts(rt):
    """Texts the ack was edited to (the mock adapter's edit verbs)."""
    adapter = rt.gateway._adapter_for.return_value
    texts = []
    for c in adapter.edit_message.call_args_list:
        texts.append(str(c.args[2]) if len(c.args) > 2 else "")
    for c in adapter.edit_progress.call_args_list:
        texts.append(str(c.args[2]) if len(c.args) > 2 else "")
    return texts


def _preview_resolution():
    return ResolvedAudio(
        ok=True, path_or_url=ITUNES_PAGE, title="FEAR", artist="NF",
        duration=213.0, kind="itunes",
        source_name="ITunesSource search (30s preview)",
        downloadable=False, preview_only=True,
        attempts=["youtube-search — no results",
                  "itunes-search — ok (ITunesSource search (30s preview))"])


def _engine(queue_rows):
    engine = mock.Mock()
    engine._enqueue.side_effect = lambda p, k, t, **kw: {
        "kind": k, "path": p, "title": t,
        "artist": kw.get("artist", ""), "duration": kw.get("duration", 0.0)}
    engine.queue.return_value = queue_rows
    return engine


# ── previews-only world: honest absence, zero download jobs ──────────


def test_previews_only_world_no_download_honest_line_via_ack():
    # Renamed 2026-11-21 (wedge): the chat play now ALWAYS goes
    # through the play job behind the ack, so "no job" is no longer
    # the contract.  What the contract still pins: no DOWNLOAD is
    # ever attempted for a preview-grade candidate, and the honest
    # absence line reaches the user as the ack's edit.
    PickCache.clear()
    rt = _handler()
    chat = _chat("99001")
    rt._ref_from_key = lambda key: chat
    engine = _engine([{"kind": "itunes", "path": ITUNES_PAGE,
                       "title": "FEAR"}])
    with mock.patch("nomorals.media.resolver.SourceResolver") as SR, \
            mock.patch("nomorals.media.playback.PlaybackEngine",
                       return_value=engine):
        SR.return_value.resolve.return_value = _preview_resolution()
        SR.return_value.search_candidates_detailed.return_value = ([], [
            "youtube-search — no results", "itunes-search — ok (1)"])
        reply = rt._control_play("fear by nf", "telegram:99001")
    assert reply == ""
    _wait_play_job("telegram:99001")
    edited = "\n".join(_edit_texts(rt))
    assert "only as a 30-second preview" in edited
    assert "No source has the full track" in edited
    engine.download.assert_not_called()
    assert "downloading in the background" not in reply
    engine.download.assert_not_called()
    rt.gateway.send_file.assert_not_called()
    assert PREVIEW_URL not in reply
    PickCache.clear()


# ── incident fixture: preview + full track → the full track lands ────


def test_incident_preview_plus_full_delivers_full_only():
    PickCache.clear()
    rt = _handler()
    chat = _chat("99002")
    rt._ref_from_key = lambda key: chat
    yt_cand = ResolvedAudio(
        ok=True, path_or_url=YT_URL, title="FEAR", artist="NF",
        duration=213.0, kind="youtube",
        source_name="YouTube search (yt-dlp)")
    itunes_cand = ResolvedAudio(
        ok=True, path_or_url=ITUNES_PAGE, title="FEAR", artist="NF",
        duration=213.0, kind="itunes",
        source_name="ITunesSource search (30s preview)",
        downloadable=False, preview_only=True)
    engine = _engine([{"kind": "itunes", "path": ITUNES_PAGE,
                       "title": "FEAR"}])
    engine.download.return_value = {
        "ok": True, "path": "/tmp/fear-full.mp3", "title": "FEAR"}
    with mock.patch("nomorals.media.resolver.SourceResolver") as SR, \
            mock.patch("nomorals.media.playback.PlaybackEngine",
                       return_value=engine):
        SR.return_value.resolve.return_value = _preview_resolution()
        SR.return_value.search_candidates_detailed.return_value = (
            [itunes_cand, yt_cand],
            ["youtube-search — ok (1)", "itunes-search — ok (1)"])
        ack = rt._control_play("fear by nf", "telegram:99002")
    # The handler sends the ack itself and returns nothing — no
    # queue narration, no job id (presentation law).
    assert ack == ""
    _wait_play_job("telegram:99002")
    # Exactly one download attempt — the full-track candidate.  The
    # preview was never attempted.
    assert engine.download.call_count == 1
    attempted = engine.download.call_args[0][0]
    assert attempted["kind"] == "youtube"
    assert attempted["path"] == YT_URL
    rt.gateway.send_file.assert_called_once()
    assert "/tmp/fear-full.mp3" in rt.gateway.send_file.call_args[0]
    assert rt.gateway.send_file.call_args[1]["caption"] == _FEAR_LINE
    adapter = rt.gateway._adapter_for.return_value
    edits = [str(c.args[2])
             for c in adapter.edit_message.call_args_list
             if len(c.args) > 2]
    texts = ack + "\n" + "\n".join(_followup_texts(rt)) + "\n".join(edits)
    assert PREVIEW_URL not in texts
    assert "AudioPreview" not in texts
    PickCache.clear()


# ── fallthrough: previews never attempted, never pick-listed ─────────


def test_fallthrough_preview_match_plus_namesake_picklist_is_clean():
    PickCache.clear()
    rt = _handler()
    chat = _chat("99003")
    chat.key = "telegram:99003"
    preview = {"kind": "itunes", "path": ITUNES_PAGE, "title": "FEAR",
               "artist": "NF", "duration": 213.0, "downloadable": False,
               "preview_only": True}
    # The namesake is a genuine full-track candidate that the
    # pick-list floor lets through but never auto-delivers: it shares
    # the "FEAR" title token with the request and names no artist
    # (match_confidence 0.4 — below the 0.5 confident floor — yet
    # pick_list_eligible).  The old "Midnight Drive" / "Someone Else"
    # namesake predates the floor (owner report 2026-12-06, slices
    # 237–239): it shares no title token and names a contradicting
    # artist, so the floor — deliberate, untouched here — keeps it
    # off the list and the test saw the previews-only line instead
    # of the pick-list.  The row wears the design system's script
    # rendering, hence the styled assertion below.
    other = {"kind": "youtube", "path": YT_URL,
             "title": "FEAR Midnight Drive Mix", "artist": "",
             "duration": 180.0}
    engine = mock.Mock()
    engine.queue.return_value = []
    out, sent = rt._play_send_with_fallthrough(
        engine, preview, [other], ["itunes-search — ok (1)",
                                   "youtube-search — ok (1)"],
        chat, match=("FEAR", "NF"), query="fear by nf")
    assert sent is False
    # Nothing was download-attempted: the match is a preview, the
    # other result doesn't match the request.
    engine.download.assert_not_called()
    rt.gateway.send_file.assert_not_called()
    # The user hears the preview truth…
    assert "30-second preview" in out
    # …and the pick-list holds ONLY the genuine full-track candidate.
    assert "ℳ𝒾𝒹𝓃𝒾ℊ𝒽𝓉 𝒟𝓇𝒾𝓋ℯ" in out
    assert "30s preview" not in out
    assert PREVIEW_URL not in out
    assert not re.search(r"\[iTunes[^\]]*\]\s*FEAR", out)
    PickCache.clear()


def test_fallthrough_all_previews_honest_absence():
    rt = _handler()
    chat = _chat("99004")
    preview = {"kind": "deezer", "path": "https://www.deezer.com/track/1",
               "title": "FEAR", "artist": "NF", "duration": 213.0,
               "downloadable": False, "preview_only": True}
    engine = mock.Mock()
    engine.queue.return_value = []
    out, sent = rt._play_send_with_fallthrough(
        engine, preview, [], ["deezer-search — ok (1)"],
        chat, match=("FEAR", "NF"), query="fear by nf")
    assert sent is False
    engine.download.assert_not_called()
    rt.gateway.send_file.assert_not_called()
    assert "only as a 30-second preview" in out
    assert "No source has the full track" in out
    assert DEEZER_PREVIEW_URL not in out


# ── duration verification: a clip is a failed download ───────────────


def test_verify_full_track_flags_preview_length_file():
    rt = _handler()
    item = {"title": "FEAR", "duration": 213.0}
    with mock.patch("nomorals.media.library.read_metadata",
                    return_value={"duration": 30.0}):
        reason = rt._play_verify_full_track("/tmp/x.mp3", item)
    assert "only 30s long" in reason
    assert "not the full 213s track" in reason
    with mock.patch("nomorals.media.library.read_metadata",
                    return_value={"duration": 205.0}):
        assert rt._play_verify_full_track("/tmp/x.mp3", item) == ""
    # Nothing to verify against → no fabricated failure.
    assert rt._play_verify_full_track(
        "/tmp/x.mp3", {"title": "FEAR", "duration": 0.0}) == ""


def test_fallthrough_clip_download_falls_through_to_real_track():
    rt = _handler()
    chat = _chat("99005")
    clip = {"kind": "youtube", "path": YT_URL, "title": "FEAR",
            "artist": "NF", "duration": 213.0}
    real = {"kind": "archiveorg", "path": "https://archive.org/fear.mp3",
            "title": "FEAR", "artist": "NF", "duration": 213.0}
    engine = mock.Mock()
    engine.queue.return_value = []
    engine.download.side_effect = [
        {"ok": True, "path": "/tmp/clip.mp3", "title": "FEAR"},
        {"ok": True, "path": "/tmp/full.mp3", "title": "FEAR"},
    ]

    def _meta(path):
        return {"duration": 30.0 if "clip" in path else 210.0}

    with mock.patch("nomorals.media.library.read_metadata",
                    side_effect=_meta):
        out, sent = rt._play_send_with_fallthrough(
            engine, clip, [real], ["youtube-search — ok (1)"], chat)
    assert engine.download.call_count == 2
    rt.gateway.send_file.assert_called_once()
    assert "/tmp/full.mp3" in rt.gateway.send_file.call_args[0]
    assert sent is True
    assert out == _FEAR_LINE


def test_fallthrough_clip_only_candidate_is_failure_not_sent():
    rt = _handler()
    chat = _chat("99006")
    clip = {"kind": "youtube", "path": YT_URL, "title": "FEAR",
            "artist": "NF", "duration": 213.0}
    engine = mock.Mock()
    engine.queue.return_value = []
    engine.download.return_value = {
        "ok": True, "path": "/tmp/clip.mp3", "title": "FEAR"}
    with mock.patch("nomorals.media.library.read_metadata",
                    return_value={"duration": 30.0}):
        out, sent = rt._play_send_with_fallthrough(
            engine, clip, [], ["youtube-search — ok (1)"], chat)
    assert sent is False
    rt.gateway.send_file.assert_not_called()
    assert "couldn't download" in out
    # The arrived-but-wrong fact rides the report in plain words.
    assert "clip, not the full" in out


# ── reply copy cleanup: URLs out, doubled wording out ────────────────


def test_clean_reason_strips_urls_and_doubling():
    rt = _handler()
    messy = (f"download failed: download failed: fetch "
             f"{PREVIEW_URL} broke")
    clean = rt._play_clean_reason(messy)
    assert "audio-ssl" not in clean
    assert "download failed: download failed:" not in clean
    assert clean.startswith("download failed:")


def test_blocked_line_has_no_raw_url():
    rt = _handler()
    item = {"kind": "soundcloud", "title": "FEAR", "artist": "NF"}
    line = rt._play_blocked_line(
        item, f"download blocked: see {PREVIEW_URL} for details")
    assert "audio-ssl" not in line
    assert "SoundCloud" in line
    assert "couldn't download it" in line


# ── yt-dlp self-provisioning seam ─────────────────────────────────────


def test_ensure_ytdlp_never_installs_under_tests(monkeypatch):
    import nomorals.media.resolver as resolver

    monkeypatch.setattr(resolver, "ytdlp_available", lambda: False)
    monkeypatch.setattr(resolver, "_YTDLP_PROVISION_ATTEMPTED", False)
    run = mock.Mock()
    monkeypatch.setattr("subprocess.run", run)
    # pytest is in sys.modules here: provisioning must not mutate the
    # test environment, and must report honestly.
    assert resolver.ensure_ytdlp() is False
    run.assert_not_called()


def test_ensure_ytdlp_provisions_once_and_rechecks(monkeypatch):
    import sys

    import nomorals.media.resolver as resolver

    state = {"ok": False}
    monkeypatch.setattr(resolver, "ytdlp_available", lambda: state["ok"])
    monkeypatch.setattr(resolver, "_YTDLP_PROVISION_ATTEMPTED", False)
    monkeypatch.delitem(sys.modules, "pytest", raising=False)

    def _fake_run(*a, **kw):
        state["ok"] = True
        return SimpleNamespace(returncode=0)

    run = mock.Mock(side_effect=_fake_run)
    monkeypatch.setattr("subprocess.run", run)
    assert resolver.ensure_ytdlp() is True
    assert run.call_count == 1
    # One bounded attempt per process: a second failure doesn't loop.
    state["ok"] = False
    monkeypatch.setattr(resolver, "_YTDLP_PROVISION_ATTEMPTED", True)
    assert resolver.ensure_ytdlp() is False
    assert run.call_count == 1
