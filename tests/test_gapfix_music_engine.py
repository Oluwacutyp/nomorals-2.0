"""peacethefirst music engine: flashy /play delivery, one shared
download-progress mechanism, and the old fonts out of the charts.

Owner orders (2026-11-29 20:02 MST):
 M1. A /play download delivers flashy — "peacethefirst music
     engine" branding, flashy fonts, WITH the audio file.
 M2. The download progress shows — ONE shared mechanism for
     downloads generally (music + video), not a music-only hack.
 M3. "I notice fonts are still the old one though." The gold
     price charts still render in the old fonts (matplotlib's
     DejaVu default, the PIL bitmap default) and the video
     caption / explainer scenes still ask for DejaVu by name.

Owner correction 2026-11-30 14:27 MST: the M1 card is TEXT ART
in the message (cool design arts in text and emoticons/kaomoji,
headed "Devon music engine 💥") — NOT an image. The v1/v2
image card (render_music_card / render_music_thumb / the thumb
plumbing) was the wrong read and is gone; the tests below pin the
text-art card instead. The v1/v2 thumb tests were deleted with
that machinery, each deletion carrying this reason.

New modules are imported INSIDE the tests that need them, so the
failing-first run is granular: new-behavior tests fail/error on
base, while the control tests (the music byte path that already
works, the video receipt without a runtime) pass on base.
"""

import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.core.http import HttpClient as _RealHttpClient
from nomorals.social.chat.base import ChatRef, SendResult

TREE = Path(__file__).resolve().parents[1]


# ── shared fixtures ────────────────────────────────────────────────


def _wav_bytes(n: int = 65536) -> bytes:
    """A minimal WAV (44-byte header + zero samples): real media
    bytes, never mistaken for an HTML error page."""
    import struct

    data = b"\x00" * max(0, n - 44)
    header = (b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE"
              + b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, 8000,
                                     16000, 2, 16)
              + b"data" + struct.pack("<I", len(data)))
    return header + data


class _LocalHTTPServer:
    """A 127.0.0.1 file server (no external network anywhere)."""

    def __init__(self, directory: Path):
        self.directory = directory

        class Handler(BaseHTTPRequestHandler):
            def do_GET(handler_self):  # noqa: N802 - stdlib name
                name = handler_self.path.lstrip("/").split("?")[0]
                path = directory / name
                if not path.is_file():
                    handler_self.send_response(404)
                    handler_self.end_headers()
                    return
                body = path.read_bytes()
                handler_self.send_response(200)
                handler_self.send_header("Content-Type", "audio/wav")
                handler_self.send_header("Content-Length", str(len(body)))
                handler_self.end_headers()
                handler_self.wfile.write(body)

            def log_message(self, *args):  # noqa: D102 - silence
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
        return False

    def url(self, name: str) -> str:
        return f"http://127.0.0.1:{self.port}/{name}"


def _loopback_client_factory(*args, **kw):
    """A real HttpClient with the SSRF guard relaxed for loopback,
    for the rig's own 127.0.0.1 server only — the same seam
    tests/test_downloads_pass53.py::_real_client_factory uses for
    the same _download_direct (slice 233). The construction is
    identical to production's except for allow_private_ips=True,
    and the factory is only ever installed by a test's mock.patch
    around its own download call: production code never sees it,
    so the guard's default (block loopback/private) is unchanged
    everywhere else. See TestDownloadLoopbackSeam.

    ``_RealHttpClient`` is bound at module level (same shape as
    tests/test_downloads_pass53.py::_real_client_factory): the
    factory must keep the real class even while mock.patch
    replaces nomorals.core.http.HttpClient — importing it inside
    the factory would resolve to the mock itself."""
    return _RealHttpClient(*args, allow_private_ips=True, **kw)


def _handler():
    """A bare RuntimeMediaMixin with a mock gateway (the delivery
    contract tests' seam)."""
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    rt = RuntimeMediaMixin.__new__(RuntimeMediaMixin)
    rt.context = SimpleNamespace()
    rt.gateway = mock.Mock()
    rt.gateway.send.return_value = mock.Mock(ok=True)
    rt.gateway.send_file.return_value = mock.Mock(ok=True)
    return rt


def _chat(chat_id="12345"):
    chat = mock.Mock()
    chat.platform = "telegram"
    chat.chat_id = chat_id
    chat.key = f"telegram:{chat_id}"
    return chat


def _mind(tmp_path, runtime=None):
    """A bare CoreMind with just the video-path attributes."""
    from nomorals.agents.coremind import CoreMind

    mind = CoreMind.__new__(CoreMind)
    mind.context = SimpleNamespace(
        settings=SimpleNamespace(
            home=str(tmp_path),
            resolve=lambda *parts: str(tmp_path.joinpath(*parts))),
        db=None)
    mind.runtime = runtime
    mind._lock = threading.Lock()
    mind._jobs = []
    mind._save_state = lambda: None
    mind._chat_reported_jobs = set()
    mind._inflight = threading.Semaphore(1)
    mind._inflight_timeout = 30.0
    mind._max_inflight = 1
    mind._inflight_now = 0
    mind._send_started = 0
    mind._send_queued = 0
    mind._queue = deque()
    mind._queue_lock = threading.Lock()
    return mind


def _fake_deliver_video(calls):
    """A deliver_video stand-in: feeds the progress hook real byte
    counts, then lands the video."""
    from nomorals.media.video_download import VideoDelivery

    def _fake(url, *, base_dir, user_id, send=None, info=None,
              progress_event=None, progress=None, download_fn=None,
              compress_fn=None, cap_bytes=None):
        calls.append({"url": url, "progress_event": progress_event})
        if progress_event is not None:
            progress_event(512, 1024)
            progress_event(1024, 1024)
        return VideoDelivery(ok=True, sent=True, cleaned=True,
                             receipt="🎬 Test video",
                             title="Test video", size_bytes=1024)

    return _fake


# ── M1: the music card (text art) ──────────────────────────────────


class TestMusicCard:
    def test_card_is_text_art_with_header_and_fullwidth_title(self):
        # Owner correction 2026-11-30: the card is design art in
        # the message text — header, dividers, the title in
        # fullwidth flash, the artist line, a kaomoji. No image,
        # no render, nothing to fail.
        # Slice 231: re-pinned — the header and artist ride the
        # design system (double-struck header, script names), so
        # the plain-text pins never matched the live render; the
        # styled forms are the settled contract (pinned literally
        # by test_design_system.py, test_music_card_fix.py and
        # test_gapfix_music_engine_v2.py, all passing).
        from nomorals.media.music_card import render_music_text_card

        card = render_music_text_card("Midnight City", "M83")
        assert "💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥" in card
        # Slice 231: the title is a name in script, not fullwidth
        # — "fullwidth" in this test's name is stale too, kept so
        # the test id stays stable; the script form is the pin.
        assert "ℳ𝒾𝒹𝓃𝒾ℊ𝒽𝓉 𝒞𝒾𝓉𝓎" in card
        assert "ℳ83" in card
        assert "(^～^;ゞ" in card
        assert "✦" in card

    def test_card_handles_long_titles_and_empty(self):
        # Owner correction 2026-11-30: same card, new shape — a
        # long title truncates with an ellipsis, an empty title
        # falls back to "audio", an empty artist drops its line.
        from nomorals.media.music_card import render_music_text_card

        card = render_music_text_card(
            "A Very Long Song Title That Keeps Going And Going And "
            "Going Past Any Reasonable Cover Width At All",
            "Some Artist With An Equally Long Name")
        assert "…" in card
        # Slice 231: re-pinned — the artist line is a name in
        # script, so the plain name never appears in the card;
        # the script form is the pin (see the header re-pin
        # above for why).
        assert "𝒮ℴ𝓂ℯ 𝒜𝓇𝓉𝒾𝓈𝓉 𝒲𝒾𝓉𝒽 𝒜𝓃 ℰ𝓆𝓊𝒶𝓁𝓁𝓎 ℒℴ𝓃ℊ 𝒩𝒶𝓂ℯ" in card
        assert len(card) < 1024
        card2 = render_music_text_card("", "")
        # Slice 231: the fallback is a name in script too, not
        # fullwidth — same re-pin as the title above.
        assert "𝒶𝓊𝒹𝒾ℴ" in card2  # the fallback, in script
        assert "💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥" in card2

    def test_play_delivery_is_one_message_with_text_card(self, tmp_path):
        # Owner correction 2026-11-30: one message carries the /play
        # delivery — the audio INSIDE it, dressed in text art,
        # never a card image first and the audio second. No thumb
        # rides the send at all (the v1/v2 thumb kwarg is gone).
        rt = _handler()
        chat = _chat()
        engine = mock.Mock()
        engine.download.return_value = {
            "ok": True, "path": "/tmp/real.mp3",
            "title": "Midnight City", "artist": "M83"}
        line, sent = rt._play_send_in_chat_result(
            engine, {"title": "Midnight City", "artist": "M83"}, chat)
        assert sent is True
        calls = rt.gateway.send_file.call_args_list
        assert len(calls) == 1, calls
        assert calls[0].kwargs.get("kind") == "audio"
        assert "thumb" not in calls[0].kwargs
        caption = calls[0].kwargs.get("caption") or ""
        # Slice 231: re-pinned to the double-struck header the
        # caption actually carries (see the header re-pin above).
        assert "💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥" in caption
        # Slice 231: the title in the caption is a name in script,
        # not fullwidth — same re-pin as the card title above.
        assert "ℳ𝒾𝒹𝓃𝒾ℊ𝒽𝓉 𝒞𝒾𝓉𝓎" in caption
        assert "Midnight City" in line
        # Slice 231: ``line`` IS the caption (the styled card +
        # extras), so the plain header never appears in it —
        # the double-struck header is the pin here too.
        assert "𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼" in line

    def test_registry_delivery_is_one_message_with_text_card(self):
        # Owner correction 2026-11-30: the registry path is one
        # message too — audio + text-art card, no thumb.
        rt = _handler()
        chat = _chat()
        result = SimpleNamespace(
            query="Midnight City", source_name="mp3pm",
            licence="unknown")
        payload = {"path": "/tmp/real.mp3", "title": "Midnight City",
                   "artist": "M83", "duration_s": 0.0}
        line = rt._play_deliver_fetched(chat, result, payload)
        calls = rt.gateway.send_file.call_args_list
        assert len(calls) == 1, calls
        assert calls[0].kwargs.get("kind") == "audio"
        assert "thumb" not in calls[0].kwargs
        caption = calls[0].kwargs.get("caption") or ""
        # Slice 231: re-pinned to the double-struck header the
        # caption actually carries (see the header re-pin above).
        assert "💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥" in caption
        # Slice 231: the title in the caption is a name in script,
        # not fullwidth — same re-pin as the card title above.
        assert "ℳ𝒾𝒹𝓃𝒾ℊ𝒽𝓉 𝒞𝒾𝓉𝓎" in caption
        assert "Midnight City" in line
        # Slice 231: ``line`` IS the caption (the styled card +
        # extras), so the plain header never appears in it —
        # the double-struck header is the pin here too.
        assert "𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼" in line

    def test_card_header_is_double_struck_not_plain(self):
        # Slice 231 negative control: the re-pin above is not
        # vacuous — the card carries the design system's
        # double-struck header and script artist, and the plain
        # forms are absent. If production ever rendered the
        # header or artist plain again, this fails; if the
        # re-pin were dropped, the header pins above would fail
        # instead. No clock read is added.
        from nomorals.media.music_card import render_music_text_card

        card = render_music_text_card("Midnight City", "M83")
        assert "𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼" in card
        assert "Devon music engine 💥" not in card
        assert "ℳ83" in card
        assert "M83" not in card


# ── M2: one shared progress mechanism ──────────────────────────────


class TestSharedProgressSink:
    def test_sink_feeds_bound_tracker(self):
        from nomorals.core.progress_events import (
            ProgressTracker,
            bind_tracker,
            tracker_progress_sink,
        )

        tracker = ProgressTracker(op_id="t1", title="song",
                                  min_render_interval_s=0.0)
        sink = tracker_progress_sink(min_interval_s=0.0,
                                     min_pct_step=0.0)
        with bind_tracker(tracker):
            sink(512, 1024)
            sink(1024, 1024)
        snap = tracker.snapshot()
        assert snap["bytes_received"] == 1024
        assert snap["pct"] == 100

    def test_sink_mirrors_job_line_text(self, monkeypatch):
        from nomorals.core.progress_events import tracker_progress_sink

        seen: list[str] = []
        monkeypatch.setattr("nomorals.core.jobs.report_progress",
                            seen.append)
        sink = tracker_progress_sink(min_interval_s=0.0,
                                     min_pct_step=10.0)
        sink(256, 1024)
        assert seen == ["downloading… 25% (0.0 of 0.0 MB)"]

    def test_sink_unknown_total_reports_megabytes(self, monkeypatch):
        from nomorals.core.progress_events import tracker_progress_sink

        seen: list[str] = []
        monkeypatch.setattr("nomorals.core.jobs.report_progress",
                            seen.append)
        sink = tracker_progress_sink(min_interval_s=0.0)
        sink(0, None)
        sink(2 * 1024 * 1024, None)
        assert seen and "2.0 MB so far" in seen[-1]

    def test_sink_never_raises_when_reporting_breaks(self, monkeypatch):
        from nomorals.core.progress_events import (
            ProgressTracker,
            bind_tracker,
            tracker_progress_sink,
        )

        def _boom(note):
            raise RuntimeError("job line down")

        monkeypatch.setattr("nomorals.core.jobs.report_progress", _boom)
        tracker = ProgressTracker(op_id="t2")
        sink = tracker_progress_sink(min_interval_s=0.0,
                                     min_pct_step=0.0)
        with bind_tracker(tracker):
            sink(100, 200)  # must not raise
        assert tracker.snapshot()["bytes_received"] == 100

    def test_throttled_report_progress_is_the_shared_sink(self):
        from nomorals.core.progress_events import ProgressTracker, bind_tracker
        from nomorals.media import video_download as vd

        tracker = ProgressTracker(op_id="t3",
                                  min_render_interval_s=0.0)
        sink = vd.throttled_report_progress(min_interval_s=0.0,
                                            min_pct_step=0.0)
        with bind_tracker(tracker):
            sink(100, 200)
        # The old wrapper only wrote the job line; the shared sink
        # feeds the bound tracker too — that is the M2 fix.
        assert tracker.snapshot()["bytes_received"] == 100

    def test_music_bytes_already_flow_on_base(self, tmp_path):
        """The music byte path exists — a bound tracker fed from a
        real local download carries the file's bytes. The sink is
        what makes it shared. The download runs through the
        loopback-client seam (slice 233): the rig's own 127.0.0.1
        server needs the SSRF guard relaxed for that one call,
        exactly as tests/test_downloads_pass53.py does for the same
        _download_direct — production's default still blocks
        loopback (see TestDownloadLoopbackSeam)."""
        from nomorals.core.progress_events import ProgressTracker, bind_tracker
        from nomorals.tools import media as tools_media

        (tmp_path / "song.wav").write_bytes(_wav_bytes())
        tracker = ProgressTracker(op_id="t4",
                                  min_render_interval_s=0.0)
        with _LocalHTTPServer(tmp_path) as srv, \
                bind_tracker(tracker), \
                mock.patch("nomorals.core.http.HttpClient",
                           side_effect=_loopback_client_factory):
            result = tools_media.download(
                srv.url("song.wav"), tmp_path,
                progress_event=lambda d, t: tracker.report_bytes(d, t))
        assert result.get("bytes") == 65536
        assert tracker.snapshot()["bytes_received"] == 65536

    def test_music_download_reports_through_shared_sink(self, tmp_path):
        from nomorals.core.progress_events import (
            ProgressTracker,
            bind_tracker,
            tracker_progress_sink,
        )
        from nomorals.tools import media as tools_media

        (tmp_path / "song.wav").write_bytes(_wav_bytes())
        tracker = ProgressTracker(op_id="t5",
                                  min_render_interval_s=0.0)
        sink = tracker_progress_sink(min_interval_s=0.0,
                                     min_pct_step=0.0)
        with _LocalHTTPServer(tmp_path) as srv, \
                bind_tracker(tracker), \
                mock.patch("nomorals.core.http.HttpClient",
                           side_effect=_loopback_client_factory):
            result = tools_media.download(
                srv.url("song.wav"), tmp_path, progress_event=sink)
        assert result.get("bytes") == 65536
        snap = tracker.snapshot()
        assert snap["bytes_received"] == 65536
        assert snap["pct"] == 100

    def test_video_download_reports_through_shared_sink(
            self, tmp_path, monkeypatch):
        from nomorals.core.progress_events import (
            ProgressTracker,
            bind_tracker,
            tracker_progress_sink,
        )
        from nomorals.media import video_download as vd

        tracker = ProgressTracker(op_id="t6",
                                  min_render_interval_s=0.0)
        sink = tracker_progress_sink(min_interval_s=0.0,
                                     min_pct_step=0.0)
        calls: list[dict] = []

        def _fake_dl(path, dest, **kw):
            if kw.get("progress_event") is not None:
                kw["progress_event"](512, 1024)
                kw["progress_event"](1024, 1024)
            out = Path(dest) / "v.mp4"
            out.write_bytes(b"\x00" * 1024)
            calls.append({"path": str(out)})
            return SimpleNamespace(ok=True, path=str(out),
                                   title="Test video", size_bytes=1024,
                                   downscaled=False, errors=[],
                                   attempts=[], hint="")

        monkeypatch.setattr(vd, "download_video", _fake_dl)
        with bind_tracker(tracker):
            out = vd.deliver_video(
                "https://example.com/v/x", base_dir=str(tmp_path),
                user_id="user-7", info={"title": "Test video"},
                progress_event=sink)
        assert out.ok is True
        assert tracker.snapshot()["bytes_received"] == 1024


# ── Slice 233: the SSRF loopback seam ─────────────────────────────


class TestDownloadLoopbackSeam:
    """The guard still fires (slice 233). The two tests above fetch
    the rig's own 127.0.0.1 server through the loopback-client seam
    because production's SSRF guard deliberately blocks loopback —
    and these pins prove the guard is still doing that job for
    every call that does NOT go through the seam: a loopback URL, a
    non-loopback private IP, and a loopback server that redirects
    to a private IP are all refused with an SSRF block. No
    production file is touched by this slice, so the guard here is
    pinned, not re-proven by a diff."""

    def test_loopback_blocked_without_the_seam(self, tmp_path):
        import pytest

        from nomorals.core.errors import NoMoralsError
        from nomorals.tools import media as tools_media

        (tmp_path / "song.wav").write_bytes(_wav_bytes())
        with _LocalHTTPServer(tmp_path) as srv, \
                pytest.raises(NoMoralsError, match="SSRF block"):
            tools_media.download(srv.url("song.wav"), tmp_path)

    def test_private_ip_blocked_without_the_seam(self, tmp_path):
        import pytest

        from nomorals.core.errors import NoMoralsError
        from nomorals.tools import media as tools_media

        # 10.255.255.1 is unroutable here; the guard fires before
        # any connect is attempted, so no network is needed.
        with pytest.raises(NoMoralsError, match="SSRF block"):
            tools_media.download("http://10.255.255.1/x.wav", tmp_path)

    def test_redirect_to_private_ip_blocked(self, tmp_path):
        import pytest

        from nomorals.core.errors import NoMoralsError
        from nomorals.core.http import HttpClient
        from nomorals.tools import media as tools_media

        (tmp_path / "song.wav").write_bytes(_wav_bytes())

        class _RedirectHandler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 - stdlib name
                self.send_response(302)
                self.send_header(
                    "Location", "http://10.255.255.1/x.wav")
                self.end_headers()

            def log_message(self, *args):  # noqa: D102 - silence
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), _RedirectHandler)
        thread = threading.Thread(target=server.serve_forever,
                                  daemon=True)
        thread.start()
        try:
            url = (f"http://127.0.0.1:{server.server_address[1]}"
                   "/song.wav")
            # Hop 1 is loopback, so the guard refuses the chain
            # before the redirect is ever followed.
            with pytest.raises(NoMoralsError, match="SSRF block"):
                tools_media.download(url, tmp_path)
            # And the redirect target itself is blocked by the
            # guard's per-hop check: HttpClient.request re-runs
            # _check_ssrf on every hop (core/http.py), so a hop
            # landing on a private IP is refused even if hop 1
            # had passed.
            with pytest.raises(NoMoralsError, match="SSRF block"):
                HttpClient()._check_ssrf("http://10.255.255.1/x.wav")
        finally:
            server.shutdown()
            server.server_close()

    def test_resumed_download_answered_with_200_reports_true_total(
            self, tmp_path):
        """Slice 233, second layer: the rig serves from the same
        directory the download lands in, so the destination file
        already exists at full size and the client resumes with
        ``Range: bytes=65536-`` — which the rig's server ignores,
        answering 200 with the whole file. The transfer rewrites
        from zero, so the reported total must be the
        Content-Length (65536), not start_byte + Content-Length
        (131072, the old total — the percentage then capped at
        50). A 206 answer keeps start_byte + remaining, unchanged."""
        from nomorals.tools import media as tools_media

        (tmp_path / "song.wav").write_bytes(_wav_bytes())
        seen: list[tuple[int, int | None]] = []
        with _LocalHTTPServer(tmp_path) as srv, \
                mock.patch("nomorals.core.http.HttpClient",
                           side_effect=_loopback_client_factory):
            result = tools_media.download(
                srv.url("song.wav"), tmp_path,
                progress_event=lambda d, t: seen.append((d, t)))
        assert result.get("bytes") == 65536
        assert seen, "no progress event was reported"
        assert seen[-1] == (65536, 65536), seen
        assert all(total == 65536 for _, total in seen), seen


# ── M2: the video ack ──────────────────────────────────────────────


class TestVideoAck:
    def test_video_delivery_edits_ack_with_progress_and_receipt(
            self, tmp_path, monkeypatch):
        from nomorals.media import video_download as vd

        runtime = mock.Mock()
        runtime._ref_from_key.return_value = ChatRef("telegram",
                                                     "12345")
        runtime.gateway.send.return_value = SendResult(
            ok=True, platform="telegram", message_id="4242")
        runtime._edit_chat_message.return_value = True
        mind = _mind(tmp_path, runtime=runtime)
        calls: list[dict] = []
        monkeypatch.setattr(vd, "classify_url",
                            lambda url: ("video", {"title": "T"}))
        monkeypatch.setattr(vd, "deliver_video",
                            _fake_deliver_video(calls))
        message = SimpleNamespace(sender_id="user-7")
        receipt = mind._maybe_video_delivery(
            "https://example.com/v/x", "telegram:12345", message,
            job_id="job-1")
        assert receipt == "🎬 Test video"
        # The ack went out and was edited with live progress,
        # then to the receipt — one message, not a new post.
        assert runtime.gateway.send.call_count == 1
        edits = [c.args for c in
                 runtime._edit_chat_message.call_args_list]
        assert edits, "no ack edits at all"
        assert any("4242" in str(a[1]) for a in edits)
        assert any("downloading" in str(a[2]).lower()
                   or "%" in str(a[2]) for a in edits), edits
        assert any("🎬 Test video" in str(a[2]) for a in edits)
        assert "job-1" in mind._chat_reported_jobs

    def test_video_delivery_without_runtime_keeps_receipt(
            self, tmp_path, monkeypatch):
        from nomorals.media import video_download as vd

        mind = _mind(tmp_path, runtime=None)
        monkeypatch.setattr(vd, "classify_url",
                            lambda url: ("video", {"title": "T"}))
        monkeypatch.setattr(vd, "deliver_video",
                            _fake_deliver_video([]))
        receipt = mind._maybe_video_delivery(
            "https://example.com/v/x", "telegram:12345",
            SimpleNamespace(sender_id="user-7"), job_id="job-2")
        assert receipt == "🎬 Test video"
        assert "job-2" not in mind._chat_reported_jobs

    def test_start_run_skips_notify_when_already_reported(
            self, tmp_path):
        runtime = mock.Mock()
        runtime._ref_from_key.return_value = ChatRef("telegram",
                                                     "12345")
        runtime._group_surface.side_effect = Exception("no surface")
        runtime._send_long.return_value = 1
        mind = _mind(tmp_path, runtime=runtime)
        mind._jobs = [{"id": "job-9", "status": "running"}]
        done = threading.Event()

        def job():
            mind._chat_reported_jobs.add("job-9")
            done.set()
            return "🎬 Test video"

        mind._start_run("telegram:12345", job, "job-9",
                        "opening https://example.com/v/x.", "browse")
        assert done.wait(timeout=10)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and \
                mind._jobs[0].get("status") != "done":
            time.sleep(0.05)
        assert mind._jobs[0].get("status") == "done"
        time.sleep(0.3)
        runtime._send_long.assert_not_called()

    def test_start_run_still_notifies_when_not_reported(
            self, tmp_path):
        runtime = mock.Mock()
        runtime._ref_from_key.return_value = ChatRef("telegram",
                                                     "12345")
        runtime._group_surface.side_effect = Exception("no surface")
        runtime._send_long.return_value = 1
        mind = _mind(tmp_path, runtime=runtime)
        mind._jobs = [{"id": "job-8", "status": "running"}]
        done = threading.Event()

        def job():
            done.set()
            return "🎬 Test video"

        mind._start_run("telegram:12345", job, "job-8",
                        "opening https://example.com/v/x.", "browse")
        assert done.wait(timeout=10)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and \
                runtime._send_long.call_count == 0:
            time.sleep(0.05)
        assert runtime._send_long.call_count == 1


# ── M3: the old fonts ──────────────────────────────────────────────


class TestChartFonts:
    def test_stocked_chart_font_is_inter(self):
        from nomorals.commerce.price_history import _stocked_chart_font

        font = _stocked_chart_font(24)
        assert font.getname()[0] == "Inter"

    def test_stocked_chart_font_path_is_inter(self):
        from nomorals.commerce.price_history import _stocked_chart_font_path

        path = _stocked_chart_font_path()
        assert path is not None and "Inter" in str(path)
        assert Path(path).is_file()

    def test_matplotlib_rung_registers_stocked_font(self):
        import matplotlib.font_manager as fm

        from nomorals.commerce.price_history import (
            PricePoint,
            _render_chart_matplotlib,
            _stocked_chart_font_path,
        )

        points = [PricePoint(ts=1700000000, price_minor=100000,
                             series="amazon"),
                  PricePoint(ts=1700086400, price_minor=95000,
                             series="amazon")]
        chart = _render_chart_matplotlib(
            points, title="Test", target_minor=0, currency="USD",
            started_at="2026-10-09")
        assert chart.rung == "matplotlib"
        assert chart.png
        path = _stocked_chart_font_path()
        assert path is not None
        assert any(str(e.fname) == path for e in fm.fontManager.ttflist)

    def test_pil_rung_asks_policy_door(self, monkeypatch):
        import nomorals.media.typography as typo
        from nomorals.commerce.price_history import PricePoint, _render_chart_pil

        real = typo.pil_font_for
        seen: list[dict] = []

        def _recorder(service, context, size, **kw):
            seen.append({"context": context, "size": size})
            return real(service, context, size, **kw)

        monkeypatch.setattr(typo, "pil_font_for", _recorder)
        points = [PricePoint(ts=1700000000, price_minor=100000,
                             series="amazon"),
                  PricePoint(ts=1700086400, price_minor=95000,
                             series="amazon")]
        chart = _render_chart_pil(
            points, title="Test", target_minor=0, currency="USD",
            started_at="2026-10-09")
        assert chart.rung == "pil"
        assert chart.png
        assert any(s["context"] == "card" for s in seen), seen

    def test_caption_face_is_anton(self, monkeypatch):
        import nomorals.media.motion_studio._core as core
        from nomorals.media.videogen import captions as cap

        seen: list[dict] = []
        real = core.find_font

        def _recorder(size, name=""):
            seen.append({"size": size, "name": name})
            return real(size, name)

        monkeypatch.setattr(core, "find_font", _recorder)
        from PIL import Image

        img = Image.new("RGB", (400, 400), "white")
        words = [{"text": "hello", "start": 0.0, "end": 1.0}]
        cap.draw_captions(img, words, 0.5)
        assert seen, "no font request at all"
        assert all("DejaVu" not in str(s["name"]) for s in seen), seen
        assert any(s["name"] == "Anton" for s in seen), seen

    def test_explainer_faces_are_policy_faces(self):
        from nomorals.media.motion_studio.explainers import _Scene

        scene = _Scene({"kind": "text", "title": "Hello"},
                       (400, 400), [])
        assert scene.f_title.getname()[0] == "Anton"
        assert scene.f_bold.getname()[0] == "Anton"
        assert scene.f_eq.getname()[0] == "Anton"
        assert scene.f_body.getname()[0] == "Inter"
        assert scene.f_small.getname()[0] == "Inter"
