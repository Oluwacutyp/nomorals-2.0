"""yt-dlp slice 4: playlist guarded per-entry loop."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.core.errors import MediaError
from nomorals.tools import media


def _entry(index, **kw):
    base = {"id": f"vid{index}", "title": f"Clip {index}",
            "webpage_url": f"https://example.com/watch?v={index}",
            "url": f"https://cdn.example.com/direct{index}.mp4"}
    base.update(kw)
    return base


def _playlist_info(count=2):
    return {"title": "My Playlist", "extractor_key": "test",
            "entries": [_entry(i) for i in range(1, count + 1)]}


def _single_plan(title="Clip", size=7):
    return {"kind": "single", "title": title, "ext": "mp4",
            "extractor": "test", "format_id": "18",
            "url": "https://cdn.example.com/file.mp4",
            "http_headers": {"Cookie": "entry-secret=<redacted>"},
            "filesize": size, "filesize_approx": None, "role": ""}


def _ok():
    return SimpleNamespace(ok=True, error="", error_code="",
                           restarted=False)


class _FakeKit:
    calls = []

    def download(self, url, dest, **kw):
        _FakeKit.calls.append((url, str(dest), kw))
        Path(dest).write_bytes(b"x" * 7)
        return _ok()


class PlaylistEntryTests(unittest.TestCase):
    def test_entries_prefer_webpage_url_and_honour_cap(self):
        rows = media._playlist_entries(_playlist_info(3), 2)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["url"],
                         "https://example.com/watch?v=1")
        self.assertEqual(rows[1]["id"], "vid2")
        self.assertEqual([row["error"] for row in rows], ["", ""])

    def test_entries_keep_named_failure_rows(self):
        info = {"entries": [None, {"entries": [_entry(9)]},
                            {"id": "x", "title": "No URL"},
                            _entry(4)]}
        rows = media._playlist_entries(info, None)
        self.assertEqual([row["error"] for row in rows],
                         ["entry_unavailable",
                          "shape_playlist_nested", "shape_no_url", ""])
        with self.assertRaises(MediaError) as ctx:
            media._playlist_entries({"entries": []}, None)
        self.assertTrue(str(ctx.exception).startswith(
            "shape_playlist:"))

    def test_garbage_playlist_cap_refused_named(self):
        for bad in (0, -1, True, "3", 1.5):
            with self.assertRaises(MediaError) as ctx:
                media._valid_playlist_cap(bad)
            self.assertIn("bad_input: playlist_cap",
                          str(ctx.exception))
        self.assertIsNone(media._valid_playlist_cap(None))
        self.assertEqual(media._valid_playlist_cap(3), 3)


class GuardedPlaylistTests(unittest.TestCase):
    def setUp(self):
        _FakeKit.calls = []
        patchers = [
            mock.patch.object(media, "validate_public_url",
                              lambda url: None),
            mock.patch.object(media, "load_optional",
                              return_value=object()),
            mock.patch("nomorals.media.download_kit.ResumeDownloader",
                       _FakeKit),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _download(self, info=None, plans=None, **kw):
        plans = plans if plans is not None else [
            _single_plan("Same"), _single_plan("Same")]

        def resolve(url, **_kw):
            plan = plans.pop(0)
            if isinstance(plan, Exception):
                raise plan
            return plan

        with mock.patch.object(
                media, "_extract_info",
                return_value=info or _playlist_info(2)), \
                mock.patch.object(media, "resolve_download_plan",
                                  side_effect=resolve):
            return media.download(
                "https://example.com/playlist", self.tmp.name,
                playlist="all", **kw)

    def test_playlist_guarded_duplicate_titles_labelled(self):
        out = self._download(max_bytes=10)
        self.assertEqual(out["fetch_route"],
                         "guarded_extract_playlist")
        self.assertEqual(out["entries_total"], 2)
        self.assertEqual(out["entries_landed"], 2)
        self.assertFalse(out["partial"])
        self.assertEqual(out["bytes"], 14)
        self.assertEqual(len(set(out["paths"])), 2)
        self.assertIn("- vid1", out["paths"][0])
        self.assertIn("- vid2", out["paths"][1])
        self.assertEqual([call[2]["max_bytes"]
                          for call in _FakeKit.calls], [10, 10])
        self.assertNotIn("entry-secret=<redacted>", repr(out))

    def test_partial_failures_named_no_url_or_secret(self):
        info = {"title": "P", "entries": [
            _entry(1), _entry(2), {"entries": [_entry(9)]}]}
        plans = [_single_plan(),
                 MediaError("ssrf_block: resolved_url: private "
                            "https://127.0.0.1/secret")]
        out = self._download(info=info, plans=plans)
        self.assertTrue(out["partial"])
        self.assertEqual(out["entries_landed"], 1)
        self.assertEqual(out["failures"], [
            {"index": 2, "code": "ssrf_block"},
            {"index": 3, "code": "shape_playlist_nested"}])
        self.assertNotIn("127.0.0.1", repr(out))
        self.assertNotIn("secret", repr(out))

    def test_all_fail_terminal_no_internal_fallback(self):
        plans = [MediaError("shape_segmented: HLS"),
                 MediaError("size_cap: over")]
        with mock.patch.object(media, "_download_python_api") as api, \
                self.assertRaises(MediaError) as ctx:
            self._download(plans=plans)
        self.assertIn("playlist_failed", str(ctx.exception))
        self.assertIn("#1:shape_segmented", str(ctx.exception))
        self.assertIn("#2:size_cap", str(ctx.exception))
        api.assert_not_called()

    def test_extract_failure_internal_residual_named(self):
        with mock.patch.object(
                media, "_extract_info",
                side_effect=MediaError("could not resolve")), \
                mock.patch.object(
                    media, "_download_python_api",
                    return_value={"path": "/x", "bytes": 1}):
            out = media.download("https://example.com/playlist",
                                 self.tmp.name, playlist="all")
        self.assertEqual(out["fetch_route"], "ytdlp_internal")
        self.assertEqual(out["residual_reason"], "extract_failed")

    def test_audio_playlist_ffmpeg_missing_residual(self):
        # Slice 6: audio playlists ride the guarded per-entry
        # route; only ffmpeg missing (pre-fetch) keeps the
        # internal route, residual named ffmpeg_missing.
        with mock.patch.object(
                media, "which",
                lambda name: None if name == "ffmpeg"
                else "/usr/bin/" + name), \
                mock.patch.object(
                    media, "_download_python_api",
                    return_value={"path": "/x", "bytes": 1}):
            out = media.download("https://example.com/playlist",
                                 self.tmp.name, playlist="all",
                                 audio_only=True)
        self.assertEqual(out["fetch_route"], "ytdlp_internal")
        self.assertEqual(out["residual_reason"],
                         "ffmpeg_missing")

    def test_garbage_cap_through_download_refused(self):
        with self.assertRaises(MediaError) as ctx:
            media.download("https://example.com/playlist",
                           self.tmp.name, playlist="all",
                           playlist_cap=0)
        self.assertIn("bad_input: playlist_cap", str(ctx.exception))

    def test_merged_entry_rides_guarded_merge(self):
        merged = media._pick_merged_streams({
            "title": "Merged", "extractor_key": "test",
            "requested_formats": [
                {"url": "https://cdn.example.com/v.mp4",
                 "ext": "mp4", "protocol": "https",
                 "format_id": "137", "vcodec": "avc1",
                 "acodec": "none", "filesize": 7},
                {"url": "https://cdn.example.com/a.m4a",
                 "ext": "m4a", "protocol": "https",
                 "format_id": "140", "vcodec": "none",
                 "acodec": "mp4a", "filesize": 7}]})

        def fake_ffmpeg(argv, **_kw):
            Path(argv[-1]).write_bytes(b"merged!")
            return SimpleNamespace(returncode=0, stderr="")

        info = {"title": "P", "entries": [_entry(1)]}
        with mock.patch.object(media, "which",
                               return_value="/usr/bin/ffmpeg"), \
                mock.patch.object(media.subprocess, "run",
                                  fake_ffmpeg):
            out = self._download(info=info, plans=[merged])
        self.assertEqual(out["fetch_route"],
                         "guarded_extract_playlist")
        self.assertIn("- vid1.mp4", out["path"])
        self.assertEqual(out["bytes"], 7)


class PlaylistExtractArgsTests(unittest.TestCase):
    def test_cli_playlist_args_and_cap(self):
        captured = {}

        def fake_run(argv, **_kw):
            captured["argv"] = argv
            return SimpleNamespace(
                returncode=0, stderr="",
                stdout='{"title": "P", "entries": []}')

        with mock.patch.object(media, "validate_public_url",
                               lambda url: None), \
                mock.patch.object(media, "load_optional",
                                  return_value=None), \
                mock.patch.object(media, "which",
                                  return_value="/usr/bin/yt-dlp"), \
                mock.patch.object(media.subprocess, "run", fake_run), \
                mock.patch("nomorals.media.cookies."
                           "ytdlp_cookie_args_for",
                           return_value=[]):
            info = media._extract_info(
                "https://example.com/playlist",
                format_spec="best", playlist=True, playlist_cap=5)
        self.assertEqual(info["title"], "P")
        argv = captured["argv"]
        self.assertIn("--yes-playlist", argv)
        self.assertEqual(argv[argv.index("--playlist-end") + 1],
                         "5")
        self.assertNotIn("--no-playlist", argv)


if __name__ == "__main__":
    unittest.main()
