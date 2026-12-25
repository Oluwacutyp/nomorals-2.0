"""Media slice 5 part B — yt-dlp argv/SSRF/cap threading + service
fetch-cap policy + downloader kit/swarm/direct cap plumbing.

Offline: fake yt-dlp module/CLI, fake fetch seams, fake kit/swarm.
The initial URL is SSRF-checked; extractor-internal fetches inside
yt-dlp remain the named residual (no hook exists there).
"""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

from nomorals.core import http as httpmod
from nomorals.media.download_service import DownloadRequest, download_media
from nomorals.tools import media as mediamod

URL = "https://example.com/watch?v=abc123"
MB = 1024 * 1024


@pytest.fixture(autouse=True)
def _public_url_ok(monkeypatch):
    monkeypatch.setattr(mediamod, "validate_public_url", lambda url: None)
    for name in ("NM_DOWNLOAD_SIZE_POLICY", "NM_DOWNLOAD_MAX_MB",
                 "NM_DOWNLOAD_PLATFORM_MAX_MB"):
        monkeypatch.delenv(name, raising=False)


# ── tools/media: leading-dash + SSRF pre-check ────────────────────

def test_leading_dash_url_rejected_before_any_backend(tmp_path):
    with mock.patch.object(mediamod, "load_optional") as load:
        with pytest.raises(mediamod.MediaError, match="ssrf_block"):
            mediamod.download("--exec=touch-pwned", tmp_path)
        with pytest.raises(mediamod.MediaError, match="ssrf_block"):
            mediamod.probe("-oProxyCommand")
        with pytest.raises(mediamod.MediaError, match="ssrf_block"):
            mediamod.resolve_file_url("--cookies")
    load.assert_not_called()


def test_private_initial_url_refused_ssrf_block(tmp_path, monkeypatch):
    def _block(url):
        raise RuntimeError(f"SSRF block: private address in {url!r}")

    monkeypatch.setattr(mediamod, "validate_public_url", _block)
    with mock.patch.object(mediamod, "load_optional") as load:
        with pytest.raises(mediamod.MediaError, match="ssrf_block"):
            mediamod.download("http://127.0.0.1/admin", tmp_path)
        with pytest.raises(mediamod.MediaError, match="ssrf_block"):
            mediamod.probe("http://10.0.0.5/x")
    load.assert_not_called()


# ── tools/media: every yt-dlp argv ends options, then --, then URL ─

def _cli_capture(monkeypatch, stdout="{}"):
    seen = {}

    def fake_run(argv, **kwargs):
        seen["argv"] = argv
        return SimpleNamespace(returncode=0, stdout=stdout, stderr="")

    monkeypatch.setattr(mediamod, "load_optional", lambda name: None)
    monkeypatch.setattr(mediamod, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(
        "nomorals.media.cookies.ytdlp_cookie_args_for",
        lambda url: ["--cookies", "/tmp/c.txt"])
    return seen


def test_probe_argv_options_before_dashdash_url(monkeypatch):
    seen = _cli_capture(monkeypatch, json.dumps({"id": "x"}))
    mediamod.probe(URL)
    argv = seen["argv"]
    assert argv[-2:] == ["--", URL]
    assert argv.index("--cookies") < argv.index("--")


def test_resolve_argv_options_before_dashdash_url(monkeypatch):
    seen = _cli_capture(monkeypatch, json.dumps(
        {"url": "https://cdn.example.com/f.mp4", "ext": "mp4"}))
    out = mediamod.resolve_file_url(URL, proxy="http://proxy:8080")
    assert out["url"].endswith("f.mp4")
    argv = seen["argv"]
    assert argv[-2:] == ["--", URL]
    for opt in ("--format", "--cookies", "--proxy"):
        assert argv.index(opt) < argv.index("--")


def _download_cli_argv(monkeypatch, tmp_path, **kwargs):
    seen = {}

    class _Proc:
        returncode = 1

        def communicate(self, timeout=None):
            return "", "boom"

    def fake_popen(argv, **kw):
        seen["argv"] = argv
        return _Proc()

    monkeypatch.setattr(mediamod, "which",
                        lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    monkeypatch.setattr(
        "nomorals.media.cookies.ytdlp_cookie_args_for", lambda url: [])
    with pytest.raises(mediamod.MediaError):
        mediamod._download_cli(URL, Path(tmp_path), "best", True,
                               60.0, 0.0, **kwargs)
    return seen["argv"]


def test_download_cli_all_options_before_dashdash_url(
        monkeypatch, tmp_path):
    argv = _download_cli_argv(
        monkeypatch, tmp_path, proxy="http://proxy:8080",
        max_bytes=MB)
    assert argv[-2:] == ["--", URL]
    for opt in ("-f", "-o", "--proxy", "--max-filesize", "-x",
                "--audio-format", "--embed-metadata",
                "--ffmpeg-location"):
        assert argv.index(opt) < argv.index("--"), opt
    assert argv[argv.index("--max-filesize") + 1] == str(MB)


def test_download_cli_no_max_filesize_without_cap(monkeypatch, tmp_path):
    argv = _download_cli_argv(monkeypatch, tmp_path)
    assert "--max-filesize" not in argv
    assert argv[-2:] == ["--", URL]


# ── tools/media: python-API + direct cap iff named ────────────────

def _python_api_options(monkeypatch, tmp_path, **kwargs):
    seen = {}
    landed = Path(tmp_path) / "clip.mp4"
    landed.write_bytes(b"\x00" * 16)

    class _YDL:
        def __init__(self, opts):
            seen["opts"] = opts

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def extract_info(self, url, download=True):
            return {"filepath": str(landed), "title": "Clip"}

        def prepare_filename(self, info):
            return str(landed)

    module = SimpleNamespace(YoutubeDL=_YDL)
    monkeypatch.setattr(
        "nomorals.media.cookies.ensure_ytdlp_certs", lambda: None)
    monkeypatch.setattr(
        "nomorals.media.cookies.ytdlp_cookie_opts_for", lambda url: {})
    mediamod._download_python_api(
        module, URL, Path(tmp_path), "best", False, None, 0.0,
        **kwargs)
    return seen["opts"]


def test_python_api_max_filesize_iff_cap(monkeypatch, tmp_path):
    assert _python_api_options(
        monkeypatch, tmp_path, max_bytes=MB)["max_filesize"] == MB
    assert "max_filesize" not in _python_api_options(
        monkeypatch, tmp_path)


def test_direct_httpclient_cap_iff_named(monkeypatch, tmp_path):
    seen = []

    class _Client:
        def __init__(self, **kwargs):
            seen.append(kwargs)

        def request(self, method, url, stream_to=None, **kwargs):
            Path(stream_to).write_bytes(b"ID3" + b"\x00" * 32)
            return SimpleNamespace(
                headers={"content-type": "audio/mpeg"})

    monkeypatch.setattr(httpmod, "HttpClient", _Client)
    mediamod._download_direct(
        "https://example.com/a.mp3", Path(tmp_path), None, 0.0,
        max_bytes=MB)
    assert seen[-1]["max_body_bytes"] == MB
    mediamod._download_direct(
        "https://example.com/b.mp3", Path(tmp_path), None, 0.0)
    assert "max_body_bytes" not in seen[-1]


# ── download_service: fetch cap only refuse + step_down retry ────

def _service_fetch(sizes, calls, abort_cap=False):
    def fetch(url, want="video", quality="best", context=None,
              dest_dir=None, timeout=1800.0, gif_seconds=10.0,
              gif_width=480, swarm=False, swarm_min_bytes=None,
              format_spec="", page_url="", max_bytes=None):
        calls.append({"quality": quality, "max_bytes": max_bytes})
        if abort_cap and max_bytes:
            return SimpleNamespace(
                ok=False, path="", size_bytes=0, service="generic",
                title="", kind="", duration_s=None, licence="",
                service_health="", failure="site_error",
                likely_cause="size_cap: fetch stopped at cap",
                hint="", stages=["kit"], offered_formats=[],
                format_spec=format_spec)
        dest = Path(dest_dir)
        dest.mkdir(parents=True, exist_ok=True)
        size = sizes.get(quality, sizes.get("best", 2048))
        path = dest / f"clip-{quality}.mp4"
        path.write_bytes(b"\x00" * size)
        return SimpleNamespace(
            ok=True, path=str(path), size_bytes=size,
            service="generic", title="Clip", kind="video",
            duration_s=None, licence="", service_health="",
            failure="", likely_cause="", hint="", stages=["direct"],
            offered_formats=[], format_spec=format_spec)

    return fetch


@pytest.mark.parametrize("policy", ["none", "platform", "document",
                                    "shrink"])
def test_service_no_fetch_cap_for_preserved_policies(policy, tmp_path):
    calls = []
    with mock.patch(
            "nomorals.media.video_download.downscale_to_fit",
            return_value=(None, "still too big")):
        download_media(
            DownloadRequest(url=URL, dest_dir=tmp_path,
                            size_policy=policy, max_bytes=MB),
            fetch_fn=_service_fetch({"best": 2 * MB}, calls))
    assert calls and all(c["max_bytes"] is None for c in calls)


def test_service_refuse_fetches_with_cap(tmp_path):
    calls = []
    res = download_media(
        DownloadRequest(url=URL, dest_dir=tmp_path,
                        size_policy="refuse", max_bytes=MB),
        fetch_fn=_service_fetch({"best": 2 * MB}, calls))
    assert calls[0]["max_bytes"] == MB
    # Fake ignored the cap and landed oversize: post-check backstop.
    assert not res.ok and res.failure == "size_cap" and res.path


def test_service_refuse_cap_abort_named_size_cap(tmp_path):
    calls = []
    res = download_media(
        DownloadRequest(url=URL, dest_dir=tmp_path,
                        size_policy="refuse", max_bytes=MB),
        fetch_fn=_service_fetch({}, calls, abort_cap=True))
    assert not res.ok and res.failure == "size_cap" and res.over_cap
    assert "cap" in res.likely_cause


def test_service_step_down_initial_uncapped_retries_capped(tmp_path):
    calls = []
    res = download_media(
        DownloadRequest(url=URL, dest_dir=tmp_path,
                        size_policy="step_down", max_bytes=MB),
        fetch_fn=_service_fetch(
            {"best": 4 * MB, "1080p": 3 * MB, "720p": 2 * MB,
             "480p": MB // 2}, calls))
    assert res.ok and res.size_bytes <= MB
    assert calls[0] == {"quality": "best", "max_bytes": None}
    assert all(c["max_bytes"] == MB for c in calls[1:])


def test_service_raw_ssrf_refusal_named(tmp_path):
    def raw(req, dest):
        raise mediamod.MediaError("ssrf_block: private address")

    res = download_media(
        DownloadRequest(url=URL, dest_dir=tmp_path, route="raw"),
        raw_fn=raw)
    assert not res.ok and res.failure == "ssrf_block"


# ── downloader: kit/swarm/direct cap plumbing iff cap ────────────

def _bare_downloader():
    from nomorals.media.downloader import MediaDownloader

    dl = object.__new__(MediaDownloader)
    dl.context = None
    dl.direct_retries = 1
    dl._tracker = lambda: None
    dl._verify_landed = lambda result: (result["path"],
                                        result["bytes"])
    dl._fill_success = lambda *a, **k: None
    dl._log_stage = lambda *a, **k: None
    return dl


def _budget():
    return {"deadline": time.perf_counter() + 60}


def test_downloader_kit_cap_iff_named(tmp_path):
    from nomorals.media.downloader import DownloadReport

    dl = _bare_downloader()
    dl._descriptor_for = lambda url: SimpleNamespace(
        extraction_rule="direct")
    seen = []

    class _Kit:
        def download(self, url, dest, **kwargs):
            seen.append(kwargs)
            Path(dest).write_bytes(b"\x00" * 8)
            return SimpleNamespace(
                ok=True, path=str(dest), size_bytes=8, resumed=False,
                restarted=False, error="")

    dl._kit_downloader = _Kit()
    report = DownloadReport(url=URL)
    assert dl._stage_kit(report, URL, Path(tmp_path), False,
                         _budget(), max_bytes=MB)
    assert seen[-1] == {"max_bytes": MB}
    assert dl._stage_kit(report, URL, Path(tmp_path), False,
                         _budget())
    assert seen[-1] == {}


def test_downloader_swarm_cap_iff_named(tmp_path, monkeypatch):
    from nomorals.media.downloader import DownloadReport

    monkeypatch.setattr(
        "nomorals.media.download_swarm.resolve_workers",
        lambda context: 2)
    dl = _bare_downloader()
    seen = []

    class _Swarm:
        def download(self, url, dest, **kwargs):
            seen.append(kwargs)
            Path(dest).write_bytes(b"\x00" * 8)
            return SimpleNamespace(
                ok=True, path=str(dest), size_bytes=8, resumed=False,
                restarted=False, error="", refused_reason="",
                segments_done=1, segments_total=1)

    dl._swarm_downloader = _Swarm()
    report = DownloadReport(url=URL)
    dest = Path(tmp_path) / "f.mp4"
    assert dl._attempt_swarm(report, URL, dest, _budget(), None,
                             max_bytes=MB)
    assert seen[-1]["max_bytes"] == MB
    assert dl._attempt_swarm(report, URL, dest, _budget(), None)
    assert "max_bytes" not in seen[-1]


def test_downloader_direct_cap_iff_named(tmp_path, monkeypatch):
    from nomorals.media.downloader import DownloadReport

    dl = _bare_downloader()
    dl._cookies_file = lambda url: ""
    dl._job_progress = lambda stage: None
    dl._progress_kwargs = lambda tracker: {}
    seen = []
    landed = Path(tmp_path) / "clip.mp4"
    landed.write_bytes(b"\x00" * 8)

    def fake_download(url, target_dir, **kwargs):
        seen.append(kwargs)
        return {"path": str(landed), "bytes": 8,
                "extractor": "yt_dlp"}

    monkeypatch.setattr("nomorals.tools.media.download", fake_download)
    report = DownloadReport(url=URL)
    assert dl._stage_direct(report, URL, Path(tmp_path), False,
                            "best", 60.0, _budget(), max_bytes=MB)
    assert seen[-1]["max_bytes"] == MB
    assert dl._stage_direct(report, URL, Path(tmp_path), False,
                            "best", 60.0, _budget())
    assert "max_bytes" not in seen[-1]


def test_cap_and_ssrf_refusals_never_condemn_link():
    from nomorals.media.downloader import (
        _is_size_cap_refusal,
        _is_ssrf_refusal,
    )

    assert _is_ssrf_refusal("ssrf_block: private address")
    assert _is_size_cap_refusal("size_cap: over the cap")
    assert _is_size_cap_refusal("File is larger than max-filesize")
    assert not _is_size_cap_refusal("404 not found")
