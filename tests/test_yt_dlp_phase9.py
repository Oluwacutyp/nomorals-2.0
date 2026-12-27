"""yt-dlp slice 9: downstream fetch_route surfacing.

Provenance stamped by tools.media.download must survive the
downloader report, the canonical service result, and the
media_download tool dict — plainly, with residuals named and
garbage/URL/secret-shaped values dropped, never echoed.
"""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.media import download_service as svc
from nomorals.media.downloader import (
    DownloadReport, MediaDownloader, clean_provenance,
    provenance_line)
from nomorals.tools import media


def _landed(tmp, **over):
    path = Path(tmp) / "clip.mp4"
    path.write_bytes(b"DATA")
    result = {"path": str(path), "bytes": 4, "title": "Clip",
              "extractor": "yt_dlp",
              "fetch_route": "guarded_extract",
              "extraction_route": "ytdlp_extract_initial_guarded",
              "extraction_proxy": "ambient",
              "extraction_residual": "extractor_internal_redirects"}
    result.update(over)
    return result


class ProvenanceSurfaceTests(unittest.TestCase):
    def test_fill_success_carries_route_and_summary_names_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = DownloadReport(url="https://example.com/v")
            MediaDownloader._fill_success(report, _landed(tmp), 4)
            self.assertEqual(report.fetch_route, "guarded_extract")
            self.assertEqual(report.extraction_residual,
                             "extractor_internal_redirects")
            self.assertIn("provenance: fetch_route=guarded_extract",
                          report.summary())
            self.assertIn(
                "extraction_residual=extractor_internal_redirects",
                report.summary())

    def test_internal_residual_named_not_hidden(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = DownloadReport(url="https://example.com/v")
            MediaDownloader._fill_success(report, _landed(
                tmp, fetch_route="ytdlp_internal",
                extraction_route="ytdlp_internal_extract",
                residual_reason="ffmpeg_missing",
                ssrf_residual="extractor_internal"), 4)
            line = provenance_line(report)
            self.assertIn("fetch_route=ytdlp_internal", line)
            self.assertIn("residual_reason=ffmpeg_missing", line)
            self.assertIn("ssrf_residual=extractor_internal", line)

    def test_garbage_url_secret_shaped_dropped_never_echoed(self):
        dirty = {"fetch_route": "https://cdn.example.com/x?sig=sekret",
                 "source_route": "guarded extract; rm -rf",
                 "extraction_route": "Bearer abc123",
                 "residual_reason": "ok_token",
                 "extraction_proxy": "http://user:pass@proxy:8080"}
        clean = clean_provenance(dirty)
        self.assertEqual(clean, {"residual_reason": "ok_token"})
        self.assertEqual(provenance_line(dirty), "")
        self.assertNotIn("sekret", str(clean))

    def test_unstamped_stage_empty_not_fake(self):
        report = DownloadReport(url="https://example.com/v")
        MediaDownloader._fill_success(
            report, {"path": "/tmp/x.mp4", "bytes": 1,
                     "title": "x", "extractor": "kit"}, 1)
        self.assertEqual(report.fetch_route, "")
        self.assertNotIn("provenance:", report.summary())

    def test_service_raw_route_surfaces_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            landed = _landed(
                tmp, fetch_route="guarded_extract_audio",
                source_route="guarded_extract_merged")
            result = svc.download_media(
                svc.DownloadRequest(
                    url="https://example.com/v", want="audio",
                    playlist="all", route="raw"),
                raw_fn=lambda req, dest: landed)
            self.assertTrue(result.ok)
            self.assertEqual(result.fetch_route,
                             "guarded_extract_audio")
            self.assertEqual(result.source_route,
                             "guarded_extract_merged")
            self.assertIn("fetch_route=guarded_extract_audio",
                          result.provenance)
            self.assertEqual(result.to_dict()["fetch_route"],
                             "guarded_extract_audio")

    def test_service_chain_route_surfaces_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            landed = _landed(tmp)
            report = DownloadReport(url="https://example.com/v")
            MediaDownloader._fill_success(report, landed, 4)
            result = svc.download_media(
                svc.DownloadRequest(
                    url="https://example.com/v", route="chain"),
                chain_fn=lambda req: report)
            self.assertTrue(result.ok)
            self.assertEqual(result.fetch_route, "guarded_extract")
            self.assertIn("provenance: fetch_route=guarded_extract",
                          result.provenance)

    def test_media_download_tool_surfaces_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            landed = _landed(tmp)
            fake = svc.DownloadResult(
                ok=True, path=landed["path"], paths=[landed["path"]],
                size_bytes=4, title="Clip", service="yt_dlp",
                route="chain", fetch_route="guarded_extract",
                extraction_route="ytdlp_extract_initial_guarded",
                extraction_residual="extractor_internal_redirects",
                provenance=provenance_line(landed))
            tools = {}

            class Registry:
                context = None

                def register(self, name, **kw):
                    def deco(fn):
                        tools[name] = fn
                        return fn
                    return deco

            media.register(Registry())
            with mock.patch.object(svc, "download_media",
                                   return_value=fake):
                out = tools["media_download"](
                    "https://example.com/v")
            self.assertEqual(out["fetch_route"], "guarded_extract")
            self.assertIn("fetch_route=guarded_extract",
                          out["provenance"])
            self.assertNotIn("example.com", out["provenance"])


if __name__ == "__main__":
    unittest.main()
