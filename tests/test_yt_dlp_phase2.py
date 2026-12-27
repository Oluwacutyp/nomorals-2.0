"""yt-dlp phase 2: extract-only guarded fetch (claim 27)."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.core.errors import MediaError
from nomorals.tools import media


def _resolved(**kw):
    base = {"url": "https://cdn.example.com/v.mp4", "title": "Clip",
            "ext": "mp4", "extractor": "test",
            "http_headers": {"Cookie": "secret=1"},
            "filesize": 10, "filesize_approx": None,
            "protocol": "https", "format_id": "18"}
    base.update(kw)
    return base


class _FakeKit:
    calls = []
    reports = []

    def download(self, url, dest, **kw):
        _FakeKit.calls.append((url, str(dest), kw))
        report = _FakeKit.reports.pop(0)
        if report.ok:
            Path(dest).write_bytes(b"x" * 10)
        return report


def _ok():
    return SimpleNamespace(ok=True, error="", error_code="",
                           restarted=False)


class PickTests(unittest.TestCase):
    def test_pick_returns_headers_size_protocol(self):
        out = media._pick_file_url({
            "title": "T", "ext": "mp4",
            "requested_formats": [{
                "url": "https://cdn.example.com/v.mp4", "ext": "mp4",
                "protocol": "https", "format_id": "18",
                "filesize": 123, "filesize_approx": 999,
                "http_headers": {"Cookie": "s=1", "X-A": "b"}}]})
        self.assertEqual(out["filesize"], 123)
        self.assertEqual(out["http_headers"]["Cookie"], "s=1")
        self.assertEqual(out["format_id"], "18")

    def test_shape_codes_named(self):
        for info, code in [
                ({"entries": []}, "shape_playlist"),
                ({"is_live": True, "url": "https://x.example.com/a"},
                 "shape_live"),
                ({}, "shape_no_url"),
                ({"requested_formats": [
                    {"url": "https://x.example.com/a"},
                    {"url": "https://x.example.com/b"}]},
                 "shape_merged_streams"),
                ({"url": "https://x.example.com/a.m3u8"},
                 "shape_segmented")]:
            with self.assertRaises(MediaError) as ctx:
                media._pick_file_url(info)
            self.assertTrue(str(ctx.exception).startswith(code + ":"),
                            str(ctx.exception))

    def test_resolved_private_refused_named(self):
        with self.assertRaises(MediaError) as ctx:
            media._guard_resolved(
                {"url": "http://127.0.0.1/admin"})
        self.assertIn("ssrf_block: resolved_url", str(ctx.exception))


class GuardedExtractTests(unittest.TestCase):
    def setUp(self):
        _FakeKit.calls = []
        _FakeKit.reports = [_ok()]
        patcher = mock.patch(
            "nomorals.media.download_kit.ResumeDownloader", _FakeKit)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _run(self, resolved, cap=None, reresolve=None):
        return media._download_guarded_extract(
            "https://example.com/watch", Path(self.tmp.name), resolved,
            cap=cap, proxy="http://proxy.example.com:8080",
            started=0.0, progress_event=None,
            reresolve=reresolve or (lambda: _resolved()))

    def test_headers_proxy_threaded_secret_not_in_result(self):
        out = self._run(_resolved())
        self.assertEqual(out["fetch_route"], "guarded_extract")
        _url, _dest, kw = _FakeKit.calls[0]
        self.assertEqual(kw["headers"], {"Cookie": "secret=1"})
        self.assertEqual(kw["proxy"], "http://proxy.example.com:8080")
        self.assertNotIn("secret=1", repr(out))

    def test_exact_cap_refused_before_fetch_approx_not(self):
        with self.assertRaises(MediaError) as ctx:
            self._run(_resolved(filesize=100), cap=50)
        self.assertIn("size_cap", str(ctx.exception))
        self.assertEqual(_FakeKit.calls, [])
        out = self._run(_resolved(filesize=None, filesize_approx=100),
                        cap=50)
        self.assertEqual(out["fetch_route"], "guarded_extract")

    def test_ssrf_refusal_terminal(self):
        _FakeKit.reports = [SimpleNamespace(
            ok=False, error="private", error_code="ssrf_block",
            restarted=False)]
        with self.assertRaises(MediaError) as ctx:
            self._run(_resolved())
        self.assertIn("ssrf_block", str(ctx.exception))
        self.assertEqual(len(_FakeKit.calls), 1)

    def test_403_reresolves_once(self):
        _FakeKit.reports = [SimpleNamespace(
            ok=False, error="HTTP 403", error_code="fetch_failed",
            restarted=False), _ok()]
        out = self._run(_resolved(),
                        reresolve=lambda: _resolved(
                            url="https://cdn.example.com/fresh.mp4"))
        self.assertTrue(out["reresolved"])
        self.assertEqual(_FakeKit.calls[1][0],
                         "https://cdn.example.com/fresh.mp4")


class RoutingTests(unittest.TestCase):
    def test_shape_falls_to_internal_with_residual_named(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(media, "validate_public_url",
                                  lambda url: None), \
                mock.patch.object(media, "load_optional",
                                  return_value=object()), \
                mock.patch.object(
                    media, "resolve_download_plan",
                    side_effect=MediaError(
                        "shape_segmented: segmented playlist")), \
                mock.patch.object(
                    media, "_download_python_api",
                    return_value={"path": "/x", "bytes": 1}):
            out = media.download("https://example.com/watch", tmp)
        self.assertEqual(out["fetch_route"], "ytdlp_internal")
        self.assertEqual(out["ssrf_residual"], "extractor_internal")
        self.assertEqual(out["residual_reason"], "shape_segmented")

    def test_ssrf_resolved_never_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(media, "validate_public_url",
                                  lambda url: None), \
                mock.patch.object(media, "load_optional",
                                  return_value=object()), \
                mock.patch.object(
                    media, "resolve_download_plan",
                    side_effect=MediaError(
                        "ssrf_block: resolved_url: private")), \
                mock.patch.object(media, "_download_python_api") as api:
            with self.assertRaises(MediaError):
                media.download("https://example.com/watch", tmp)
            api.assert_not_called()


class KitSwarmHeaderTests(unittest.TestCase):
    def test_kit_and_swarm_send_headers(self):
        from nomorals.media.download_kit import ResumeDownloader
        from nomorals.media.download_swarm import SwarmDownloader
        for cls in (ResumeDownloader, SwarmDownloader):
            seen = {}

            class FakeClient:
                def head(self, url, headers=None, timeout=None):
                    seen["head"] = headers
                    return SimpleNamespace(
                        status=200, url=url,
                        headers={"content-length": "4",
                                 "accept-ranges": "bytes"})

                def open_stream(self, method, url, headers=None,
                                timeout=None, max_bytes=0,
                                chunk_bytes=0):
                    seen.setdefault("get", []).append(headers)
                    outer = self

                    class Stream:
                        status = 206
                        headers = {"content-range": "bytes 0-3/4"}

                        def __enter__(self):
                            return self

                        def __exit__(self, *a):
                            return False

                        def __iter__(self):
                            return iter([b"data"])
                    return Stream()
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch(
                        "nomorals.media.download_kit.validate_public_url",
                        lambda url, **kw: None), \
                    mock.patch(
                        "nomorals.media.download_swarm.validate_public_url",
                        lambda url, **kw: None):
                dest = Path(tmp) / "f.bin"
                report = cls(http_client=FakeClient()).download(
                    "https://cdn.example.com/f.bin", dest,
                    headers={"Cookie": "secret=1"},
                    **({"min_swarm_bytes": 1}
                       if cls is SwarmDownloader else {}))
            self.assertEqual(seen["head"]["Cookie"], "secret=1", cls)
            self.assertTrue(
                any(h.get("Cookie") == "secret=1"
                    for h in seen.get("get", [])), (cls, seen))


class CoreRedirectTests(unittest.TestCase):
    def test_sensitive_headers_dropped_cross_host_only(self):
        from nomorals.core import http as core_http
        seen = []

        class Raw:
            def __init__(self, status, headers, url):
                self.status, self.headers, self._url = status, headers, url

            def geturl(self):
                return self._url

            def read(self, n=-1):
                return b"ok"

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        class Opener:
            def open(self, request, timeout=None):
                seen.append((request.full_url,
                             dict(request.header_items())))
                if len(seen) == 1:
                    return Raw(302, {"Location":
                                     "https://other.example.com/f"},
                               request.full_url)
                return Raw(200, {}, request.full_url)

        client = core_http.HttpClient()
        with mock.patch.object(client, "_check_ssrf",
                               return_value=None), \
                mock.patch.object(client, "_effective_proxy",
                                  return_value=""), \
                mock.patch.object(core_http, "_no_proxy_opener",
                                  return_value=Opener()):
            resp = client.request(
                "GET", "https://cdn.example.com/f",
                headers={"Cookie": "secret=1",
                         "Authorization": "Bearer x",
                         "X-Keep": "1"})
        self.assertEqual(resp.status, 200)
        second = {k.lower(): v for k, v in seen[1][1].items()}
        self.assertNotIn("cookie", second)
        self.assertNotIn("authorization", second)
        self.assertEqual(second.get("x-keep"), "1")


if __name__ == "__main__":
    unittest.main()
