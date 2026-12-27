"""yt-dlp slice 7: extraction-egress bounds and provenance."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.core.errors import MediaError
from nomorals.tools import media

PROXY = "http://user:proxy-secret@proxy.example:8080"


class _FakeYDL:
    opts = None
    info = {"id": "1", "title": "T", "extractor": "test",
             "url": "https://cdn.example.com/a.mp4", "ext": "mp4"}

    def __init__(self, opts):
        _FakeYDL.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, url, download=False):
        return dict(_FakeYDL.info)


class ExtractionEgressTests(unittest.TestCase):
    def setUp(self):
        patchers = [
            mock.patch.object(media, "validate_public_url",
                              lambda url: None),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_credentialed_url_refused_no_echo_no_extractor(self):
        with mock.patch.object(media, "load_optional") as load:
            with self.assertRaises(MediaError) as ctx:
                media.probe(
                    "https://user:url-secret@example.com/watch")
        self.assertIn("bad_input: url", str(ctx.exception))
        self.assertNotIn("url-secret", str(ctx.exception))
        load.assert_not_called()

    def test_garbage_fields_refused_by_name(self):
        cases = [
            ({"proxy": "ftp://proxy.example"}, "proxy"),
            ({"proxy": "-x"}, "proxy"),
            ({"proxy": "http://"}, "proxy"),
            ({"format_spec": "-o/tmp/x"}, "format_spec"),
            ({"format_spec": "x" * 201}, "format_spec"),
            ({"cookies_file": "a\x00b"}, "cookies_file"),
        ]
        for kw, field in cases:
            with self.subTest(field=field, kw=kw):
                with self.assertRaises(MediaError) as ctx:
                    media._extract_info(
                        "https://example.com/watch",
                        format_spec=kw.pop("format_spec", "best"),
                        **kw)
                self.assertIn(f"bad_input: {field}",
                              str(ctx.exception))
        for bad in (0, -1, "soon", True, float("nan")):
            with self.subTest(timeout=bad):
                with self.assertRaises(MediaError) as ctx:
                    media.probe("https://example.com/watch",
                                timeout=bad)
                self.assertIn("bad_input: timeout",
                              str(ctx.exception))

    def test_probe_python_proxy_retries_provenance_no_secret(self):
        module = SimpleNamespace(YoutubeDL=_FakeYDL)
        with mock.patch.object(media, "load_optional",
                               return_value=module):
            out = media.probe("https://example.com/watch",
                              proxy=PROXY)
        self.assertEqual(_FakeYDL.opts["proxy"], PROXY)
        self.assertEqual(_FakeYDL.opts["retries"], 3)
        self.assertEqual(_FakeYDL.opts["extractor_retries"], 3)
        self.assertEqual(out["extraction_route"],
                         "ytdlp_extract_initial_guarded")
        self.assertEqual(out["extraction_proxy"], "explicit")
        self.assertEqual(out["extraction_residual"],
                         "extractor_internal_redirects")
        self.assertNotIn("proxy-secret", repr(out))

    def test_probe_cli_bounds_proxy_ambient(self):
        calls = []

        def fake_run(argv, **kw):
            calls.append((argv, kw))
            return SimpleNamespace(
                returncode=0, stderr="",
                stdout=json.dumps({"id": "1", "title": "T"}))

        with mock.patch.object(media, "load_optional",
                               return_value=None), \
                mock.patch.object(media, "which",
                                  lambda name: "/usr/bin/" + name), \
                mock.patch.object(media.subprocess, "run",
                                  fake_run):
            out = media.probe("https://example.com/watch",
                              timeout=9)
        argv = calls[0][0]
        for flag in ("--socket-timeout", "--retries",
                     "--extractor-retries", "--fragment-retries"):
            self.assertIn(flag, argv)
        self.assertEqual(calls[0][1]["timeout"], 9.0)
        self.assertEqual(out["extraction_proxy"], "ambient")

    def test_extract_cli_bounds_timeout_threaded(self):
        calls = []

        def fake_run(argv, **kw):
            calls.append((argv, kw))
            return SimpleNamespace(
                returncode=0, stderr="",
                stdout=json.dumps({"url":
                                   "https://cdn.example.com/a.mp4",
                                   "ext": "mp4"}))

        with mock.patch.object(media, "load_optional",
                               return_value=None), \
                mock.patch.object(media, "which",
                                  lambda name: "/usr/bin/" + name), \
                mock.patch.object(media.subprocess, "run",
                                  fake_run):
            info = media._extract_info(
                "https://example.com/watch", format_spec="best",
                proxy=PROXY, timeout=7)
        argv = calls[0][0]
        self.assertIn("--socket-timeout", argv)
        self.assertIn("--extractor-retries", argv)
        self.assertEqual(argv[argv.index("--proxy") + 1], PROXY)
        self.assertEqual(calls[0][1]["timeout"], 7.0)
        self.assertEqual(info["ext"], "mp4")

    def test_oversized_cli_json_named_refusal(self):
        def fake_run(argv, **kw):
            return SimpleNamespace(returncode=0, stderr="",
                                   stdout="x" * 100)

        with mock.patch.object(media, "_EXTRACT_JSON_LIMIT", 10), \
                mock.patch.object(media, "load_optional",
                                  return_value=None), \
                mock.patch.object(media, "which",
                                  lambda name: "/usr/bin/" + name), \
                mock.patch.object(media.subprocess, "run",
                                  fake_run):
            with self.assertRaises(MediaError) as ctx:
                media._extract_info(
                    "https://example.com/watch",
                    format_spec="best")
        self.assertIn("extraction_response_too_large",
                      str(ctx.exception))

    def test_extract_error_redacts_signed_url(self):
        def fake_run(argv, **kw):
            return SimpleNamespace(
                returncode=1, stdout="",
                stderr="ERROR https://cdn.example.com/a?sig=secret")

        with mock.patch.object(media, "load_optional",
                               return_value=None), \
                mock.patch.object(media, "which",
                                  lambda name: "/usr/bin/" + name), \
                mock.patch.object(media.subprocess, "run",
                                  fake_run):
            with self.assertRaises(MediaError) as ctx:
                media._extract_info(
                    "https://example.com/watch?token=secret",
                    format_spec="best")
        self.assertNotIn("secret", str(ctx.exception))
        self.assertIn("[url]", str(ctx.exception))

    def test_internal_route_provenance_residual_named(self):
        with mock.patch.object(media, "load_optional",
                               return_value=object()), \
                mock.patch.object(
                    media, "resolve_download_plan",
                    side_effect=MediaError("shape_live: live")), \
                mock.patch.object(
                    media, "_download_python_api",
                    return_value={"path": "/tmp/x.mp4",
                                  "bytes": 1}):
            out = media.download("https://example.com/watch",
                                 self.tmp.name, proxy=PROXY)
        self.assertEqual(out["fetch_route"], "ytdlp_internal")
        self.assertEqual(out["extraction_route"],
                         "ytdlp_internal_extract")
        self.assertEqual(out["extraction_proxy"], "explicit")
        self.assertEqual(out["extraction_residual"],
                         "extractor_internal_redirects")
        self.assertEqual(out["residual_reason"], "shape_live")
        self.assertNotIn("proxy-secret", repr(out))

    def test_cli_download_argv_bounds(self):
        target = Path(self.tmp.name)
        calls = []

        class FakeProc:
            returncode = 0

            def communicate(self, timeout=None):
                (target / "clip.mp4").write_bytes(b"DATA")
                return ("[download] Destination: "
                        f"{target / 'clip.mp4'}\n", "")

        def fake_popen(argv, **kw):
            calls.append(argv)
            return FakeProc()

        with mock.patch.object(media, "which",
                               lambda name: "/usr/bin/" + name), \
                mock.patch.object(media.subprocess, "Popen",
                                  fake_popen):
            out = media._download_cli(
                "https://example.com/watch", target, "best",
                False, 60.0, 0.0, proxy=PROXY)
        argv = calls[0]
        for flag in ("--socket-timeout", "--retries",
                     "--extractor-retries", "--fragment-retries",
                     "--proxy"):
            self.assertIn(flag, argv)
        self.assertEqual(out["bytes"], 4)

    def test_redact_and_stamp_helpers(self):
        self.assertEqual(
            media._redact_urls("see https://x.example/a?k=1 end"),
            "see [url] end")
        out = media._stamp_extraction({}, "", "none_direct")
        self.assertEqual(out["extraction_proxy"], "ambient")
        self.assertNotIn("extraction_residual", out)


if __name__ == "__main__":
    unittest.main()
