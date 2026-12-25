"""Unified download service — parity matrix + dead-path regressions.

One canonical contract (nomorals.media.download_service) behind every
door: /download, /video download, /aio, the brain tools
(fetch_media / media_download / video_finder / media_pipeline), the
NL coremind path and the CLI handler. Fake fetch seams drive the
matrix; no network.
"""

from __future__ import annotations

import inspect
import os
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

from nomorals.media.download_service import (
    DownloadRequest,
    download_media,
    normalize_quality,
    parse_download_tail,
    quality_format_spec,
    request_from_tail,
)
from nomorals.media.downloader import FetchMediaResult

URL = "https://example.com/watch?v=abc123"
YT = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in list(os.environ):
        if name.startswith("NM_DOWNLOAD_") or name == "NM_AIO_STRICT":
            monkeypatch.delenv(name, raising=False)


def _fake_fetch(sizes=None, calls=None):
    """fetch_media stand-in: lands a file sized by quality label."""
    sizes = sizes or {}

    def fetch(url, want="video", quality="best", context=None,
              dest_dir=None, timeout=1800.0, gif_seconds=10.0,
              gif_width=480, swarm=False, swarm_min_bytes=None,
              format_spec="", page_url="", max_bytes=None):
        if calls is not None:
            calls.append({"url": url, "want": want, "quality": quality,
                          "swarm": swarm, "format_spec": format_spec,
                          "max_bytes": max_bytes})
        dest = Path(dest_dir or ".")
        dest.mkdir(parents=True, exist_ok=True)
        ext = {"audio": "mp3", "image": "jpg", "gif": "gif"}.get(
            want, "mp4")
        path = dest / f"clip-{quality}.{ext}"
        size = sizes.get(quality, sizes.get("best", 2048))
        path.write_bytes(b"\x00" * size)
        return FetchMediaResult(
            ok=True, url=url, service="generic", want=want,
            quality=quality, format=ext,
            kind="image" if want in ("image", "gif") else want,
            path=str(path), size_bytes=size, title="Clip",
            format_spec=format_spec or f"spec-{quality}")

    return fetch


# ── quality vocabulary ────────────────────────────────────────────────

def test_quality_vocabulary_unified():
    assert normalize_quality("best")[0] == "best"
    assert normalize_quality("720")[0] == "720p"
    assert normalize_quality("2160p") == (
        "2160p", "best[height<=2160]", "")
    assert normalize_quality("uhd")[0] == "2160p"
    label, spec, err = normalize_quality("custom", "best[height<=900]")
    assert (label, spec, err) == ("custom", "best[height<=900]", "")
    label, spec, err = normalize_quality("bestvideo[height<=900]+bestaudio")
    assert label == "custom" and "height<=900" in spec
    assert normalize_quality("potato")[2]  # honest error, no downgrade
    assert normalize_quality("custom")[2]  # custom needs a spec


def test_descriptor_quality_map_applied():
    qmap = {"720p": "fmt-720-site-specific", "audio": "fmt-audio-x"}
    assert quality_format_spec("720p", qmap) == "fmt-720-site-specific"
    assert quality_format_spec("480p", qmap) == "best[height<=480]"
    assert quality_format_spec("best", qmap, want="audio") == "fmt-audio-x"


def test_fetch_media_applies_quality_map(tmp_path):
    """The advertised descriptor map is the applied map (was ignored)."""
    from nomorals.media import downloader as dl

    landed = tmp_path / "clip.mp4"
    landed.write_bytes(b"\x00" * 4096)
    report = SimpleNamespace(
        ok=True, path=str(landed), title="Clip", size_bytes=4096,
        extractor="generic", failure=None, likely_cause="", hint="",
        tried=lambda: ["direct"])
    fake_dl = SimpleNamespace(
        download=mock.Mock(return_value=report),
        _dest_dir=lambda d: Path(d or tmp_path))
    offered = {
        "service": "generic", "licence": "unknown",
        "service_health": "unknown", "downloadable": True, "notes": "",
        "formats": [
            {"label": "720p", "format_spec": "site-720-spec",
             "want": "video"},
            {"label": "audio", "format_spec": "site-audio-spec",
             "want": "audio"}],
    }
    with mock.patch.object(dl, "formats_for", return_value=offered), \
            mock.patch.object(dl, "_fetch_finish",
                              side_effect=lambda r, p, k, **kw: (
                                  setattr(r, "ok", True),
                                  setattr(r, "path", p),
                                  setattr(r, "kind", k), r)[-1]):
        result = dl.fetch_media(URL, quality="720p", downloader=fake_dl,
                                dest_dir=tmp_path)
    assert result.ok
    assert result.format_spec == "site-720-spec"
    assert fake_dl.download.call_args.kwargs["format_spec"] == \
        "site-720-spec"


# ── parity matrix: same URL+options, every door ──────────────────────

@pytest.mark.parametrize("tail", [
    f"{URL} 720p",
    f"{URL} audio",
    f"{URL} gif 480p --swarm",
    f"{URL} --playlist all --max-mb 10 --size-policy document",
])
def test_door_tail_parity(tail, tmp_path):
    """Chat doors and CLI parse one vocabulary into one request."""
    summaries = []
    for door in ("/download", "/video download", "/aio", "cli"):
        req = request_from_tail(tail, source_door=door,
                                dest_dir=tmp_path)
        summary = req.summary()
        summary.pop("source_door")
        summaries.append(summary)
    assert all(s == summaries[0] for s in summaries)

    # …and the service result is identical for each door's request.
    results = []
    for door in ("/download", "/video download", "/aio", "cli"):
        req = request_from_tail(tail, source_door=door,
                                dest_dir=tmp_path)
        if req.playlist == "all":
            raw = lambda r, d: {"path": str(Path(d) / "x.mp4"),
                                "paths": [str(Path(d) / "x.mp4")],
                                "bytes": 10, "title": "Clip",
                                "extractor": "raw"}
            Path(tmp_path / "x.mp4").write_bytes(b"\x00" * 10)
            res = download_media(req, raw_fn=raw)
        else:
            res = download_media(req, fetch_fn=_fake_fetch())
        results.append((res.ok, res.want, res.quality, res.route,
                        res.size_policy, res.delivery_hint != ""))
    assert all(r == results[0] for r in results)
    assert results[0][0] is True


def test_service_platform_routing(tmp_path):
    calls = []

    def platform_fn(req, downloader):
        calls.append(req.url)
        path = Path(tmp_path) / "tt.mp4"
        path.write_bytes(b"\x00" * 1024)
        return SimpleNamespace(ok=True, path=str(path), title="TT",
                               size_bytes=1024, duration=9.0,
                               watermarked=False, route="tikwm",
                               attempts=["tikwm — ok"], failure="",
                               wall="")

    res = download_media(
        DownloadRequest(url="https://www.tiktok.com/@u/video/123",
                        dest_dir=tmp_path),
        platform_fn=platform_fn)
    assert res.ok and res.route == "tiktok"
    assert res.watermarked is False and calls

    # A quality request leaves the plain platform route for the chain.
    res = download_media(
        DownloadRequest(url="https://www.tiktok.com/@u/video/123",
                        quality="720p", dest_dir=tmp_path),
        fetch_fn=_fake_fetch(), platform_fn=platform_fn)
    assert res.route == "fetch" and res.quality == "720p"


def test_service_spotify_identify_only(tmp_path):
    import nomorals.media.spotify_meta as sm

    meta = SimpleNamespace(
        name="FEAR", artist="NF", duration_s=213.0,
        tracks=[SimpleNamespace(title="FEAR", artist="NF",
                                duration_s=213.0, query="NF FEAR")])
    with mock.patch.object(sm, "fetch_spotify_meta", return_value=meta):
        res = download_media(DownloadRequest(
            url="https://open.spotify.com/track/0TnOYISbd1XYRBk9myaseg",
            dest_dir=tmp_path))
    assert not res.ok and res.failure == "spotify_match_required"
    assert res.metadata["tracks"][0]["query"] == "NF FEAR"
    assert res.path == ""  # never a preview passed off as the track


def test_service_never_raises():
    for req in (DownloadRequest(url=""),
                DownloadRequest(url="not a link"),
                DownloadRequest(url=URL, want="pdf"),
                DownloadRequest(url=URL, quality="potato"),
                DownloadRequest(url=URL, size_policy="explode"),
                DownloadRequest(url=URL, playlist="some"),
                DownloadRequest(url=URL, delivery="teleport")):
        res = download_media(req, fetch_fn=_fake_fetch())
        assert not res.ok and res.likely_cause


def test_env_defaults_and_explicit_unlimited(monkeypatch, tmp_path):
    monkeypatch.setenv("NM_DOWNLOAD_QUALITY", "480p")
    monkeypatch.setenv("NM_DOWNLOAD_MAX_MB", "5")
    monkeypatch.setenv("NM_DOWNLOAD_SIZE_POLICY", "refuse")
    req = DownloadRequest(url=URL, dest_dir=tmp_path)
    assert req.quality == "480p" and req.size_policy == "refuse"
    assert req.max_bytes == 5 * 1024 * 1024
    # Explicit None max_bytes = unlimited even with env cap set.
    req = DownloadRequest(url=URL, max_bytes=None, dest_dir=tmp_path)
    assert req.max_bytes is None
    res = download_media(
        DownloadRequest(url=URL, quality="720p", dest_dir=tmp_path),
        fetch_fn=_fake_fetch())
    assert res.ok and res.quality == "720p"  # explicit beats env


# ── size policy ───────────────────────────────────────────────────────

MB = 1024 * 1024


def test_size_policy_none_unlimited(tmp_path):
    res = download_media(
        DownloadRequest(url=URL, dest_dir=tmp_path),
        fetch_fn=_fake_fetch({"best": 3 * MB}))
    assert res.ok and not res.over_cap and res.max_bytes is None


def test_size_policy_refuse_and_document(tmp_path):
    fetch = _fake_fetch({"best": 2 * MB})
    res = download_media(
        DownloadRequest(url=URL, dest_dir=tmp_path,
                        size_policy="refuse", max_bytes=MB),
        fetch_fn=fetch)
    assert not res.ok and res.failure == "size_cap" and res.path
    res = download_media(
        DownloadRequest(url=URL, dest_dir=tmp_path,
                        size_policy="document", max_bytes=MB),
        fetch_fn=fetch)
    assert res.ok and res.delivery_hint == "document" and res.over_cap
    res = download_media(
        DownloadRequest(url=URL, dest_dir=tmp_path,
                        size_policy="platform", max_bytes=MB),
        fetch_fn=fetch)
    assert res.ok and res.delivery_hint == "document"


def test_size_policy_step_down(tmp_path):
    calls = []
    fetch = _fake_fetch(
        {"best": 4 * MB, "1080p": 3 * MB, "720p": 2 * MB,
         "480p": MB // 2}, calls)
    res = download_media(
        DownloadRequest(url=URL, dest_dir=tmp_path,
                        size_policy="step_down", max_bytes=MB),
        fetch_fn=fetch)
    assert res.ok and res.quality == "480p" or res.size_bytes <= MB
    assert [c["quality"] for c in calls] == [
        "best", "1080p", "720p", "480p"]
    assert not (tmp_path / "clip-best.mp4").exists()  # oversize gone


def test_size_policy_shrink_failure_is_honest(tmp_path):
    with mock.patch(
            "nomorals.media.video_download.downscale_to_fit",
            return_value=(None, "still too big")):
        res = download_media(
            DownloadRequest(url=URL, dest_dir=tmp_path,
                            size_policy="shrink", max_bytes=MB),
            fetch_fn=_fake_fetch({"best": 2 * MB}))
    assert not res.ok and res.failure == "size_cap" and res.path


def test_playlist_all_raw_route(tmp_path):
    seen = {}

    def raw(req, dest):
        seen["playlist"] = req.playlist
        seen["cap"] = req.playlist_cap
        p = Path(dest) / "a.mp4"
        p.write_bytes(b"\x00" * 10)
        return {"path": str(p), "paths": [str(p)], "bytes": 10,
                "title": "A", "extractor": "yt_dlp"}

    res = download_media(
        DownloadRequest(url=URL, dest_dir=tmp_path, playlist="all"),
        raw_fn=raw)
    assert res.ok and res.route == "raw"
    assert seen == {"playlist": "all", "cap": None}  # unlimited default


# ── dead paths ────────────────────────────────────────────────────────

def test_coremind_fallback_signature_fixed():
    """The NL fallback no longer calls media.download(max_mb=)."""
    import nomorals.agents.coremind as cm
    from nomorals.tools import media as media_tools

    assert "max_mb" not in inspect.signature(
        media_tools.download).parameters
    src = inspect.getsource(cm)
    assert "media.download(target" not in src
    assert "max_mb=max_mb" not in src
    assert src.count("download_media(DownloadRequest(") >= 2


def test_coremind_raw_route_enforces_cap(tmp_path):
    """Service raw strategy: the coremind save path, cap included."""
    song = tmp_path / "song.mp3"
    song.write_bytes(b"\x00" * 2048)
    raw = lambda req, dest: {"path": str(song), "bytes": 2048,
                             "title": "A song", "extractor": "direct"}
    res = download_media(
        DownloadRequest(url="https://example.com/song.mp3",
                        want="file", dest_dir=tmp_path, route="raw",
                        size_policy="refuse", max_bytes=1024),
        raw_fn=raw)
    assert not res.ok and res.failure == "size_cap"


def test_youtube_image_route_alive(tmp_path):
    """video_details exists; the thumbnail route lands an image."""
    from nomorals.media import downloader as dl
    from nomorals.media.video import video_details

    assert callable(video_details)
    thumb = tmp_path / "thumb.jpg"
    thumb.write_bytes(b"\xff\xd8\xff" + b"\x00" * 2048)
    report = SimpleNamespace(ok=True, path=str(thumb),
                             likely_cause="")
    fake_dl = SimpleNamespace(download=mock.Mock(return_value=report))
    with mock.patch(
            "nomorals.media.video.video_details",
            return_value={"thumbnail_url": "https://i.ytimg.com/x.jpg",
                          "title": "T"}):
        path, reason = dl._fetch_youtube_thumbnail(
            YT, fake_dl, tmp_path, 30.0)
    assert path == str(thumb) and reason == ""


def test_video_details_oembed_and_probe_fallback():
    from nomorals.media import video as video_mod

    resp = SimpleNamespace(
        ok=True, text='{"title": "T", "author_name": "A", '
                      '"thumbnail_url": "https://i.ytimg.com/x.jpg"}',
        body=b"")
    with mock.patch.object(video_mod.HttpClient, "get",
                           return_value=resp):
        details = video_mod.video_details(YT)
    assert details["thumbnail_url"] == "https://i.ytimg.com/x.jpg"
    assert details["title"] == "T"
    # Non-YouTube: honest empty, never raises.
    assert video_mod.video_details("https://example.com/x") == {}


def test_raw_seam_noplaylist_parity():
    """Python-API and CLI backends agree on playlist handling."""
    from nomorals.tools import media as media_tools

    src = inspect.getsource(media_tools)
    assert '"noplaylist": playlist != "all"' in src
    assert '"--no-playlist"' in src and '"--yes-playlist"' in src
    sig = inspect.signature(media_tools.download)
    assert sig.parameters["playlist"].default == "single"
    assert sig.parameters["playlist_cap"].default is None


# ── doors ─────────────────────────────────────────────────────────────

def _mixin():
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    m = RuntimeMediaMixin.__new__(RuntimeMediaMixin)
    m.context = SimpleNamespace(settings=None, db=None)
    m.gateway = SimpleNamespace(
        send_file=mock.Mock(return_value=SimpleNamespace(ok=True)))
    return m


def test_video_download_door_gains_knobs_and_routing():
    m = _mixin()
    seen = {}
    m._control_download = lambda tail, chat_key="": (
        seen.update(tail=tail), "DELEGATED")[1]
    out = m._control_video(
        f"download {URL} 720p --swarm", chat_key="telegram:1")
    assert out == "DELEGATED"
    assert seen["tail"] == f"{URL} 720p --swarm"
    assert "usage: /video download" in m._control_video("download")


def test_aio_generic_allowed_strict_restores_gate(monkeypatch):
    m = _mixin()
    m._control_download = lambda tail, chat_key="": "DELEGATED"
    # Generic site: allowed by default now.
    assert m._control_aio("https://example.com/some/article") == \
        "DELEGATED"
    assert m._control_aio(f"{URL} 480p") == "DELEGATED"
    monkeypatch.setenv("NM_AIO_STRICT", "1")
    out = m._control_aio("https://example.com/some/article")
    assert "can't fetch from example.com" in out
    assert "usage: /aio" in m._control_aio("")


def test_video_delivery_buttons_correspond(tmp_path):
    """Buttons re-fetch THIS url at 720p/480p/audio/gif/again."""
    m = _mixin()
    chat = SimpleNamespace(platform="telegram", chat_id="123")
    landed = tmp_path / "clip.mp4"
    landed.write_bytes(b"\x00" * 4096)
    svc_result = SimpleNamespace(
        ok=True, path=str(landed), title="Clip", kind="video",
        duration_s=9.0, likely_cause="", hint="", stages=[],
        attempts=[], watermarked=None, metadata={})
    with mock.patch(
            "nomorals.media.download_service.download_media",
            return_value=svc_result):
        text, sent = m._download_produce(URL, False, chat)
    assert sent
    buttons = m.gateway.send_file.call_args.kwargs["buttons"]
    flat = [cb for row in buttons for _label, cb in row]
    assert len(flat) == 5
    token = flat[0].split()[1]
    assert flat == [f"download {token} 720p",
                    f"download {token} 480p",
                    f"download {token} audio",
                    f"download {token} gif",
                    f"download {token} again"]
    assert all(len(cb.encode()) <= 47 for cb in flat)
    # The tap resolves back to the same URL through /download.
    seen = {}
    m._download_produce = lambda url, audio, chat, **kw: (
        seen.update(url=url, kw=kw), ("ok", True))[1]
    m._ref_from_key = lambda key: None
    out = m._control_download(f"{token} 720p")
    assert out == "ok" and seen["url"] == URL
    assert seen["kw"]["quality"] == "720p"


def test_brain_tools_delegate_with_compat_shapes(tmp_path):
    """fetch_media / media_download / video_finder via the service."""
    from nomorals.media.video import VideoFinder
    from nomorals.tools import fetch_media as fetch_tool
    from nomorals.tools import media as media_tool

    landed = tmp_path / "clip.mp4"
    landed.write_bytes(b"\x00" * 4096)
    svc = SimpleNamespace(
        ok=True, path=str(landed), paths=[str(landed)], title="Clip",
        kind="video", format="mp4", size_bytes=4096, duration_s=9.0,
        service="generic", platform="", route="fetch", want="video",
        quality="720p", format_spec="best[height<=720]",
        size_policy="none", max_bytes=None, over_cap=False,
        delivery="save", delivery_hint="video", downscaled=False,
        watermarked=None, licence="unknown", service_health="unknown",
        failure="", likely_cause="", hint="", stages=["direct"],
        attempts=[], offered_formats=[], metadata={}, seconds=0.1,
        url=URL)
    svc.to_dict = lambda: {k: v for k, v in vars(svc).items()
                           if k != "to_dict"}

    registry = SimpleNamespace(context=SimpleNamespace(db=None),
                               tools={})

    def register(name, **kw):
        def deco(fn):
            registry.tools[name] = fn
            return fn
        return deco
    registry.register = register
    fetch_tool.register(registry)
    media_tool.register(registry)

    with mock.patch("nomorals.media.download_service.download_media",
                    return_value=svc) as dm:
        out = registry.tools["fetch_media"](
            url=URL, quality="720p", size_policy="document", max_mb=10)
        assert out["ok"] and out["path"] == str(landed)
        assert "reply" in out and out["route"] == "fetch"
        req = dm.call_args.args[0]
        assert req.size_policy == "document"
        assert req.max_bytes == 10 * MB

        out = registry.tools["media_download"](URL, quality="720p")
        assert out["bytes"] == 4096 and out["extractor"] == "generic"
        assert out["stages"] == ["direct"] and out["route"] == "fetch"

        finder = VideoFinder(SimpleNamespace())
        out = finder.download(URL, quality="720p")
        assert out["path"] == str(landed) and out["bytes"] == 4096


def test_pipeline_service_delegation_and_policy(tmp_path):
    from nomorals.tools import media_pipeline as pipe

    landed = tmp_path / "clip.mp4"
    landed.write_bytes(b"\x00" * 4096)
    svc = SimpleNamespace(ok=True, path=str(landed),
                          paths=[str(landed)], size_bytes=4096,
                          title="Clip", service="generic", route="chain",
                          kind="video", quality="best",
                          format_spec="bestvideo*+bestaudio/best",
                          platform="")
    context = SimpleNamespace(
        settings=SimpleNamespace(
            resolve=lambda p: tmp_path / p))
    sent = {}
    with mock.patch("nomorals.media.download_service.download_media",
                    return_value=svc) as dm, \
            mock.patch.object(pipe, "safe_path",
                              lambda ctx, p: tmp_path):
        out = pipe.run_pipeline(
            context, URL, "telegram", "123", compress=False,
            size_policy="none", max_mb=0.0001,
            sender=lambda *a, **kw: sent.update(a=a) or
            {"sent": True, "message_id": "1"})
    assert out["ok"] and out["size_policy"] == "none"
    req = dm.call_args.args[0]
    assert req.route == "chain" and req.source_door == "media_pipeline"


def test_cli_download_handler(monkeypatch, capsys):
    import argparse

    from nomorals.cmdline.commands import video as video_cmd

    svc = SimpleNamespace(ok=True, title="Clip", size_bytes=MB,
                          kind="video", quality="720p",
                          path="/tmp/clip.mp4",
                          to_dict=lambda: {"ok": True})
    monkeypatch.setattr(
        "nomorals.media.download_service.download_media",
        lambda req: svc)
    args = argparse.Namespace(url=URL, tail=["720p"], want="",
                              quality="", format="", out="",
                              size_policy="", max_mb=0, playlist="",
                              swarm=False, json=False)
    assert video_cmd.cmd_download(args, None) == 0
    assert "720p" in capsys.readouterr().out
    args.url = ""
    args.tail = []
    assert video_cmd.cmd_download(args, None) == 1
