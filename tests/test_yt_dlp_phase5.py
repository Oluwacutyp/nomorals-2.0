"""yt-dlp slice 5: HLS/DASH guarded segmented route."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.core.errors import MediaError
from nomorals.tools import media

MASTER = """#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=100
low/index.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=900
hi/index.m3u8
"""
MEDIA = """#EXTM3U
#EXT-X-TARGETDURATION:4
#EXT-X-MAP:URI="init.mp4"
#EXTINF:4,
seg1.m4s
#EXTINF:4,
seg2.m4s
#EXT-X-ENDLIST
"""
MPD = """<?xml version="1.0"?>
<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static"
 mediaPresentationDuration="PT12S">
 <Period><AdaptationSet mimeType="video/mp4">
  <SegmentTemplate timescale="1" duration="4" startNumber="1"
   initialization="init-$RepresentationID$.mp4"
   media="seg-$Number%04d$.m4s"/>
  <Representation id="v1" bandwidth="100"/>
  <Representation id="v2" bandwidth="900"/>
 </AdaptationSet></Period>
</MPD>
"""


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
            return SimpleNamespace(
                ok=False, error="HTTP 404", error_code="",
                restarted=False)
        Path(dest).write_bytes(body)
        return _ok()


def _plan(url="https://cdn.example.com/master.m3u8", kind="hls"):
    return {"kind": "segmented", "segmented": kind, "title": "Clip",
            "ext": "mp4", "extractor": "test", "format_id": "hls-1",
            "url": url, "http_headers": {"Cookie": "seg-secret"},
            "filesize": None, "filesize_approx": None, "role": ""}


class SegmentedPlanTests(unittest.TestCase):
    def test_pick_plan_segmented_single_swarm_still_refuses(self):
        info = {"title": "C", "url": "https://cdn.example.com/x.m3u8",
                "protocol": "m3u8_native", "ext": "mp4"}
        plan = media._pick_download_plan(info)
        self.assertEqual(plan["kind"], "segmented")
        self.assertEqual(plan["segmented"], "hls")
        with self.assertRaises(MediaError) as ctx:
            media._pick_file_url(info)
        self.assertIn("shape_segmented", str(ctx.exception))
        dash = media._pick_download_plan(
            {"title": "C", "url": "https://cdn.example.com/x.mpd?sig=1",
             "protocol": "http_dash_segments", "ext": "mp4"})
        self.assertEqual(dash["segmented"], "dash")


class HlsParseTests(unittest.TestCase):
    def test_master_picks_highest_bandwidth(self):
        parsed = media._parse_hls(
            MASTER, "https://cdn.example.com/master.m3u8")
        self.assertEqual(parsed["variant"],
                         "https://cdn.example.com/hi/index.m3u8")

    def test_media_init_first_and_named_refusals(self):
        parsed = media._parse_hls(
            MEDIA, "https://cdn.example.com/hi/index.m3u8")
        self.assertEqual(parsed["segments"], [
            "https://cdn.example.com/hi/init.mp4",
            "https://cdn.example.com/hi/seg1.m4s",
            "https://cdn.example.com/hi/seg2.m4s"])
        # Slice 10: no ENDLIST is bounded live capture, not refused.
        live = media._parse_hls(
            MEDIA.replace("#EXT-X-ENDLIST", ""),
            "https://cdn.example.com/hi/index.m3u8", live_seconds=4)
        self.assertTrue(live["live"])
        self.assertEqual(live["segments"], [
            "https://cdn.example.com/hi/init.mp4",
            "https://cdn.example.com/hi/seg2.m4s"])
        for text, code in [
                ("#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI=\"k\"\n"
                 "#EXTINF:4,\na.ts\n#EXT-X-ENDLIST\n",
                 "shape_segmented_encrypted"),
                ("garbage", "shape_segmented_unsupported")]:
            with self.assertRaises(MediaError) as ctx:
                media._parse_hls(text, "https://cdn.example.com/x.m3u8")
            self.assertIn(code, str(ctx.exception))


class DashParseTests(unittest.TestCase):
    def test_template_highest_representation(self):
        parsed = media._parse_dash(
            MPD, "https://cdn.example.com/manifest.mpd")
        self.assertEqual(parsed["segments"], [
            "https://cdn.example.com/init-v2.mp4",
            "https://cdn.example.com/seg-0001.m4s",
            "https://cdn.example.com/seg-0002.m4s",
            "https://cdn.example.com/seg-0003.m4s"])

    def test_dynamic_and_garbage_named(self):
        # Slice 10: dynamic MPD captures a bounded live tail.
        live = media._parse_dash(
            MPD.replace('type="static"', 'type="dynamic"'),
            "https://cdn.example.com/x.mpd", live_seconds=4)
        self.assertTrue(live["live"])
        self.assertEqual(live["segments"], [
            "https://cdn.example.com/init-v2.mp4",
            "https://cdn.example.com/seg-0003.m4s"])
        with self.assertRaises(MediaError) as ctx:
            media._parse_dash("not xml", "https://cdn.example.com/x.mpd")
        self.assertIn("shape_segmented_unsupported",
                      str(ctx.exception))


class GuardedSegmentedTests(unittest.TestCase):
    def setUp(self):
        _FakeKit.calls = []
        _FakeKit.bodies = {
            "https://cdn.example.com/master.m3u8": MASTER.encode(),
            "https://cdn.example.com/hi/index.m3u8": MEDIA.encode(),
            "https://cdn.example.com/hi/init.mp4": b"INIT",
            "https://cdn.example.com/hi/seg1.m4s": b"AAAA",
            "https://cdn.example.com/hi/seg2.m4s": b"BBBB",
        }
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

    def _download(self, plan=None, **kw):
        with mock.patch.object(
                media, "resolve_download_plan",
                return_value=plan or _plan()):
            return media.download("https://example.com/watch",
                                  self.tmp.name, **kw)

    def test_hls_guarded_concat_provenance_no_secret(self):
        seen = []
        out = self._download(
            progress_segments=lambda d, t: seen.append((d, t)))
        self.assertEqual(out["fetch_route"],
                         "guarded_extract_segmented")
        self.assertEqual(out["segmented"], "hls")
        self.assertEqual(out["segments"], 3)
        self.assertEqual(Path(out["path"]).read_bytes(),
                         b"INITAAAABBBB")
        self.assertEqual(seen, [(1, 3), (2, 3), (3, 3)])
        self.assertNotIn("seg-secret", repr(out))
        self.assertTrue(all(
            call[2]["headers"] == {"Cookie": "seg-secret"}
            for call in _FakeKit.calls))

    def test_dash_guarded(self):
        _FakeKit.bodies = {
            "https://cdn.example.com/manifest.mpd": MPD.encode(),
            "https://cdn.example.com/init-v2.mp4": b"I",
            "https://cdn.example.com/seg-0001.m4s": b"1",
            "https://cdn.example.com/seg-0002.m4s": b"2",
            "https://cdn.example.com/seg-0003.m4s": b"3",
        }
        out = self._download(plan=_plan(
            "https://cdn.example.com/manifest.mpd", "dash"))
        self.assertEqual(out["fetch_route"],
                         "guarded_extract_segmented")
        self.assertEqual(Path(out["path"]).read_bytes(), b"I123")

    def test_private_segment_ssrf_terminal_no_fallback(self):
        def guard(url):
            if "seg2" in url:
                raise ValueError("private")

        with mock.patch.object(media, "validate_public_url", guard), \
                mock.patch.object(media, "_download_python_api") as api, \
                self.assertRaises(MediaError) as ctx:
            self._download()
        self.assertIn("ssrf_block: resolved_url[segment]",
                      str(ctx.exception))
        api.assert_not_called()
        fetched = [call[0] for call in _FakeKit.calls]
        self.assertNotIn("https://cdn.example.com/hi/seg1.m4s",
                         fetched)

    def test_encrypted_keeps_internal_residual_named(self):
        _FakeKit.bodies["https://cdn.example.com/master.m3u8"] = (
            b"#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI=\"k\"\n"
            b"#EXTINF:4,\na.ts\n#EXT-X-ENDLIST\n")
        with mock.patch.object(
                media, "_download_python_api",
                return_value={"path": "/x", "bytes": 1}):
            out = self._download()
        self.assertEqual(out["fetch_route"], "ytdlp_internal")
        self.assertEqual(out["residual_reason"],
                         "shape_segmented_encrypted")

    def test_cap_remaining_budget_terminal(self):
        with mock.patch.object(media, "_download_python_api") as api, \
                self.assertRaises(MediaError) as ctx:
            self._download(max_bytes=10)
        self.assertIn("size_cap", str(ctx.exception))
        api.assert_not_called()
        seg_caps = [call[2]["max_bytes"] for call in _FakeKit.calls
                    if "seg" in call[0] or "init" in call[0]]
        self.assertEqual(seg_caps, [10, 6, 2])


if __name__ == "__main__":
    unittest.main()
