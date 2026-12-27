"""yt-dlp slice 6: audio postprocess on the guarded route."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.core.errors import MediaError
from nomorals.tools import media

HLS = ("#EXTM3U\n#EXTINF:4,\nseg1.aac\n#EXTINF:4,\nseg2.aac\n"
       "#EXT-X-ENDLIST\n")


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


def _plan(**over):
    plan = {"kind": "single", "segmented": "", "title": "Song",
            "uploader": "Singer", "ext": "webm",
            "extractor": "test", "format_id": "251",
            "url": "https://cdn.example.com/song.webm",
            "http_headers": {"Cookie": "audio-secret"},
            "filesize": None, "filesize_approx": None, "role": ""}
    plan.update(over)
    return plan


class GuardedAudioTests(unittest.TestCase):
    def setUp(self):
        _FakeKit.calls = []
        _FakeKit.bodies = {
            "https://cdn.example.com/song.webm": b"WEBMDATA",
            "https://cdn.example.com/list.m3u8": HLS.encode(),
            "https://cdn.example.com/seg1.aac": b"AAAA",
            "https://cdn.example.com/seg2.aac": b"BBBB",
        }
        self.ffmpeg_calls = []

        def fake_ffmpeg(argv, **kw):
            self.ffmpeg_calls.append(argv)
            Path(argv[-1]).write_bytes(b"MP3DATA")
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
                return_value=plan or _plan()):
            return media.download("https://example.com/watch",
                                  self.tmp.name, **kw)

    def test_single_audio_guarded_mp3_provenance_no_secret(self):
        out = self._download(proxy="http://proxy.example:8080")
        self.assertEqual(out["fetch_route"],
                         "guarded_extract_audio")
        self.assertEqual(out["source_route"], "guarded_extract")
        self.assertEqual(out["audio_format"], "mp3")
        self.assertTrue(out["path"].endswith("Song.mp3"))
        self.assertEqual(Path(out["path"]).read_bytes(), b"MP3DATA")
        self.assertNotIn("audio-secret", repr(out))
        self.assertNotIn("audio-secret", repr(self.ffmpeg_calls))
        argv = self.ffmpeg_calls[0]
        self.assertIn("-vn", argv)
        self.assertIn("libmp3lame", argv)
        self.assertIn("192k", argv)
        self.assertIn("title=Song", argv)
        self.assertIn("artist=Singer", argv)
        self.assertEqual(_FakeKit.calls[0][2]["headers"],
                         {"Cookie": "audio-secret"})
        self.assertEqual(_FakeKit.calls[0][2]["proxy"],
                         "http://proxy.example:8080")
        leftovers = [p.name for p in Path(self.tmp.name).iterdir()]
        self.assertEqual(leftovers, ["Song.mp3"])

    def test_segmented_audio_guarded_mp3(self):
        out = self._download(plan=_plan(
            kind="segmented", segmented="hls", ext="aac",
            url="https://cdn.example.com/list.m3u8"))
        self.assertEqual(out["fetch_route"],
                         "guarded_extract_audio")
        self.assertEqual(out["source_route"],
                         "guarded_extract_segmented")
        self.assertEqual(out["segments"], 2)
        self.assertTrue(out["path"].endswith("Song.mp3"))

    def test_playlist_audio_partial_named(self):
        rows = [{"index": 1, "url": "https://example.com/a",
                 "title": "A", "id": "a1", "error": ""},
                {"index": 2, "url": "https://example.com/b",
                 "title": "B", "id": "b2", "error": ""}]

        def resolve(url, **kw):
            if url.endswith("/b"):
                raise MediaError("ssrf_block: resolved_url: "
                                 "private")
            return _plan()

        with mock.patch.object(
                media, "_resolve_playlist_entries",
                return_value=("Mix", rows)), \
                mock.patch.object(
                    media, "resolve_download_plan",
                    side_effect=resolve):
            out = media.download("https://example.com/list",
                                 self.tmp.name, audio_only=True,
                                 playlist="all")
        self.assertEqual(out["fetch_route"],
                         "guarded_extract_playlist")
        self.assertEqual(out["audio_format"], "mp3")
        self.assertTrue(out["partial"])
        self.assertEqual(out["entries_landed"], 1)
        self.assertEqual(out["failures"],
                         [{"index": 2, "code": "ssrf_block"}])
        self.assertTrue(out["paths"][0].endswith(".mp3"))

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

    def test_merged_audio_bad_plan_terminal_named(self):
        # Slice 8: merged audio rides the guarded dual-fetch route;
        # a malformed merged plan refuses named, never internal.
        with mock.patch.object(
                media, "_download_python_api") as api, \
                self.assertRaises(MediaError) as ctx:
            self._download(plan=_plan(kind="merged", streams=[]))
        self.assertIn("shape_merged_streams", str(ctx.exception))
        api.assert_not_called()
        self.assertEqual(_FakeKit.calls, [])

    def test_conversion_failure_terminal_source_kept(self):
        def bad_ffmpeg(argv, **kw):
            return SimpleNamespace(returncode=1,
                                   stderr="no audio stream")

        with mock.patch.object(media.subprocess, "run",
                               bad_ffmpeg), \
                mock.patch.object(
                    media, "_download_python_api") as api, \
                self.assertRaises(MediaError) as ctx:
            self._download()
        self.assertIn("audio_postprocess_failed",
                      str(ctx.exception))
        self.assertIn("source kept", str(ctx.exception))
        api.assert_not_called()
        kept = [p.name for p in Path(self.tmp.name).iterdir()]
        self.assertEqual(len(kept), 1)
        self.assertIn("audio-source", kept[0])

    def test_converted_over_cap_terminal(self):
        def big_ffmpeg(argv, **kw):
            Path(argv[-1]).write_bytes(b"X" * 64)
            return SimpleNamespace(returncode=0, stderr="")

        with mock.patch.object(media.subprocess, "run",
                               big_ffmpeg), \
                mock.patch.object(
                    media, "_download_python_api") as api, \
                self.assertRaises(MediaError) as ctx:
            self._download(max_bytes=32)
        self.assertIn("size_cap: converted audio",
                      str(ctx.exception))
        api.assert_not_called()
        self.assertFalse(
            (Path(self.tmp.name) / "Song.mp3").exists())

    def test_private_resolved_audio_ssrf_terminal(self):
        def guard(url):
            if "private" in url:
                raise ValueError("private host")

        info = {"title": "S", "uploader": "U", "ext": "webm",
                "url": "https://private.example.com/s.webm"}
        with mock.patch.object(media, "validate_public_url",
                               guard), \
                mock.patch.object(media, "_extract_info",
                                  return_value=info), \
                mock.patch.object(
                    media, "_download_python_api") as api, \
                self.assertRaises(MediaError) as ctx:
            media.download("https://example.com/watch",
                           self.tmp.name, audio_only=True)
        self.assertIn("ssrf_block: resolved_url",
                      str(ctx.exception))
        api.assert_not_called()
        self.assertEqual(_FakeKit.calls, [])

    def test_garbage_bad_input_by_field_no_echo(self):
        for kw, field in [({"audio_only": "yes"}, "audio_only"),
                          ({"playlist": "everything"}, "playlist"),
                          ({"playlist_cap": "many"},
                           "playlist_cap")]:
            with self.assertRaises(MediaError) as ctx:
                media.download("https://example.com/watch",
                               self.tmp.name, **kw)
            self.assertIn(f"bad_input: {field}",
                          str(ctx.exception))
            self.assertNotIn("everything", str(ctx.exception))
            self.assertNotIn("many", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
