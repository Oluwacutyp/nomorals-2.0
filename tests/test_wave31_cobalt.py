"""Wave 31 cobalt — direct-media chain fallthrough ordering.

Root cause of the four ``test_gapfix_cobalt.ChainTests`` failures:
for a direct-media URL (extraction rule ``direct``) with yt-dlp
absent, the direct stage falls back to the SSRF-guarded direct-HTTP
fetch, which refuses a loopback/LAN address with ``SSRF block:
private address …``.  That error contains the dead-link marker
``private``, so the chain's dead-link break fired at the top of the
kit iteration and the kit's ``ResumeDownloader`` — the designated
stronger fetcher of the same file — never engaged
(``stages=['direct']``).  The failure was then recorded in the
dead-link memory as ``site_error``, so the next caller was refused
fast without any fetch.

The fix, in ``nomorals/media/downloader.py`` only:

* an SSRF-guard refusal is box egress policy, never link death —
  it does not prove a link dead and does not condemn the URL in
  the failure memory;
* for a direct-file URL the kit rung always gets its turn after an
  earlier rung fails, even when that rung proved the link dead
  (404 / private / DRM); the verdict is remembered and stops the
  chain before connector / proxy / rendered / browser if the kit
  also fails;
* non-direct URLs keep the old behaviour exactly: a 404 stops the
  chain immediately, kit included (the kit only engages for
  direct-rule URLs anyway).

Stubbed fetches, plus one real loopback fetch through the unstubbed
chain.  Every URL is unique per test so the process-wide failure
memory cannot leak between tests.
"""

from __future__ import annotations

import hashlib
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from nomorals.media.download_failures import dead_kind_for_url
from nomorals.media.download_kit import ResumeReport
from nomorals.media.downloader import (
    DownloadReport,
    FailureKind,
    MediaDownloader,
    StageLog,
    _is_ssrf_refusal,
)

SSRF_ERROR = (
    "SSRF block: private address 127.0.0.1 in "
    "'http://127.0.0.1:9/track.mp3'")


def _ctx(tmp: Path):
    ctx = mock.MagicMock()
    ctx.home = Path(tmp)
    ctx.db = mock.MagicMock()
    ctx.settings = None
    return ctx


def _kit_success(calls: list):
    def _download(self, url, dest, **kw):
        calls.append(url)
        data = b"ID3" + b"x" * 64
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_bytes(data)
        return ResumeReport(
            ok=True, path=str(dest), size_bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest())

    return _download


def _kit_failure(calls: list, error="HTTP Error 404: Not Found"):
    def _download(self, url, dest, **kw):
        calls.append(url)
        return ResumeReport(error=error)

    return _download


def _later_rungs(calls: list):
    """Stub connector/proxy/rendered/browser, recording each call."""
    def _stub(name):
        def _run(report, *a, **k):
            calls.append(name)
            return False

        return _run

    return [
        mock.patch.object(MediaDownloader, "_stage_connector",
                          _stub("connector")),
        mock.patch.object(MediaDownloader, "_stage_proxy",
                          _stub("proxy")),
        mock.patch.object(MediaDownloader, "_stage_rendered",
                          _stub("rendered")),
        mock.patch.object(MediaDownloader, "_stage_browser",
                          _stub("browser")),
    ]


def _run_chain(tmp_path, url, *, direct_error, kit):
    """download() with direct + kit stubbed and later rungs counted."""
    dl = MediaDownloader(_ctx(tmp_path), direct_retries=1,
                         max_proxies=0)
    kit_calls: list = []
    later_calls: list = []
    patches = _later_rungs(later_calls)
    for p in patches:
        p.start()
    try:
        with mock.patch(
                "nomorals.tools.media.download",
                side_effect=RuntimeError(direct_error)), \
                mock.patch(
                    "nomorals.media.download_kit."
                    "ResumeDownloader.download",
                    kit(kit_calls)):
            report = dl.download(url, dest_dir=tmp_path / "out")
    finally:
        for p in patches:
            p.stop()
    return report, kit_calls, later_calls


# ── the SSRF refusal is not link death ────────────────────────────────


def test_ssrf_refusal_is_not_dead_link_proof():
    report = DownloadReport(url="http://127.0.0.1:9/a.mp3")
    report.stages.append(StageLog(
        stage="direct", error_class=FailureKind.SITE_ERROR.value,
        error=SSRF_ERROR))
    assert _is_ssrf_refusal(SSRF_ERROR)
    assert _is_ssrf_refusal(
        "SSRF block: cdn.example.test resolves to private "
        "address 10.0.0.4")
    assert not MediaDownloader._stage_proved_dead_link(report, 0)


def test_private_content_is_still_dead_link_proof():
    report = DownloadReport(url="https://example.test/watch")
    report.stages.append(StageLog(
        stage="direct", error_class=FailureKind.SITE_ERROR.value,
        error="Private video. Sign in if you've been granted "
              "access to this video"))
    assert not _is_ssrf_refusal(report.stages[0].error)
    assert MediaDownloader._stage_proved_dead_link(report, 0)


# ── kit engages after direct fails ────────────────────────────────────


def test_kit_engages_after_direct_ssrf_refusal(tmp_path):
    url = "http://127.0.0.1:9/w31-ssrf-kit.mp3"
    report, kit_calls, later = _run_chain(
        tmp_path, url, direct_error=SSRF_ERROR, kit=_kit_success)
    assert kit_calls == [url], "kit never engaged after direct failed"
    assert report.ok, report.summary()
    assert report.extractor == "download-kit"
    assert Path(report.path).is_file()
    assert report.tried() == ["direct", "kit"]
    assert later == []


def test_kit_gets_its_turn_after_direct_404(tmp_path):
    url = "https://cdn.example.test/w31-404-kit.mp3"
    report, kit_calls, later = _run_chain(
        tmp_path, url,
        direct_error="HTTP Error 404: Not Found — track removed",
        kit=_kit_success)
    assert kit_calls == [url]
    assert report.ok, report.summary()
    assert report.tried() == ["direct", "kit"]
    assert later == []


def test_dead_verdict_stops_chain_after_kit_also_fails(tmp_path):
    url = "https://cdn.example.test/w31-404-dead.mp3"
    report, kit_calls, later = _run_chain(
        tmp_path, url,
        direct_error="HTTP Error 404: Not Found — track removed",
        kit=_kit_failure)
    assert kit_calls == [url], "kit must get its one turn"
    assert not report.ok
    assert report.tried() == ["direct", "kit"]
    assert later == [], (
        "connector/proxy/rendered/browser must not re-fetch a "
        "link two rungs proved dead")


def test_non_direct_404_still_stops_chain_before_kit(tmp_path):
    # SoundCloud-shaped URL: extraction rule is not ``direct``, so
    # the kit does not engage and the 404 stops the chain at once
    # (owner report 2026-11-17 anti-hammering, unchanged).
    url = "https://soundcloud.com/w31-artist/w31-dead-track"
    dl = MediaDownloader(_ctx(tmp_path), direct_retries=1,
                         max_proxies=0)
    calls: list[str] = []

    def _dead_404(stage, report, *args, **kwargs):
        calls.append(stage)
        report.stages.append(StageLog(
            stage=stage, url=url,
            error_class=FailureKind.SITE_ERROR.value,
            error="HTTP 404 Not Found — track removed"))
        return False

    dl._attempt_stage = _dead_404  # noqa: SLF001
    report = dl.download(url, dest_dir=tmp_path / "out")
    assert not report.ok
    assert calls == ["direct"]


def test_ssrf_only_failure_does_not_condemn_url(tmp_path):
    # Direct refuses on SSRF policy; the kit fails locally; later
    # rungs never record a remote-shaped failure.  Nothing here is
    # evidence about the link, so the failure memory stays silent
    # and the next caller is not refused fast.
    url = "http://127.0.0.1:9/w31-ssrf-memory.mp3"
    report, kit_calls, _later = _run_chain(
        tmp_path, url, direct_error=SSRF_ERROR,
        kit=lambda calls: _kit_failure(
            calls,
            error="unable to open for writing: [Errno 2] "
                  "No such file or directory"))
    assert kit_calls == [url]
    assert not report.ok
    assert dead_kind_for_url(url) is None


# ── real loopback fetch through the unstubbed chain ───────────────────


def test_real_loopback_direct_media_lands(tmp_path):
    # The cobalt fixture shape, unstubbed: a direct-media file on
    # loopback.  With yt-dlp absent the direct stage SSRF-refuses
    # and the kit lands it; with yt-dlp present the direct stage
    # lands it.  Either way the file lands — capability must not
    # depend on yt-dlp being installed.
    fixture = tmp_path / "fixtures"
    fixture.mkdir()
    (fixture / "song.mp3").write_bytes(b"ID3" + b"y" * 4096)
    handler = partial(SimpleHTTPRequestHandler,
                      directory=str(fixture))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever,
                              daemon=True)
    thread.start()
    try:
        url = (f"http://127.0.0.1:{server.server_address[1]}"
               "/song.mp3")
        dl = MediaDownloader(_ctx(tmp_path), direct_retries=1,
                             max_proxies=0)
        report = dl.download(url, dest_dir=tmp_path / "out",
                             audio_only=True)
    finally:
        server.shutdown()
        server.server_close()
    assert report.ok, report.summary()
    assert Path(report.path).is_file()
    assert report.size_bytes > 0
    assert dead_kind_for_url(url) is None
