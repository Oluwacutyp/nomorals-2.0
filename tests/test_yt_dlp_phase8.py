"""yt-dlp slice 8: merged-stream audio on the guarded route."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.core.errors import MediaError
from nomorals.tools import media


def _ok():
    return SimpleNamespace(ok=True, error="", error_code="",
                           restarted=False)


class _FakeKit:
    bodies = {}
    calls = []

    def download(self, url, dest, **kw):
        _FakeKit.calls.append((url, str(dest), kw))
        body = _FakeKit.bodies.get(url)
        if body is None:
            return SimpleNamespace(ok=False, error="HTTP 404",
                                   error_code="", restarted=False)
        Path(dest).write_bytes(body)
        return _ok()


def _stream(role, ext, url, **over):
    stream = {"role": role, "ext": ext, "url": url,
              "title": "Song", "uploader": "Singer",
              "extractor": "test", "format_id": role + "1",
              "http_headers": {"Cookie": "merged-secret"},
              "filesize": None, "filesize_approx": None,
              "protocol": "https", "vcodec": "", "acodec": "",
              "segmented": ""}
    stream.update(over)
    return stream


def _merged_plan(**over):
    plan = {"kind": "merged", "title": "Song",
            "extractor": "test", "format_id": "video1+audio1",
            "streams": [
                _stream("video", "mp4",
                        "https://cdn.example.com/v.mp4"),
                _stream("audio", "m4a",
                        "https://cdn.example.com/a.m4a")]}
    plan.update(over)
    return plan


class GuardedMergedAudioTests(unittest.TestCase):
    def setUp(self):
        _FakeKit.calls = []
        _FakeKit.bodies = {
            "https://cdn.example.com/v.mp4": b"VIDEODATA",
            "https://cdn.example.com/a.m4a": b"AUDIODATA",
        }
        self.ffmpeg_calls = []

        def fake_ffmpeg(argv, **kw):
            self.ffmpeg_calls.append(argv)
            body = b"MERGED" if "copy" in argv else b"MP3DATA"
            Path(argv[-1]).write_bytes(body)
            return SimpleNamespace(returncode=0, stderr="")

        patchers = [
            mock.patch.object(media, "validate_public_url",
                              lambda url: None),
            mock.patch.object(media, "load_optional",
                              return_value=object()),
            mock.patch.object(
                media, "which",
                lambda name: "/usr/bin/" + name),
            mock.patch("nomorals.media.download_kit.ResumeDownloader",
                       _FakeKit),
            mock.patch.object(media.subprocess, "run", fake_ffmpeg),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _download(self, plan=None, **kw):
        kw.setdefault("audio_only", True)
        with mock.patch.object(
                media, "resolve_download_plan",
                return_value=plan or _merged_plan()):
            return media.download("https://example.com/watch",
                                  self.tmp.name, **kw)

    def test_merged_audio_dual_guarded_mp3_provenance(self):
        out = self._download(proxy="http://proxy.example:8080")
        self.assertEqual(out["fetch_route"],
                         "guarded_extract_audio")
        self.assertEqual(out["source_route"],
                         "guarded_extract_merged")
        self.assertEqual(out["audio_format"], "mp3")
        self.assertTrue(out["merged"])
        self.assertTrue(out["path"].endswith("Song.mp3"))
        self.assertEqual(Path(out["path"]).read_bytes(), b"MP3DATA")
        self.assertNotIn("merged-secret", repr(out))
        self.assertNotIn("merged-secret",
                         repr(self.ffmpeg_calls))
        urls = [call[0] for call in _FakeKit.calls]
        self.assertEqual(urls, ["https://cdn.example.com/v.mp4",
                                "https://cdn.example.com/a.m4a"])
        for call in _FakeKit.calls:
            self.assertEqual(call[2]["headers"],
                             {"Cookie": "merged-secret"})
            self.assertEqual(call[2]["proxy"],
                             "http://proxy.example:8080")
        merge_argv, audio_argv = self.ffmpeg_calls
        self.assertIn("copy", merge_argv)
        self.assertIn("-vn", audio_argv)
        self.assertIn("libmp3lame", audio_argv)
        self.assertIn("title=Song", audio_argv)
        self.assertIn("artist=Singer", audio_argv)
        leftovers = [p.name for p in Path(self.tmp.name).iterdir()]
        self.assertEqual(leftovers, ["Song.mp3"])

    def test_private_audio_stream_ssrf_terminal(self):
        def guard(url):
            if "private" in url:
                raise ValueError("private host")

        info = {"title": "S", "uploader": "U",
                "requested_formats": [
                    {"url": "https://cdn.example.com/v.mp4",
                     "ext": "mp4", "vcodec": "avc", "acodec": "none"},
                    {"url": "https://private.example.com/a.m4a",
                     "ext": "m4a", "vcodec": "none",
                     "acodec": "aac"}]}
        with mock.patch.object(media, "validate_public_url",
                               guard), \
                mock.patch.object(media, "_extract_info",
                                  return_value=info), \
                mock.patch.object(
                    media, "_download_python_api") as api, \
                self.assertRaises(MediaError) as ctx:
            media.download("https://example.com/watch",
                           self.tmp.name, audio_only=True)
        self.assertIn("ssrf_block: resolved_url[audio]",
                      str(ctx.exception))
        api.assert_not_called()
        self.assertEqual(_FakeKit.calls, [])

    def test_exact_sum_cap_refused_prefetch(self):
        plan = _merged_plan()
        plan["streams"][0]["filesize"] = 100
        plan["streams"][1]["filesize"] = 50
        with mock.patch.object(
                media, "_download_python_api") as api, \
                self.assertRaises(MediaError) as ctx:
            self._download(plan=plan, max_bytes=128)
        self.assertIn("size_cap", str(ctx.exception))
        api.assert_not_called()
        self.assertEqual(_FakeKit.calls, [])

    def test_ffmpeg_missing_internal_residual_prefetch(self):
        with mock.patch.object(
                media, "which",
                lambda name: None if name == "ffmpeg"
                else "/usr/bin/" + name), \
                mock.patch.object(
                    media, "_download_python_api",
                    return_value={"path": "/x", "bytes": 1}):
            out = self._download()
        self.assertEqual(out["fetch_route"], "ytdlp_internal")
        self.assertEqual(out["residual_reason"], "ffmpeg_missing")
        self.assertEqual(_FakeKit.calls, [])

    def test_conversion_failure_terminal_source_kept(self):
        def ffmpeg(argv, **kw):
            if "copy" in argv:
                Path(argv[-1]).write_bytes(b"MERGED")
                return SimpleNamespace(returncode=0, stderr="")
            return SimpleNamespace(returncode=1,
                                   stderr="no audio stream")

        with mock.patch.object(media.subprocess, "run", ffmpeg), \
                mock.patch.object(
                    media, "_download_python_api") as api, \
                self.assertRaises(MediaError) as ctx:
            self._download()
        self.assertIn("audio_postprocess_failed",
                      str(ctx.exception))
        api.assert_not_called()
        kept = [p.name for p in Path(self.tmp.name).iterdir()]
        self.assertEqual(len(kept), 1)
        self.assertIn("audio-source", kept[0])

    def test_playlist_merged_audio_entry_lands_mp3(self):
        rows = [{"index": 1, "url": "https://example.com/a",
                 "title": "A", "id": "a1", "error": ""}]
        with mock.patch.object(
                media, "_resolve_playlist_entries",
                return_value=("Mix", rows)), \
                mock.patch.object(
                    media, "resolve_download_plan",
                    return_value=_merged_plan()):
            out = media.download("https://example.com/list",
                                 self.tmp.name, audio_only=True,
                                 playlist="all")
        self.assertEqual(out["fetch_route"],
                         "guarded_extract_playlist")
        self.assertEqual(out["audio_format"], "mp3")
        self.assertFalse(out["partial"])
        self.assertTrue(out["paths"][0].endswith(".mp3"))

    def test_garbage_bad_input_by_field_no_echo(self):
        for kw, field in [({"audio_only": "yes"}, "audio_only"),
                          ({"playlist": "everything"}, "playlist")]:
            with self.assertRaises(MediaError) as ctx:
                media.download("https://example.com/watch",
                               self.tmp.name, **kw)
            self.assertIn(f"bad_input: {field}",
                          str(ctx.exception))
            self.assertNotIn("everything", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
