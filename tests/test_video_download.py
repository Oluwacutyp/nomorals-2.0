"""Video download organ tests (Lux port).

The organ is the download leg: probe → size-aware format ladder →
real-progress download → downscale-or-honest-note → send → cleanup.
The brain wiring (``download <url>`` intent, bare video link) is
covered at the :class:`CoreMind` seam with a fake runtime.

Real network appears in exactly one test
(:func:`test_real_ytdlp_download_small_video`), which downloads a
small public video through the real yt-dlp — format code is proven
only against a real artifact.  It skips when yt-dlp is not installed;
every other test drives the organ through its injection seams
(``download_fn`` / ``compress_fn`` / ``probe_fn``) with no network.
"""
from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.media import video_download as vd

# ── fakes ──────────────────────────────────────────────────────────────────

def _fmt(ext: str, resolution: str, filesize: int | None) -> dict:
    return {"format_id": f"{ext}-{resolution}", "ext": ext,
            "resolution": resolution, "filesize": filesize}


def _info(title: str = "Test video", formats: list | None = None,
          duration: float = 12.0) -> dict:
    return {"id": "test123", "title": title, "uploader": "tester",
            "duration": duration, "extractor": "generic",
            "webpage_url": "https://example.com/v/test123",
            "formats": formats or []}


def _write(path: Path, size: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


class FakeDownload:
    """A ``download_fn`` stand-in: per-rung outcomes, real byte
    counts fed to the progress hook when a rung succeeds."""

    def __init__(self, tmp_path: Path):
        self.dir = tmp_path
        self.calls: list[str] = []
        self.fail_specs: set[str] = set()
        self.sizes: dict[str, int] = {}  # format_spec substring → bytes
        self.progress_calls: list[tuple[int, int | None]] = []

    def __call__(self, url, dest, *, format_spec, progress_event=None,
                 progress=None):
        self.calls.append(format_spec)
        for bad in self.fail_specs:
            if bad in format_spec:
                raise RuntimeError(f"fake failure for {bad}")
        size = 1024
        best_key = ""
        for key, value in self.sizes.items():
            if key in format_spec and len(key) > len(best_key):
                size = value
                best_key = key
        name = f"dl-{len(self.calls)}.mp4"
        path = _write(Path(dest) / name, size)
        if progress_event is not None:
            total = size
            for done in (0, size // 4, size // 2, 3 * size // 4, size):
                progress_event(done, total)
                self.progress_calls.append((done, total))
        return {"url": url, "path": str(path), "bytes": size,
                "title": "Fake video", "extractor": "fake",
                "seconds": 0.1}


class FakeCompress:
    """A ``compress_fn`` stand-in: writes a smaller copy next to the
    source and reports the shared compress tool's shape."""

    def __init__(self, new_size: int | None):
        self.new_size = new_size  # None = compression fails
        self.calls: list[str] = []

    def __call__(self, path):
        self.calls.append(str(path))
        src = Path(path)
        if self.new_size is None:
            return {"ok": False, "method": "none",
                    "reason": "fake: no compressor available",
                    "path": str(src), "original_bytes": src.stat().st_size,
                    "new_bytes": src.stat().st_size, "ratio": 1.0}
        dest = src.with_name(f"{src.stem}.compressed{src.suffix}")
        _write(dest, self.new_size)
        original = src.stat().st_size
        return {"ok": True, "method": "ffmpeg", "path": str(dest),
                "original_bytes": original, "new_bytes": self.new_size,
                "ratio": self.new_size / max(original, 1)}


class FakeSettings:
    def __init__(self, base: Path):
        self._base = base

    def resolve(self, key: str) -> Path:
        return self._base / key


class FakeContext:
    def __init__(self, base: Path):
        self.settings = FakeSettings(base)
        self.extras: dict = {}
        self.memory = None
        self.db = None


class FakeAdapter:
    def __init__(self):
        self.sends: list[dict] = []

    def send_media(self, ref, media, *, caption=""):
        self.sends.append({"ref": ref, "kind": media.kind,
                           "path": media.path, "caption": caption})
        return SimpleNamespace(ok=True, error="")


class FakeGateway:
    def __init__(self, adapter: FakeAdapter):
        self._adapter = adapter

    def _adapter_for(self, platform: str):
        return self._adapter


class FakeRuntime:
    def __init__(self, adapter: FakeAdapter):
        self.gateway = FakeGateway(adapter)
        self.sent_texts: list[str] = []

    def _ref_from_key(self, chat_key: str):
        platform, _, chat_id = chat_key.partition(":")
        return SimpleNamespace(platform=platform or "telegram",
                               chat_id=chat_id or "1")

    def _send_long(self, platform: str, ref, text: str) -> int:
        self.sent_texts.append(text)
        return 1


def _mind(tmp_path: Path, runtime=None):
    from nomorals.agents.coremind import CoreMind

    return CoreMind(FakeContext(tmp_path), runtime=runtime)


def _wait_for(pred, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(0.05)
    return pred()


# ── classification ───────────────────────────────────────────────────────

def test_classify_direct_video_file_needs_no_probe():
    def _boom(url):
        raise AssertionError("probe must not run for a direct file")

    assert vd.classify_url("https://example.com/clip.mp4",
                           probe_fn=_boom) == ("video", None)
    assert vd.classify_url("https://example.com/clip.webm?x=1",
                           probe_fn=_boom) == ("video", None)
    assert vd.classify_url("https://example.com/song.mp3",
                           probe_fn=_boom) == ("audio", None)
    assert vd.classify_url("not a url",
                           probe_fn=_boom) == ("unknown", None)


def test_classify_probe_video_audio_unknown():
    video_info = _info(formats=[
        _fmt("mp4", "1280x720", 5_000_000),
        _fmt("m4a", "audio only", 500_000)])
    audio_info = _info(formats=[_fmt("m4a", "audio only", 500_000)])
    assert vd.classify_url("https://example.com/watch?v=x",
                           probe_fn=lambda u: video_info)[0] == "video"
    assert vd.classify_url("https://example.com/track",
                           probe_fn=lambda u: audio_info)[0] == "audio"
    assert vd.classify_url("https://example.com/page",
                           probe_fn=lambda u: _info(formats=[])) == (
        "unknown", _info(formats=[]))
    assert vd.classify_url(
        "https://example.com/dead",
        probe_fn=lambda u: (_ for _ in ()).throw(
            RuntimeError("probe exploded")))[0] == "unknown"


def test_classify_video_container_without_resolution():
    """A direct file's single probe format carries no resolution —
    the mp4 container still names it a video, not audio."""
    info = _info(formats=[_fmt("mp4", "", None)])
    assert vd.classify_url("https://example.com/v/clip",
                           probe_fn=lambda u: info)[0] == "video"


def test_pick_start_height_tallest_fitting():
    info = _info(formats=[
        _fmt("mp4", "1920x1080", 60_000_000),
        _fmt("mp4", "1280x720", 30_000_000),
        _fmt("mp4", "854x480", 12_000_000),
        _fmt("m4a", "audio only", 2_000_000)])
    # 1080p combo (62 MB) is over the 50 MB cap; 720p (32 MB) fits.
    assert vd.pick_start_height(info) == 720
    # No filesize anywhere → blind start (best).
    assert vd.pick_start_height(_info(formats=[
        _fmt("mp4", "1280x720", None)])) is None
    assert vd.pick_start_height(None) is None


# ── the ladder ─────────────────────────────────────────────────────────

def test_format_fallback_second_rung_lands(tmp_path):
    dl = FakeDownload(tmp_path)
    dl.fail_specs.add("bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best")
    result = vd.download_video("https://example.com/v/x", tmp_path,
                               info=_info(), download_fn=dl)
    assert result.ok is True
    assert result.format_label == "720p"
    assert len(dl.calls) == 2
    assert "best — failed" in result.attempts[0]
    assert "720p — ok" in result.attempts[1]


def test_over_cap_steps_down_and_fits(tmp_path):
    dl = FakeDownload(tmp_path)
    dl.sizes = {"bestvideo[ext=mp4]+bestaudio": 60_000_000,
                "height<=720": 40_000_000}
    result = vd.download_video("https://example.com/v/x", tmp_path,
                               info=_info(), download_fn=dl)
    assert result.ok is True
    assert result.format_label == "720p"
    assert result.size_bytes == 40_000_000
    # The oversize best-rung file was deleted when the ladder moved on.
    assert len(list(Path(tmp_path).glob("*.mp4"))) == 1


def test_over_cap_every_rung_downscales(tmp_path):
    dl = FakeDownload(tmp_path)
    dl.sizes = {"bestvideo": 90_000_000, "height<=720": 80_000_000,
                "height<=480": 70_000_000, "height<=360": 60_000_000}
    comp = FakeCompress(new_size=40_000_000)
    result = vd.download_video("https://example.com/v/x", tmp_path,
                               info=_info(), download_fn=dl,
                               compress_fn=comp)
    assert result.ok is True
    assert result.downscaled is True
    assert result.size_bytes == 40_000_000
    assert result.path.endswith(".compressed.mp4")
    assert "downscale — ok" in result.attempts[-1]
    assert len(comp.calls) == 1


def test_over_cap_downscale_fails_is_honest(tmp_path):
    dl = FakeDownload(tmp_path)
    dl.sizes = {"bestvideo": 90_000_000, "height<=720": 80_000_000,
                "height<=480": 70_000_000, "height<=360": 60_000_000}
    comp = FakeCompress(new_size=None)
    result = vd.download_video("https://example.com/v/x", tmp_path,
                               info=_info(), download_fn=dl,
                               compress_fn=comp)
    assert result.ok is False
    # The file is kept and NAMED — never silent, never a fake file.
    assert result.path and Path(result.path).is_file()
    assert "too big to send as a video" in result.hint
    assert result.path in result.hint


def test_no_ytdlp_is_honest(monkeypatch, tmp_path):
    monkeypatch.setattr(vd, "ytdlp_available", lambda: False)
    monkeypatch.setattr(vd, "ensure_ytdlp", lambda: False)
    result = vd.download_video("https://example.com/v/x", tmp_path)
    assert result.ok is False
    assert "yt-dlp" in result.errors[0]
    assert "yt-dlp" in result.hint


# ── progress: real percentages, never a timed bar ──────────────────────

def test_progress_hook_reports_real_percentages(monkeypatch, tmp_path):
    seen: list[str] = []
    # The job-line call moved with the sink into the shared
    # tracker_progress_sink (progress_events) — patch it where
    # the call now resolves, not the old video_download import.
    monkeypatch.setattr("nomorals.core.jobs.report_progress",
                        seen.append)
    sink = vd.throttled_report_progress(min_interval_s=0.0,
                                        min_pct_step=10.0)
    dl = FakeDownload(tmp_path)
    result = vd.download_video("https://example.com/v/x", tmp_path,
                               info=_info(), download_fn=dl,
                               progress_event=sink)
    assert result.ok is True
    # The hook's byte counts ARE the percentages: 0/25/50/75/100 of a
    # 1024-byte fake.  A timed bar could never match injected ratios.
    assert seen == [
        "downloading… 0% (0.0 of 0.0 MB)",
        "downloading… 25% (0.0 of 0.0 MB)",
        "downloading… 50% (0.0 of 0.0 MB)",
        "downloading… 75% (0.0 of 0.0 MB)",
        "downloading… 100% (0.0 of 0.0 MB)",
    ]


def test_progress_unknown_total_reports_megabytes(monkeypatch):
    seen: list[str] = []
    # Same move as above: the sink lives in progress_events now.
    monkeypatch.setattr("nomorals.core.jobs.report_progress",
                        seen.append)
    sink = vd.throttled_report_progress(min_interval_s=0.0)
    sink(0, None)
    sink(2 * 1024 * 1024, None)
    assert seen and "2.0 MB so far" in seen[-1]


# ── delivery: send + cleanup ───────────────────────────────────────────

def test_deliver_sends_and_cleans_up(tmp_path):
    dl = FakeDownload(tmp_path)
    sent: list[tuple[str, str]] = []

    def _send(path, title):
        sent.append((path, title))
        return (True, "")

    out = vd.deliver_video("https://example.com/v/x",
                           base_dir=str(tmp_path), user_id="user-7",
                           send=_send, info=_info(), download_fn=dl)
    assert out.ok is True and out.sent is True and out.cleaned is True
    assert out.receipt == "🎬 Test video"
    assert sent and sent[0][1] == "Test video"
    # Per-user tmpdir, file gone after the send landed.
    assert not Path(sent[0][0]).exists()
    assert not (tmp_path / "video" / "user-7").exists()


def test_deliver_send_failure_keeps_file(tmp_path):
    dl = FakeDownload(tmp_path)

    def _send(path, title):
        return (False, "bridge down")

    out = vd.deliver_video("https://example.com/v/x",
                           base_dir=str(tmp_path), user_id="user-7",
                           send=_send, info=_info(), download_fn=dl)
    assert out.ok is False and out.sent is False
    assert out.path and Path(out.path).is_file()
    assert out.receipt.startswith("❌ downloaded")
    assert "bridge down" in out.receipt
    assert out.path in out.receipt


def test_deliver_no_sender_saves_and_names_path(tmp_path):
    dl = FakeDownload(tmp_path)
    out = vd.deliver_video("https://example.com/v/x",
                           base_dir=str(tmp_path), user_id="user-7",
                           send=None, info=_info(), download_fn=dl)
    assert out.ok is True and out.sent is False
    assert out.path and Path(out.path).is_file()
    assert out.path in out.receipt


def test_user_video_dir_sanitises(tmp_path):
    d = vd.user_video_dir(str(tmp_path), "../../etc")
    assert str(d).startswith(str(tmp_path / "video"))
    assert ".." not in d.name


# ── brain wiring ───────────────────────────────────────────────────────

def test_bare_link_video_places(monkeypatch, tmp_path):
    """A bare video link pasted in chat: the brain's browse guess
    takes the video-first check, the video goes out, the file is
    deleted after the send."""
    from nomorals.agents.coremind import Intent

    adapter = FakeAdapter()
    runtime = FakeRuntime(adapter)
    mind = _mind(tmp_path, runtime=runtime)
    monkeypatch.setattr(vd, "classify_url",
                        lambda url, **kw: ("video", _info()))
    monkeypatch.setattr(vd, "download_video",
                        lambda url, dest, **kw: vd.VideoResult(
                            ok=True, path=str(_write(
                                Path(dest) / "clip.mp4", 1024)),
                            title="Bare link clip", size_bytes=1024,
                            format_label="best", attempts=["best — ok"]))
    message = SimpleNamespace(sender_id="user-7", chat=None)
    intent = Intent("browse", 0.6, target="https://example.com/v/x",
                    route="browser", why="bare URL — assuming browse")
    mind._dispatch_browse(intent, "job-1", "telegram:123", message)
    assert _wait_for(lambda: len(adapter.sends) == 1)
    assert adapter.sends[0]["kind"] == "video"
    assert adapter.sends[0]["caption"] == "🎬 Bare link clip"
    assert not Path(adapter.sends[0]["path"]).exists()
    assert _wait_for(lambda: any(
        "Bare link clip" in t for t in runtime.sent_texts))


def test_bare_link_non_video_stays_browse(monkeypatch, tmp_path):
    """A bare ARTICLE link: the probe says unknown, the browse job
    runs exactly as before — no video, no send."""
    from nomorals.agents.coremind import Intent

    adapter = FakeAdapter()
    runtime = FakeRuntime(adapter)
    mind = _mind(tmp_path, runtime=runtime)
    monkeypatch.setattr(vd, "classify_url",
                        lambda url, **kw: ("unknown", None))
    browsed: list[str] = []
    monkeypatch.setattr(mind, "_browse_job",
                        lambda url, chat_key, job_id: (
                            browsed.append(url), "opened the page")[1])
    message = SimpleNamespace(sender_id="user-7", chat=None)
    intent = Intent("browse", 0.6,
                    target="https://example.com/article",
                    route="browser", why="bare URL — assuming browse")
    mind._dispatch_browse(intent, "job-1", "telegram:123", message)
    assert _wait_for(lambda: browsed == ["https://example.com/article"])
    assert adapter.sends == []


def test_explicit_browse_verb_never_takes_video(monkeypatch, tmp_path):
    """“open this link” is a browse ORDER, not a bare-link guess:
    the video check does not run and the page opens."""
    from nomorals.agents.coremind import Intent

    adapter = FakeAdapter()
    runtime = FakeRuntime(adapter)
    mind = _mind(tmp_path, runtime=runtime)

    def _boom(url, **kw):
        raise AssertionError("video check must not run on explicit browse")

    monkeypatch.setattr(vd, "classify_url", _boom)
    browsed: list[str] = []
    monkeypatch.setattr(mind, "_browse_job",
                        lambda url, chat_key, job_id: (
                            browsed.append(url), "opened the page")[1])
    message = SimpleNamespace(sender_id="user-7", chat=None)
    intent = Intent("browse", 0.85,
                    target="https://example.com/v/x",
                    route="browser", why="browse intent + URL")
    mind._dispatch_browse(intent, "job-1", "telegram:123", message)
    assert _wait_for(lambda: browsed == ["https://example.com/v/x"])
    assert adapter.sends == []


def test_download_intent_video_url(monkeypatch, tmp_path):
    """“download <video link>”: the download intent routes through
    the video organ and the video goes out."""
    from nomorals.agents.coremind import Intent

    adapter = FakeAdapter()
    runtime = FakeRuntime(adapter)
    mind = _mind(tmp_path, runtime=runtime)
    monkeypatch.setattr(vd, "classify_url",
                        lambda url, **kw: ("video", _info()))
    monkeypatch.setattr(vd, "download_video",
                        lambda url, dest, **kw: vd.VideoResult(
                            ok=True, path=str(_write(
                                Path(dest) / "clip.mp4", 1024)),
                            title="Download this", size_bytes=1024,
                            format_label="best", attempts=["best — ok"]))
    message = SimpleNamespace(sender_id="user-7", chat=None)
    intent = Intent("download", 0.85,
                    target="https://example.com/v/x", route="media",
                    why="download verb + URL")
    mind._dispatch_download(intent, "job-1", "telegram:123", message)
    assert _wait_for(lambda: len(adapter.sends) == 1)
    assert adapter.sends[0]["kind"] == "video"
    assert _wait_for(lambda: any(
        "Download this" in t for t in runtime.sent_texts))


def test_download_intent_audio_keeps_save_path(monkeypatch, tmp_path):
    """“download <audio link>”: the probe says audio, so the old
    save-to-disk path runs untouched — no video send."""
    from nomorals.agents.coremind import Intent

    adapter = FakeAdapter()
    runtime = FakeRuntime(adapter)
    mind = _mind(tmp_path, runtime=runtime)
    monkeypatch.setattr(vd, "classify_url",
                        lambda url, **kw: ("audio", _info()))
    saved: list[str] = []
    monkeypatch.setattr(
        "nomorals.tools.media.download",
        lambda url, dest, **kw: (
            saved.append(url),
            {"path": str(_write(Path(dest) / "song.mp3", 512)),
             "bytes": 512, "title": "A song"})[1])
    message = SimpleNamespace(sender_id="user-7", chat=None)
    intent = Intent("download", 0.85,
                    target="https://example.com/song.mp3", route="media",
                    why="download verb + URL")
    mind._dispatch_download(intent, "job-1", "telegram:123", message)
    assert _wait_for(lambda: saved == ["https://example.com/song.mp3"])
    assert adapter.sends == []
    assert _wait_for(lambda: any(
        "💾 saved A song" in t for t in runtime.sent_texts))


# ── real artifact: yt-dlp against a small public video ───────────────

REAL_VIDEO_URL = (
    "https://test-videos.co.uk/vids/bigbuckbunny/mp4/h264/360/"
    "Big_Buck_Bunny_360_10s_1MB.mp4")
REAL_VIDEO_TITLE = "Big_Buck_Bunny_360_10s_1MB"


@pytest.mark.skipif(not vd.ytdlp_available(),
                    reason="yt-dlp not installed on this box")
def test_real_ytdlp_download_small_video(tmp_path):
    """The download leg, proven on a real artifact: a small public
    mp4 (Big Buck Bunny, 360p, 10 seconds, ~1 MB) downloads end to
    end through the organ's real path — probe, classify, ladder,
    file on disk.  YouTube itself is bot-walled from this box
    ("sign in to confirm you're not a bot" without cookies), so the
    extractor proof here is yt-dlp's generic route on a real file;
    the YouTube route rides the same shared yt-dlp seam
    (:func:`nomorals.tools.media.download`) the /play path already
    uses, with the repo's cookie machinery for the wall."""
    from nomorals.tools import media as media_tools

    info = media_tools.probe(REAL_VIDEO_URL, timeout=60.0)
    assert REAL_VIDEO_TITLE in str(info.get("title") or "")
    kind, _probed = vd.classify_url(REAL_VIDEO_URL)
    assert kind == "video"
    result = vd.download_video(REAL_VIDEO_URL, tmp_path, info=info)
    assert result.ok is True, (
        f"real download failed: {result.errors} hint={result.hint}")
    path = Path(result.path)
    assert path.is_file() and path.stat().st_size > 0
    assert path.suffix.lower() == ".mp4"
    assert result.size_bytes == path.stat().st_size
    assert result.size_bytes < vd.TELEGRAM_VIDEO_CAP_BYTES
