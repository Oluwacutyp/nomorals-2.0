"""yt-dlp slice 10: bounded guarded live capture."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.core.errors import MediaError
from nomorals.tools import media

LIVE_HLS = """#EXTM3U
#EXT-X-TARGETDURATION:4
#EXT-X-MAP:URI="init.mp4"
#EXTINF:4,
seg1.m4s
#EXTINF:4,
seg2.m4s
#EXTINF:4,
seg3.m4s
#EXTINF:4,
seg4.m4s
"""
LIVE_MPD = """<?xml version="1.0"?>
<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="dynamic"
 mediaPresentationDuration="PT16S">
 <Period><AdaptationSet mimeType="video/mp4">
  <SegmentTemplate timescale="1" duration="4" startNumber="1"
   initialization="init-$RepresentationID$.mp4"
   media="seg-$Number%04d$.m4s"/>
  <Representation id="v1" bandwidth="900"/>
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


def _plan(url="https://cdn.example.com/live.m3u8", kind="hls"):
    return {"kind": "segmented", "segmented": kind, "title": "Live",
            "ext": "mp4", "extractor": "test", "format_id": "live-1",
            "url": url, "http_headers": {"Cookie": "live-secret"},
            "filesize": None, "filesize_approx": None, "role": "",
            "live": True, "live_seconds": 8.0}


class LivePlanTests(unittest.TestCase):
    def test_live_segmented_plan_bounded_window(self):
        info = {"title": "L", "is_live": True,
                "url": "https://cdn.example.com/x.m3u8",
                "protocol": "m3u8_native", "ext": "mp4"}
        plan = media._pick_download_plan(info, live_seconds=30)
        self.assertEqual(plan["kind"], "segmented")
        self.assertTrue(plan["live"])
        self.assertEqual(plan["live_seconds"], 30.0)
        # Swarm single-file contract unchanged.
        with self.assertRaises(MediaError) as ctx:
            media._pick_file_url(info)
        self.assertIn("shape_live", str(ctx.exception))

    def test_live_direct_residual_merged_segmented_plan(self):
        # Slice 11: live merged segmented is a bounded plan;
        # live direct keeps the precise named residual.
        direct = {"title": "L", "is_live": True,
                  "url": "https://cdn.example.com/x.mp4",
                  "protocol": "https", "ext": "mp4"}
        with self.assertRaises(MediaError) as ctx:
            media._pick_download_plan(direct)
        self.assertIn("shape_live_direct", str(ctx.exception))
        merged = {"title": "L", "is_live": True,
                  "requested_formats": [
                      {"url": "https://cdn.example.com/v.m3u8",
                       "protocol": "m3u8_native", "vcodec": "avc",
                       "acodec": "none", "ext": "mp4"},
                      {"url": "https://cdn.example.com/a.m3u8",
                       "protocol": "m3u8_native", "vcodec": "none",
                       "acodec": "aac", "ext": "m4a"}]}
        plan = media._pick_download_plan(merged)
        self.assertEqual(plan["kind"], "merged")
        self.assertTrue(plan["live"])

    def test_garbage_live_seconds_bad_input_no_echo(self):
        for bad in (0, -5, "soon-secret", True, 999999):
            with self.assertRaises(MediaError) as ctx:
                media._valid_live_seconds(bad)
            self.assertIn("bad_input: live_seconds",
                          str(ctx.exception))
            self.assertNotIn("soon-secret", str(ctx.exception))


class LiveParseTests(unittest.TestCase):
    def test_hls_live_tail_window_init_first(self):
        parsed = media._parse_hls(
            LIVE_HLS, "https://cdn.example.com/live.m3u8",
            live_seconds=8)
        self.assertTrue(parsed["live"])
        self.assertEqual(parsed["segments"], [
            "https://cdn.example.com/init.mp4",
            "https://cdn.example.com/seg3.m4s",
            "https://cdn.example.com/seg4.m4s"])
        self.assertEqual(parsed["captured_seconds"], 8.0)
        self.assertEqual(parsed["live_window_seconds"], 8.0)

    def test_hls_live_no_durations_named_residual(self):
        text = "#EXTM3U\na.ts\nb.ts\n"
        with self.assertRaises(MediaError) as ctx:
            media._parse_hls(text, "https://cdn.example.com/x.m3u8")
        self.assertIn("shape_live", str(ctx.exception))

    def test_dash_dynamic_tail_and_open_timeline_residual(self):
        parsed = media._parse_dash(
            LIVE_MPD, "https://cdn.example.com/manifest.mpd",
            live_seconds=8)
        self.assertTrue(parsed["live"])
        self.assertEqual(parsed["segments"], [
            "https://cdn.example.com/init-v1.mp4",
            "https://cdn.example.com/seg-0003.m4s",
            "https://cdn.example.com/seg-0004.m4s"])
        open_mpd = LIVE_MPD.replace(
            'duration="4"', 'duration="4"').replace(
            "</SegmentTemplate>", "</SegmentTemplate>")
        timeline = LIVE_MPD.replace(
            """<SegmentTemplate timescale="1" duration="4" startNumber="1"
   initialization="init-$RepresentationID$.mp4"
   media="seg-$Number%04d$.m4s"/>""",
            """<SegmentTemplate timescale="1" startNumber="1"
   initialization="init-$RepresentationID$.mp4"
   media="seg-$Number%04d$.m4s">
   <SegmentTimeline><S d="4" r="-1"/></SegmentTimeline>
  </SegmentTemplate>""")
        self.assertNotEqual(timeline, open_mpd)
        with self.assertRaises(MediaError) as ctx:
            media._parse_dash(
                timeline, "https://cdn.example.com/manifest.mpd")
        self.assertIn("shape_live_dash_open_timeline",
                      str(ctx.exception))


class GuardedLiveTests(unittest.TestCase):
    def setUp(self):
        _FakeKit.calls = []
        _FakeKit.bodies = {
            "https://cdn.example.com/live.m3u8": LIVE_HLS.encode(),
            "https://cdn.example.com/init.mp4": b"INIT",
            "https://cdn.example.com/seg1.m4s": b"1111",
            "https://cdn.example.com/seg2.m4s": b"2222",
            "https://cdn.example.com/seg3.m4s": b"3333",
            "https://cdn.example.com/seg4.m4s": b"4444",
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
            return media.download("https://example.com/live",
                                  self.tmp.name, **kw)

    def test_live_guarded_window_provenance_no_secret(self):
        out = self._download(live_seconds=8)
        self.assertEqual(out["fetch_route"], "guarded_extract_live")
        self.assertTrue(out["live"])
        self.assertEqual(out["live_window_seconds"], 8.0)
        self.assertEqual(out["live_captured_seconds"], 8.0)
        self.assertEqual(out["segments"], 3)
        self.assertEqual(Path(out["path"]).read_bytes(),
                         b"INIT33334444")
        fetched = [call[0] for call in _FakeKit.calls]
        self.assertNotIn("https://cdn.example.com/seg1.m4s", fetched)
        self.assertNotIn("live-secret", repr(out))
        self.assertTrue(all(
            call[2]["headers"] == {"Cookie": "live-secret"}
            for call in _FakeKit.calls))

    def test_live_private_segment_ssrf_terminal_no_fallback(self):
        def guard(url):
            if "seg4" in url:
                raise ValueError("private")

        with mock.patch.object(media, "validate_public_url", guard), \
                mock.patch.object(media, "_download_python_api") as api, \
                self.assertRaises(MediaError) as ctx:
            self._download(live_seconds=8)
        self.assertIn("ssrf_block: resolved_url[segment]",
                      str(ctx.exception))
        api.assert_not_called()
        fetched = [call[0] for call in _FakeKit.calls]
        self.assertNotIn("https://cdn.example.com/seg3.m4s", fetched)

    def test_live_cap_terminal_and_garbage_before_egress(self):
        with mock.patch.object(media, "_download_python_api") as api, \
                self.assertRaises(MediaError) as ctx:
            self._download(live_seconds=8, max_bytes=6)
        self.assertIn("size_cap", str(ctx.exception))
        api.assert_not_called()
        _FakeKit.calls = []
        with self.assertRaises(MediaError) as ctx:
            self._download(live_seconds="never-secret")
        self.assertIn("bad_input: live_seconds", str(ctx.exception))
        self.assertNotIn("never-secret", str(ctx.exception))
        self.assertEqual(_FakeKit.calls, [])


if __name__ == "__main__":
    unittest.main()
