"""yt-dlp slice 3: merged A/V guarded dual-fetch + local merge."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.core.errors import MediaError
from nomorals.tools import media


def _info(**kw):
    base = {
        "title": "Clip", "extractor_key": "test",
        "requested_formats": [
            {"url": "https://cdn.example.com/audio.m4a", "ext": "m4a",
             "protocol": "https", "format_id": "140",
             "vcodec": "none", "acodec": "mp4a.40.2",
             "filesize": 5, "filesize_approx": None,
             "http_headers": {"Cookie": "audio-secret=<redacted>"}},
            {"url": "https://cdn.example.com/video.mp4", "ext": "mp4",
             "protocol": "https", "format_id": "137",
             "vcodec": "avc1.640028", "acodec": "none",
             "filesize": 10, "filesize_approx": None,
             "http_headers": {"Cookie": "video-secret=<redacted>"}},
        ],
    }
    base.update(kw)
    return base


def _plan(**kw):
    plan = media._pick_merged_streams(_info())
    plan.update(kw)
    return plan


def _ok():
    return SimpleNamespace(ok=True, error="", error_code="",
                           restarted=False)


class _FakeKit:
    calls = []
    reports = []

    def download(self, url, dest, **kw):
        _FakeKit.calls.append((url, str(dest), kw))
        report = _FakeKit.reports.pop(0)
        if report.ok:
            size = 10 if "video" in url else 5
            Path(dest).write_bytes(b"x" * size)
        return report


def _fake_ffmpeg(argv, **kw):
    _fake_ffmpeg.calls.append((argv, kw))
    Path(argv[-1]).write_bytes(b"merged-bytes")
    return SimpleNamespace(returncode=0, stderr="")


_fake_ffmpeg.calls = []


class PickMergedTests(unittest.TestCase):
    def test_pick_merged_sorts_video_audio_and_keeps_headers(self):
        plan = _plan()
        self.assertEqual(plan["kind"], "merged")
        self.assertEqual([s["role"] for s in plan["streams"]],
                         ["video", "audio"])
        self.assertEqual(plan["format_id"], "137+140")
        self.assertEqual(plan["streams"][0]["http_headers"],
                         {"Cookie": "video-secret=<redacted>"})
        self.assertEqual(plan["streams"][1]["acodec"], "mp4a.40.2")
        no_sizes = _info(filesize=999)
        for fmt in no_sizes["requested_formats"]:
            fmt.pop("filesize")
        plan = media._pick_merged_streams(no_sizes)
        self.assertEqual([s["filesize"] for s in plan["streams"]],
                         [None, None])

    def test_pick_merged_refuses_unsupported_shapes_named(self):
        three = _info()
        three["requested_formats"] = three["requested_formats"] + [
            {"url": "https://cdn.example.com/extra.mp4", "ext": "mp4",
             "vcodec": "avc1", "acodec": "none"}]
        two_video = _info()
        two_video["requested_formats"][0].update(
            {"ext": "mp4", "vcodec": "avc1", "acodec": "none"})
        segmented = _info()
        segmented["requested_formats"][0].update(
            {"url": "https://cdn.example.com/audio.m3u8",
             "protocol": "m3u8_native"})
        missing_url = _info()
        missing_url["requested_formats"] = \
            missing_url["requested_formats"] + [{"ext": "mp4"}]
        for info, code in [(three, "shape_merged_streams"),
                           (missing_url, "shape_merged_streams"),
                           (two_video, "shape_merged_streams"),
                           (segmented, "shape_segmented")]:
            with self.assertRaises(MediaError) as ctx:
                media._pick_merged_streams(info)
            self.assertTrue(str(ctx.exception).startswith(code + ":"),
                            str(ctx.exception))

    def test_guard_merged_private_second_stream_named(self):
        plan = _plan()
        plan["streams"][1]["url"] = "http://127.0.0.1/admin"

        def guard(url):
            if "127.0.0.1" in url:
                raise MediaError("private address")

        with mock.patch.object(media, "validate_public_url", guard), \
                self.assertRaises(MediaError) as ctx:
            media._guard_resolved(plan)
        self.assertIn("ssrf_block: resolved_url[audio]",
                      str(ctx.exception))

    def test_merge_container_never_transcodes(self):
        video = {"vcodec": "vp9", "ext": "webm"}
        self.assertEqual(
            media._merge_container(video, {"acodec": "opus",
                                           "ext": "webm"}),
            "webm")
        self.assertEqual(
            media._merge_container(video, {"acodec": "mp4a",
                                           "ext": "m4a"}),
            "mkv")


class GuardedMergedTests(unittest.TestCase):
    def setUp(self):
        _FakeKit.calls = []
        _FakeKit.reports = [_ok(), _ok()]
        _fake_ffmpeg.calls = []
        patchers = [
            mock.patch("nomorals.media.download_kit.ResumeDownloader",
                       _FakeKit),
            mock.patch.object(media, "which",
                              return_value="/usr/bin/ffmpeg"),
            mock.patch.object(media.subprocess, "run", _fake_ffmpeg),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _run(self, plan=None, cap=None, reresolve=None):
        return media._download_guarded_merged(
            "https://example.com/watch", Path(self.tmp.name),
            plan or _plan(), cap=cap,
            proxy="http://proxy.example.com:8080", started=0.0,
            timeout=60.0, progress_event=None,
            reresolve=reresolve or (lambda: _plan()))

    def test_dual_fetch_merge_parts_deleted_secret_absent(self):
        out = self._run(cap=20)
        self.assertEqual(out["fetch_route"], "guarded_extract_merged")
        self.assertEqual(out["container"], "mp4")
        self.assertTrue(Path(out["path"]).is_file())
        self.assertEqual(list(Path(self.tmp.name).glob("*.video.*")), [])
        self.assertEqual(list(Path(self.tmp.name).glob("*.audio.*")), [])
        self.assertEqual([call[2]["max_bytes"] for call in _FakeKit.calls],
                         [20, 10])
        self.assertEqual(_FakeKit.calls[0][2]["headers"],
                         {"Cookie": "video-secret=<redacted>"})
        self.assertEqual(_FakeKit.calls[1][2]["proxy"],
                         "http://proxy.example.com:8080")
        argv = _fake_ffmpeg.calls[0][0]
        self.assertIn("copy", argv)
        self.assertIn("0:v:0", argv)
        self.assertIn("1:a:0", argv)
        self.assertNotIn("secret=<redacted>", repr(out) + repr(argv))
        self.assertNotIn("cdn.example.com", repr(argv))

    def test_exact_sum_cap_refused_before_fetch_approx_not(self):
        with self.assertRaises(MediaError) as ctx:
            self._run(cap=14)
        self.assertIn("size_cap", str(ctx.exception))
        self.assertEqual(_FakeKit.calls, [])
        plan = _plan()
        for stream in plan["streams"]:
            stream["filesize"] = None
            stream["filesize_approx"] = 999
        out = self._run(plan=plan, cap=20)
        self.assertEqual(out["fetch_route"], "guarded_extract_merged")

    def test_ffmpeg_missing_refused_before_fetch(self):
        with mock.patch.object(media, "which", return_value=None):
            with self.assertRaises(MediaError) as ctx:
                self._run()
        self.assertTrue(str(ctx.exception).startswith("ffmpeg_missing"))
        self.assertEqual(_FakeKit.calls, [])

    def test_merge_failure_keeps_parts_no_dest(self):
        def fail(argv, **kw):
            return SimpleNamespace(returncode=1, stderr="bad stream")
        with mock.patch.object(media.subprocess, "run", fail):
            with self.assertRaises(MediaError) as ctx:
                self._run()
        self.assertIn("merge_failed", str(ctx.exception))
        self.assertIn("parts kept", str(ctx.exception))
        self.assertEqual(
            len(list(Path(self.tmp.name).glob("Clip.*.*"))), 2)
        self.assertFalse((Path(self.tmp.name) / "Clip.mp4").exists())

    def test_403_second_stream_reresolves_once(self):
        _FakeKit.reports = [
            _ok(),
            SimpleNamespace(ok=False, error="HTTP 403",
                            error_code="fetch_failed", restarted=False),
            _ok(), _ok()]
        fresh = _plan()
        fresh["streams"][0]["url"] = "https://cdn.example.com/video2.mp4"
        fresh["streams"][1]["url"] = "https://cdn.example.com/audio2.m4a"
        out = self._run(reresolve=lambda: fresh)
        self.assertTrue(out["reresolved"])
        self.assertEqual(len(_FakeKit.calls), 4)
        self.assertEqual(_FakeKit.calls[2][0],
                         "https://cdn.example.com/video2.mp4")

    def test_disk_space_refused_before_fetch(self):
        with mock.patch.object(media.shutil, "disk_usage",
                               return_value=SimpleNamespace(free=1)):
            with self.assertRaises(MediaError) as ctx:
                self._run()
        self.assertIn("disk_space", str(ctx.exception))
        self.assertEqual(_FakeKit.calls, [])


class MergedRoutingTests(unittest.TestCase):
    def test_merged_ffmpeg_missing_internal_residual_named(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(media, "validate_public_url",
                                  lambda url: None), \
                mock.patch.object(media, "load_optional",
                                  return_value=object()), \
                mock.patch.object(media, "resolve_download_plan",
                                  return_value=_plan()), \
                mock.patch.object(media, "which", return_value=None), \
                mock.patch.object(
                    media, "_download_python_api",
                    return_value={"path": "/x", "bytes": 1}):
            out = media.download("https://example.com/watch", tmp)
        self.assertEqual(out["fetch_route"], "ytdlp_internal")
        self.assertEqual(out["residual_reason"], "ffmpeg_missing")

    def test_merged_route_guarded_through_download(self):
        _FakeKit.calls = []
        _FakeKit.reports = [_ok(), _ok()]
        _fake_ffmpeg.calls = []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(media, "validate_public_url",
                                  lambda url: None), \
                mock.patch.object(media, "load_optional",
                                  return_value=object()), \
                mock.patch.object(media, "resolve_download_plan",
                                  return_value=_plan()), \
                mock.patch.object(media, "which",
                                  return_value="/usr/bin/ffmpeg"), \
                mock.patch(
                    "nomorals.media.download_kit.ResumeDownloader",
                    _FakeKit), \
                mock.patch.object(media.subprocess, "run",
                                  _fake_ffmpeg):
            out = media.download("https://example.com/watch", tmp,
                                 max_bytes=20)
        self.assertEqual(out["fetch_route"], "guarded_extract_merged")
        self.assertEqual(out["stream_format_ids"], ["137", "140"])


if __name__ == "__main__":
    unittest.main()
