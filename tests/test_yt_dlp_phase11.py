"""yt-dlp slice 11: live residuals — merged segmented, DASH open
timeline anchored by availabilityStartTime, duration-less shapes
bounded by TARGETDURATION / SegmentList duration.  Live direct
keeps a precise named residual (guarded kit has no time-bounded
streaming capture; raw HTTP would bypass SSRF/proxy guards)."""
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.core.errors import MediaError
from nomorals.tools import media

AST = "2026-01-01T00:00:00Z"
AST_EPOCH = datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp()


def _mpd(body, extra=""):
    return f"""<?xml version="1.0"?>
<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="dynamic" {extra}>
 <Period><AdaptationSet mimeType="video/mp4">
  {body}
  <Representation id="v1" bandwidth="900"/>
 </AdaptationSet></Period>
</MPD>
"""


OPEN_TIMELINE = _mpd(
    """<SegmentTemplate timescale="1" startNumber="1"
   initialization="init-$RepresentationID$.mp4"
   media="seg-$Number%04d$.m4s">
   <SegmentTimeline><S d="4" r="-1"/></SegmentTimeline>
  </SegmentTemplate>""",
    f'availabilityStartTime="{AST}"')

DURATION_TEMPLATE = _mpd(
    """<SegmentTemplate timescale="1" duration="4" startNumber="1"
   initialization="init-$RepresentationID$.mp4"
   media="seg-$Number%04d$.m4s"/>""",
    f'availabilityStartTime="{AST}"')

SEGMENT_LIST = _mpd(
    """<SegmentList timescale="1" duration="4">
   <Initialization sourceURL="init.mp4"/>
   <SegmentURL media="s1.m4s"/><SegmentURL media="s2.m4s"/>
   <SegmentURL media="s3.m4s"/><SegmentURL media="s4.m4s"/>
  </SegmentList>""")


class LiveMergedPlanTests(unittest.TestCase):
    def test_live_merged_segmented_plan(self):
        info = {"title": "L", "is_live": True,
                "requested_formats": [
                    {"url": "https://cdn.example.com/v.m3u8",
                     "protocol": "m3u8_native", "vcodec": "avc",
                     "acodec": "none", "ext": "mp4"},
                    {"url": "https://cdn.example.com/a.m3u8",
                     "protocol": "m3u8_native", "vcodec": "none",
                     "acodec": "aac", "ext": "m4a"}]}
        plan = media._pick_download_plan(info, live_seconds=30)
        self.assertEqual(plan["kind"], "merged")
        self.assertTrue(plan["live"])
        self.assertEqual(plan["live_seconds"], 30.0)
        self.assertEqual([s["segmented"] for s in plan["streams"]],
                         ["hls", "hls"])

    def test_live_direct_precise_residual(self):
        direct = {"title": "L", "is_live": True,
                  "url": "https://cdn.example.com/x.mp4",
                  "protocol": "https", "ext": "mp4"}
        with self.assertRaises(MediaError) as ctx:
            media._pick_download_plan(direct)
        self.assertIn("shape_live_direct", str(ctx.exception))

    def test_live_merged_direct_precise_residual(self):
        merged = {"title": "L", "is_live": True,
                  "requested_formats": [
                      {"url": "https://cdn.example.com/v.mp4",
                       "protocol": "https", "vcodec": "avc",
                       "acodec": "none", "ext": "mp4"},
                      {"url": "https://cdn.example.com/a.m4a",
                       "protocol": "https", "vcodec": "none",
                       "acodec": "aac", "ext": "m4a"}]}
        with self.assertRaises(MediaError) as ctx:
            media._pick_download_plan(merged)
        self.assertIn("shape_live_merged_direct",
                      str(ctx.exception))


class DashOpenTimelineTests(unittest.TestCase):
    def test_open_timeline_ast_bounded_tail(self):
        parsed = media._parse_dash(
            OPEN_TIMELINE, "https://cdn.example.com/manifest.mpd",
            live_seconds=8, now_epoch=AST_EPOCH + 40)
        self.assertTrue(parsed["live"])
        self.assertEqual(parsed["segments"], [
            "https://cdn.example.com/init-v1.mp4",
            "https://cdn.example.com/seg-0009.m4s",
            "https://cdn.example.com/seg-0010.m4s"])
        self.assertEqual(parsed["captured_seconds"], 8.0)

    def test_open_timeline_no_ast_residual(self):
        text = OPEN_TIMELINE.replace(
            f' availabilityStartTime="{AST}"', "")
        with self.assertRaises(MediaError) as ctx:
            media._parse_dash(
                text, "https://cdn.example.com/manifest.mpd",
                now_epoch=AST_EPOCH + 40)
        self.assertIn("shape_live_dash_open_timeline",
                      str(ctx.exception))

    def test_open_timeline_buffer_depth_limits_window(self):
        text = OPEN_TIMELINE.replace(
            f'availabilityStartTime="{AST}"',
            f'availabilityStartTime="{AST}" '
            'timeShiftBufferDepth="PT8S"')
        parsed = media._parse_dash(
            text, "https://cdn.example.com/manifest.mpd",
            live_seconds=120, now_epoch=AST_EPOCH + 40)
        self.assertEqual(parsed["segments"][-2:], [
            "https://cdn.example.com/seg-0009.m4s",
            "https://cdn.example.com/seg-0010.m4s"])
        self.assertEqual(parsed["captured_seconds"], 8.0)
        self.assertEqual(parsed["live_window_seconds"], 120.0)

    def test_duration_template_ast_no_presentation_duration(self):
        parsed = media._parse_dash(
            DURATION_TEMPLATE,
            "https://cdn.example.com/manifest.mpd",
            live_seconds=8, now_epoch=AST_EPOCH + 40)
        self.assertEqual(parsed["segments"][-2:], [
            "https://cdn.example.com/seg-0009.m4s",
            "https://cdn.example.com/seg-0010.m4s"])

    def test_segment_list_duration_dynamic_tail(self):
        parsed = media._parse_dash(
            SEGMENT_LIST, "https://cdn.example.com/manifest.mpd",
            live_seconds=8)
        self.assertTrue(parsed["live"])
        self.assertEqual(parsed["segments"], [
            "https://cdn.example.com/init.mp4",
            "https://cdn.example.com/s3.m4s",
            "https://cdn.example.com/s4.m4s"])
        self.assertEqual(parsed["captured_seconds"], 8.0)


class DurationlessHlsTests(unittest.TestCase):
    def test_targetduration_bounds_durationless_live(self):
        text = ("#EXTM3U\n#EXT-X-TARGETDURATION:4\n"
                "a.ts\nb.ts\nc.ts\nd.ts\n")
        parsed = media._parse_hls(
            text, "https://cdn.example.com/x.m3u8", live_seconds=8)
        self.assertTrue(parsed["live"])
        self.assertEqual(parsed["segments"], [
            "https://cdn.example.com/c.ts",
            "https://cdn.example.com/d.ts"])
        self.assertEqual(parsed["duration_basis"],
                         "targetduration_estimate")
        self.assertEqual(parsed["captured_seconds_estimate"], 8.0)
        self.assertEqual(parsed["captured_seconds"], 0.0)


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


V_HLS = ("#EXTM3U\n#EXT-X-TARGETDURATION:4\n"
         "#EXTINF:4,\nv1.ts\n#EXTINF:4,\nv2.ts\n")
A_HLS = ("#EXTM3U\n#EXT-X-TARGETDURATION:4\n"
         "#EXTINF:4,\na1.ts\n#EXTINF:4,\na2.ts\n")


class GuardedLiveMergedTests(unittest.TestCase):
    def setUp(self):
        _FakeKit.calls = []
        _FakeKit.bodies = {
            "https://cdn.example.com/v.m3u8": V_HLS.encode(),
            "https://cdn.example.com/a.m3u8": A_HLS.encode(),
            "https://cdn.example.com/v1.ts": b"VV11",
            "https://cdn.example.com/v2.ts": b"VV22",
            "https://cdn.example.com/a1.ts": b"AA11",
            "https://cdn.example.com/a2.ts": b"AA22",
        }

        def fake_merge(ffmpeg, video, audio, dest, *, timeout):
            Path(dest).write_bytes(
                Path(video).read_bytes() + Path(audio).read_bytes())

        patchers = [
            mock.patch.object(media, "validate_public_url",
                              lambda url: None),
            mock.patch.object(media, "load_optional",
                              return_value=object()),
            mock.patch.object(media, "which",
                              return_value="/bin/ffmpeg"),
            mock.patch.object(media, "_run_ffmpeg_merge",
                              fake_merge),
            mock.patch("nomorals.media.download_kit.ResumeDownloader",
                       _FakeKit),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.plan = {
            "kind": "merged", "live": True, "live_seconds": 8.0,
            "title": "Live", "extractor": "test",
            "format_id": "v+a",
            "streams": [
                {"url": "https://cdn.example.com/v.m3u8",
                 "title": "Live", "ext": "mp4", "role": "video",
                 "segmented": "hls", "vcodec": "avc",
                 "acodec": "", "format_id": "v",
                 "http_headers": {"Cookie": "live-secret"},
                 "filesize": None, "filesize_approx": None},
                {"url": "https://cdn.example.com/a.m3u8",
                 "title": "Live", "ext": "m4a", "role": "audio",
                 "segmented": "hls", "vcodec": "",
                 "acodec": "aac", "format_id": "a",
                 "http_headers": {"Cookie": "live-secret"},
                 "filesize": None, "filesize_approx": None},
            ]}

    def test_live_merged_guarded_provenance_no_secret(self):
        with mock.patch.object(media, "resolve_download_plan",
                               return_value=self.plan):
            out = media.download("https://example.com/live",
                                 self.tmp.name, live_seconds=8)
        self.assertEqual(out["fetch_route"], "guarded_extract_live")
        self.assertTrue(out["live"])
        self.assertTrue(out["merged"])
        self.assertEqual(out["live_captured_seconds"], 8.0)
        self.assertEqual(Path(out["path"]).read_bytes(),
                         b"VV11VV22AA11AA22")
        self.assertNotIn("live-secret", repr(out))

    def test_live_merged_cap_terminal_no_fallback(self):
        with mock.patch.object(media, "resolve_download_plan",
                               return_value=self.plan), \
                mock.patch.object(media, "_download_python_api") as api, \
                self.assertRaises(MediaError) as ctx:
            media.download("https://example.com/live",
                           self.tmp.name, live_seconds=8,
                           max_bytes=10)
        self.assertIn("size_cap", str(ctx.exception))
        api.assert_not_called()


if __name__ == "__main__":
    unittest.main()
