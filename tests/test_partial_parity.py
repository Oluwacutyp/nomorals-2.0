"""Wave-1 partial parity: surface utilities + format studio.

Fixture-only (network rungs take an injected fetcher); the
measurement gate proves these run against the real registry tree.
"""

from __future__ import annotations

import base64
import io
import struct
import unittest
import zipfile
import zlib

from nomorals.tools.partial_parity import (
    FORMAT_ROWS,
    SURFACE_ROWS,
    format_studio,
    surface_utilities,
)


def _png(width: int = 2, height: int = 3) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IEND", b""))


class SurfaceUtilitiesTests(unittest.TestCase):
    def test_rows_cover_surface15(self) -> None:
        self.assertEqual(len(SURFACE_ROWS), 15)

    def test_age_exact(self) -> None:
        out = surface_utilities(action="age", query="2000-01-15",
                                text="2026-01-14")
        self.assertTrue(out["ok"])
        self.assertEqual(out["years"], 25)

    def test_age_future_refused(self) -> None:
        out = surface_utilities(action="age", query="2999-01-01")
        self.assertEqual(out["error_kind"], "bad_input")

    def test_dev_hash_and_json(self) -> None:
        out = surface_utilities(action="dev", query="hash",
                                text="devon")
        self.assertEqual(len(out["sha256"]), 64)
        bad = surface_utilities(action="dev", query="json",
                                text="{nope")
        self.assertEqual(bad["error_kind"], "bad_input")

    def test_github_identity_verified(self) -> None:
        def fetcher(url: str) -> dict:
            return {"login": "someone-else"}
        out = surface_utilities(action="github", query="octocat",
                                fetcher=fetcher)
        self.assertEqual(out["error_kind"], "rung_failed")

    def test_github_repo_provenance(self) -> None:
        def fetcher(url: str) -> dict:
            return {"full_name": "a/b", "stargazers_count": 7,
                    "html_url": "https://github.com/a/b"}
        out = surface_utilities(action="github", query="a/b",
                                variant="2", fetcher=fetcher)
        self.assertTrue(out["ok"])
        self.assertEqual(out["stars"], 7)
        self.assertIn("api.github.com", out["source_url"])

    def test_npm_and_pypi(self) -> None:
        seen = []

        def npm_fetch(url):
            seen.append(url)
            return {"name": "react", "version": "19.0.0",
                    "license": "MIT"}

        npm = surface_utilities(action="npm", query="react",
                                fetcher=npm_fetch)
        self.assertEqual(npm["latest"], "19.0.0")
        # /latest document, not the multi-MB full packument
        # (live proof: react packument busts the fetch cap).
        self.assertTrue(seen[0].endswith("/react/latest"))
        pypi = surface_utilities(
            action="pypi", query="requests",
            fetcher=lambda url: {"info": {"name": "requests",
                                          "version": "2.32.0"}})
        self.assertEqual(pypi["version"], "2.32.0")

    def test_password_generate_and_check_no_echo(self) -> None:
        made = surface_utilities(action="password",
                                 query="generate", value="24")
        self.assertEqual(len(made["password"]), 24)
        checked = surface_utilities(action="password",
                                    query="check",
                                    text="correct horse 9!")
        self.assertNotIn("correct", str(checked))
        self.assertIn(checked["verdict"], ("weak", "fair", "strong"))

    def test_random_and_roman(self) -> None:
        out = surface_utilities(action="random", query="int",
                                value="6")
        self.assertTrue(1 <= out["value"] <= 6)
        self.assertEqual(surface_utilities(
            action="roman", query="2026")["roman"], "MMXXVI")
        self.assertEqual(surface_utilities(
            action="roman", query="MMXXVI")["number"], 2026)
        self.assertEqual(surface_utilities(
            action="roman", query="IIII")["error_kind"], "bad_input")

    def test_timezone_convert(self) -> None:
        out = surface_utilities(action="timezone",
                                query="Africa/Lagos",
                                text="2026-12-25T12:00:00Z")
        self.assertTrue(out["converted"].endswith("+01:00"))
        bad = surface_utilities(action="timezone", query="Nowhere/X")
        self.assertEqual(bad["error_kind"], "bad_input")

    def test_catalog_status_stats_usage(self) -> None:
        for action in ("catalog", "status", "stats", "usage"):
            self.assertTrue(
                surface_utilities(action=action)["ok"], action)

    def test_unknown_action_named(self) -> None:
        out = surface_utilities(action="teleport")
        self.assertEqual(out["error_kind"], "bad_input")


class FormatStudioTests(unittest.TestCase):
    def test_rows_cover_formats13(self) -> None:
        self.assertEqual(len(FORMAT_ROWS), 13)

    def test_color_hex_and_rgb(self) -> None:
        out = format_studio(action="color", query="#ff8800")
        self.assertEqual(out["rgb"], [255, 136, 0])
        self.assertEqual(format_studio(
            action="color", query="rgb(1,2,3)")["hex"], "#010203")
        self.assertEqual(format_studio(
            action="color", query="rgb(999,0,0)")["error_kind"],
            "bad_input")

    def test_fancytext_exceptions(self) -> None:
        out = format_studio(action="fancytext", query="script",
                            text="Be")
        self.assertTrue(out["styled"].startswith("ℬ"))

    def test_emoji_search(self) -> None:
        out = format_studio(action="emoji", query="fire")
        self.assertTrue(out["emoji"])

    def test_pdf_inspect_and_refuse(self) -> None:
        pdf = (b"%PDF-1.7\n1 0 obj<</Type /Page>>endobj\n"
               b"BT (Hello Devon) Tj ET\n%%EOF")
        out = format_studio(
            action="pdf",
            text=base64.b64encode(pdf).decode())
        self.assertEqual(out["pages"], 1)
        self.assertIn("Hello Devon", out["text_preview"])
        bad = format_studio(
            action="pdf",
            text=base64.b64encode(b"not a pdf").decode())
        self.assertEqual(bad["error_kind"], "bad_input")

    def test_image_header(self) -> None:
        out = format_studio(
            action="image",
            text=base64.b64encode(_png()).decode())
        self.assertEqual((out["format"], out["width"],
                          out["height"]), ("png", 2, 3))

    def test_maker_escapes(self) -> None:
        out = format_studio(action="maker", query="poster",
                            text="<script>x</script>")
        self.assertNotIn("<script>", out["svg"])

    def test_apk_inspect(self) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("AndroidManifest.xml", b"<manifest/>")
            archive.writestr("classes.dex", b"dex")
        out = format_studio(
            action="apk",
            text=base64.b64encode(buffer.getvalue()).decode())
        self.assertTrue(out["has_manifest"])
        self.assertTrue(out["has_dex"])

    def test_provision_rungs_honest(self) -> None:
        for action, kwargs in (
                ("clone", {}), ("aivideo", {"text": "a cat"}),
                ("screenshot", {}), ("screenrecord", {})):
            out = format_studio(action=action, **kwargs)
            self.assertEqual(out["error_kind"],
                             "provision_required", action)
            self.assertIn("formats", out)

    def test_voices_and_unknown(self) -> None:
        self.assertTrue(format_studio(action="voices")["ok"])
        self.assertEqual(format_studio(
            action="teleport")["error_kind"], "bad_input")


class BreakerRegressionTests(unittest.TestCase):
    def test_network_host_allowlist(self) -> None:
        # A fetcher cannot redirect the rung: the URL is built
        # here and host-checked before any fetch.
        out = surface_utilities(action="github",
                                query="../../etc")
        self.assertEqual(out["error_kind"], "bad_input")

    def test_password_length_bounds(self) -> None:
        out = surface_utilities(action="password",
                                query="generate", value="4")
        self.assertEqual(out["error_kind"], "bad_input")

    def test_base64_payload_cap_and_shape(self) -> None:
        out = format_studio(action="pdf", text="!!!not-base64!!!")
        self.assertEqual(out["error_kind"], "bad_input")


class Breaker2RegressionTests(unittest.TestCase):
    def test_roman_unicode_digit_named(self) -> None:
        out = surface_utilities(action="roman", query="\u00b2")
        self.assertEqual(out["error_kind"], "bad_input")

    def test_password_entropy_repetition_discounted(self) -> None:
        weak = surface_utilities(action="password", query="check",
                                 text="a" * 20)
        self.assertEqual(weak["verdict"], "weak")
        common = surface_utilities(action="password", query="check",
                                   text="Password1!")
        self.assertNotEqual(common["verdict"], "strong")
        self.assertTrue(common["notes"])

    def test_identity_dot_segments_refused(self) -> None:
        for action, q in (("github", "../x"), ("npm", ".."),
                          ("pypi", "."), ("github", "a..b")):
            out = surface_utilities(action=action, query=q)
            self.assertEqual(out["error_kind"], "bad_input", q)

    def test_github_html_url_validated(self) -> None:
        def fetcher(url: str) -> dict:
            return {"login": "octocat",
                    "html_url": "javascript:alert(1)"}
        out = surface_utilities(action="github", query="octocat",
                                fetcher=fetcher)
        self.assertTrue(out["ok"])
        self.assertIsNone(out["html_url"])

    def test_age_leap_day_convention(self) -> None:
        out = surface_utilities(action="age", query="2000-02-29",
                                text="2023-02-28")
        self.assertEqual((out["years"],
                          out["days_since_birthday"]), (23, 0))
        out = surface_utilities(action="age", query="2000-02-29",
                                text="2023-03-01")
        self.assertEqual((out["years"],
                          out["days_since_birthday"]), (23, 1))

    def test_emoji_wide_ranges_and_truncation(self) -> None:
        out = surface_utilities(action="catalog")  # warm import
        self.assertTrue(out["ok"])
        star = format_studio(action="emoji", query="white medium star")
        self.assertTrue(any(r["codepoint"] == "U+2B50"
                            for r in star["emoji"]))
        many = format_studio(action="emoji", query="heart", limit=2)
        self.assertEqual(len(many["emoji"]), 2)
        self.assertGreater(many["total"], 2)
        self.assertTrue(many["truncated"])

    def test_image_header_sanity(self) -> None:
        bad_jpeg = base64.b64encode(b"\xff\xd8\xff\xd9").decode()
        out = format_studio(action="image", text=bad_jpeg)
        self.assertEqual(out["error_kind"], "bad_input")
        zero = base64.b64encode(_png(0, 0)).decode()
        out = format_studio(action="image", text=zero)
        self.assertEqual(out["error_kind"], "bad_input")

    def test_maker_truncation_and_wrap(self) -> None:
        out = format_studio(action="maker", query="poster",
                            text="word " * 40)
        self.assertTrue(out["truncated"])
        self.assertIn("<tspan", out["svg"])

    def test_apk_signing_block_and_manifest(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("AndroidManifest.xml", b"<manifest/>")
            z.writestr("classes.dex", b"dex")
        raw = buf.getvalue()
        cd = raw.find(b"PK\x01\x02")
        size = 40
        block = (struct.pack("<Q", size) + b"\x00" * 16
                 + struct.pack("<Q", size)
                 + b"APK Sig Block 42")
        eocd = raw.rfind(b"PK\x05\x06")
        patched = bytearray(raw[:cd] + block + raw[cd:])
        patched[eocd + len(block) + 16:
                eocd + len(block) + 20] = struct.pack(
                    "<I", cd + len(block))
        out = format_studio(
            action="apk",
            text=base64.b64encode(bytes(patched)).decode())
        self.assertTrue(out["signed"])
        self.assertTrue(out["signed_v2_v3_block"])
        buf2 = io.BytesIO()
        with zipfile.ZipFile(buf2, "w") as z:
            z.writestr("x.txt", b"hi")
        out = format_studio(
            action="apk",
            text=base64.b64encode(buf2.getvalue()).decode())
        self.assertEqual(out["error_kind"], "bad_input")

    def test_pdf_page_at_eof_and_escapes(self) -> None:
        pdf = (b"%PDF-1.4\n(Hello \\(world\\)) Tj\n"
               b"<< /Type /Page >>\n%%EOF")
        out = format_studio(
            action="pdf",
            text=base64.b64encode(pdf).decode())
        self.assertEqual(out["pages"], 1)
        self.assertIn("Hello (world)", out["text_preview"])

    def test_coerce_float_and_naive_tz_and_json_const(self) -> None:
        out = surface_utilities(action="password", query="generate",
                                value=8.9)
        self.assertEqual(out["error_kind"], "bad_input")
        out = surface_utilities(action="timezone", query="UTC",
                                text="2026-01-01T12:00:00")
        self.assertTrue(out["assumed_utc"])
        out = surface_utilities(action="dev", query="json",
                                text='{"x": NaN}')
        self.assertEqual(out["error_kind"], "bad_input")

    def test_status_no_pid_and_voices_honest(self) -> None:
        out = surface_utilities(action="status")
        self.assertNotIn("pid", out)
        voices = format_studio(action="voices")
        self.assertEqual(voices["formats"], ["mp3"])
        self.assertIn("unverified", voices["example_voices_note"])

class StrikerRegressionTests(unittest.TestCase):
    def test_json_recursion_refused(self) -> None:
        out = surface_utilities(action="dev", query="json",
                                text="[" * 5000 + "]" * 5000)
        self.assertEqual(out["error_kind"], "bad_input")
        out = surface_utilities(action="dev", query="json",
                                text='{"a":' * 3000 + "1" + "}" * 3000)
        self.assertEqual(out["error_kind"], "bad_input")

    def test_param_type_crashes_named(self) -> None:
        for out in (
                surface_utilities(action="age", query=123),
                surface_utilities(action="dev", query="hash",
                                  text={"x": 1}),
                surface_utilities(action="password", query="check",
                                  text=["secret"]),
                surface_utilities(action="roman", query="9" * 5000),
                surface_utilities(action="apps", query="x",
                                  limit="9" * 5000),
                format_studio(action="maker", query="poster",
                              text={"x": 1}),
                format_studio(action="fancytext", text=["hi"]),
                format_studio(action="aivideo", text={"x": 1})):
            self.assertEqual(out["error_kind"], "bad_input", out)

    def test_tts_failure_names_stderr_cause(self) -> None:
        # Live proof: edge-tts traceback cause is its last line.
        import unittest.mock as mock
        proc = mock.Mock(returncode=1, stderr=(
            "Traceback (most recent call last):\n"
            "  File x\n"
            "ClientConnectorSSLError: Cannot connect to host\n"))
        with mock.patch("shutil.which",
                        return_value="/usr/bin/edge-tts"), \
                mock.patch("subprocess.run", return_value=proc):
            out = format_studio(action="tts", text="hello")
        self.assertEqual(out["error_kind"], "rung_failed")
        self.assertIn("Cannot connect to host", out["error"])
        self.assertNotIn("Traceback", out["error"])

    def test_fetch_payload_cap(self) -> None:
        out = surface_utilities(
            action="npm", query="react",
            fetcher=lambda url: {"name": "react",
                                 "blob": "x" * 2_100_000})
        self.assertEqual(out["error_kind"], "rung_failed")
        self.assertIn("cap", out["error"])

    def test_image_bomb_refused_convert(self) -> None:
        import struct as _struct
        png = (b"\x89PNG\r\n\x1a\n" + _struct.pack(">I", 13)
               + b"IHDR" + _struct.pack(">II", 100000, 100000)
               + b"\x08\x02\x00\x00\x00" + b"\x00" * 4)
        payload = base64.b64encode(png).decode()
        out = format_studio(action="image", text=payload)
        self.assertTrue(out["pixel_cap_exceeded"])
        out = format_studio(action="image", text=payload,
                            value="png")
        self.assertEqual(out["error_kind"], "bad_input")
        self.assertIn("cap", out["error"])

    def test_pdf_regex_bounded_preview(self) -> None:
        pdf = b"%PDF-1.7\n" + b"(hello) Tj\n" * 5000 + b"%%EOF"
        out = format_studio(
            action="pdf",
            text=base64.b64encode(pdf).decode())
        self.assertTrue(out["ok"])
        self.assertLessEqual(len(out["text_preview"]), 1000)

    def test_password_notes_and_no_echo(self) -> None:
        made = surface_utilities(action="password",
                                 query="generate", value="16")
        self.assertIn("never stored", made["note"])
        checked = surface_utilities(action="password",
                                    query="check",
                                    text="hunter2-secret")
        self.assertIn("not echoed", checked["note"])
        self.assertNotIn("hunter2", str(checked))

    def test_no_path_disclosure(self) -> None:
        out = surface_utilities(action="apps", query="python3")
        for row in out.get("apps", []):
            self.assertNotIn("path", row)
        bad = format_studio(action="image",
                            text=base64.b64encode(
                                b"\x89PNG\r\n\x1a\n"
                                + b"\x00" * 20).decode(),
                            value="png")
        self.assertNotIn("/home/", str(bad))
        self.assertNotIn("BytesIO", str(bad))

    def test_tts_argv_option_injection(self) -> None:
        from unittest import mock

        from nomorals.tools import partial_parity as pp
        seen = {}

        class _Proc:
            returncode = 1
            stderr = "boom /tmp/secret/path"

        def fake_run(argv, **kwargs):
            seen["argv"] = argv
            return _Proc()

        with mock.patch.object(pp.shutil, "which",
                               return_value="/usr/bin/edge-tts"), \
                mock.patch.object(pp.subprocess, "run", fake_run):
            out = format_studio(action="tts",
                                text="--write-media=/tmp/pwn")
        self.assertEqual(out["error_kind"], "rung_failed")
        self.assertTrue(any(a.startswith("--file=")
                            for a in seen["argv"]))
        self.assertNotIn("--write-media=/tmp/pwn",
                         " ".join(seen["argv"][1:]).replace(
                             "--write-media=" + seen["argv"][-1]
                             .split("=", 1)[1], ""))
        self.assertNotIn("/tmp/secret", out["error"])

    def test_maker_svg_no_overflow(self) -> None:
        out = format_studio(action="maker", query="badge",
                            text="x" * 120)
        self.assertTrue(out["ok"])
        for line in out["svg"].split("<tspan")[1:]:
            words = line.split(">", 1)[1].split("<", 1)[0]
            self.assertLessEqual(len(words), 24)
        out = format_studio(action="maker", query="quote",
                            text=" ".join(["word"] * 24))
        self.assertIn('y="', out["svg"])


class Striker2RegressionTests(unittest.TestCase):
    def test_pdf_validation_and_preview_honesty(self) -> None:
        def pdf(data: bytes) -> dict:
            return format_studio(
                action="pdf",
                text=base64.b64encode(data).decode())
        out = pdf(b"%PDF-1.7\n<</Type/PageMode>> "
                  b"<</Type/Pages>> <</Type/Page>> "
                  b"(a) Tj (hello\\053world) Tj "
                  b"[(Hel) 20 (lo)] TJ\n%%EOF")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["pages"], 1)
        self.assertIn("a", out["text_preview"])
        self.assertIn("hello+world", out["text_preview"])
        self.assertIn("Hel", out["text_preview"])
        self.assertIn("preview only", out["text_note"])
        for bad in (b"%PDF-XYZ\n/Type/Page (hi) Tj\n%%EOF",
                    b"%PDF-1.7\n/Type/Page (hi) Tj"):
            self.assertEqual(pdf(bad)["error_kind"], "bad_input")
        many = pdf(b"%PDF-1.7\n" + b"(hello) Tj\n" * 60
                   + b"%%EOF")
        self.assertTrue(many["preview_truncated"])
        self.assertEqual(many["strings_extracted"], 50)

    def test_password_sequences_and_cap(self) -> None:
        for cand in ("abcd1234EFGH5678!", "qwertyuiop123456!A"):
            out = surface_utilities(action="password",
                                    query="check", text=cand)
            self.assertNotEqual(out["verdict"], "strong", out)
            self.assertTrue(any("sequences" in n
                                for n in out["notes"]), out)
        out = surface_utilities(action="password", query="check",
                                text="aB1!" * 300)
        self.assertEqual(out["error_kind"], "bad_input")

    def test_apps_no_path_oracle(self) -> None:
        for query in ("/bin/sh", "../bin/sh", "a", "ab",
                      "py thon", ".hidden"):
            out = surface_utilities(action="apps", query=query)
            self.assertEqual(out["error_kind"], "bad_input",
                             (query, out))
        out = surface_utilities(action="apps", query="python3")
        self.assertTrue(out["ok"], out)
        for row in out["apps"]:
            self.assertNotIn("path", row)

    def test_tts_audio_validation(self) -> None:
        from unittest import mock

        from nomorals.tools import partial_parity as pp

        class _Proc:
            returncode = 0
            stderr = ""

        def run_with(payload: bytes) -> dict:
            def fake_run(argv, **kwargs):
                media = [a for a in argv
                         if a.startswith("--write-media=")][0]
                with open(media.split("=", 1)[1], "wb") as fh:
                    fh.write(payload)
                return _Proc()
            with mock.patch.object(
                    pp.shutil, "which",
                    return_value="/usr/bin/edge-tts"), \
                    mock.patch.object(pp.subprocess, "run",
                                      fake_run):
                return format_studio(action="tts", text="hello")

        self.assertEqual(run_with(b"")["error_kind"],
                         "rung_failed")
        self.assertEqual(run_with(b"not mp3 at all")
                         ["error_kind"], "rung_failed")
        big = run_with(b"ID3" + b"\x00" * 2_100_000)
        self.assertTrue(big["ok"], big)
        self.assertIsNone(big["audio_base64"])
        self.assertIn("withheld", big["audio_note"])
        with mock.patch.object(pp.shutil, "which",
                               return_value="./edge-tts"):
            out = format_studio(action="tts", text="hello")
        self.assertEqual(out["error_kind"],
                         "provision_required")
        out = format_studio(action="tts", text="bad\x00text")
        self.assertEqual(out["error_kind"], "bad_input")

    def test_maker_wide_glyphs_no_overflow(self) -> None:
        out = format_studio(action="maker", query="poster",
                            text="\u6f22" * 24)
        self.assertTrue(out["ok"], out)
        font = int(out["svg"].split('font-size="')[1]
                   .split('"')[0])
        for line in out["svg"].split("<tspan")[1:]:
            words = line.split(">", 1)[1].split("<", 1)[0]
            # Wide glyphs advance ~1em each.
            self.assertLessEqual(len(words) * font, 1080 * 0.95,
                                 (words, font))


class Striker3RegressionTests(unittest.TestCase):
    def _pdf(self, body: bytes) -> dict:
        pdf = (b"%PDF-1.4\n1 0 obj<</Type /Page>>endobj\n"
               + body + b"\n%%EOF")
        return format_studio(
            action="pdf",
            text=base64.b64encode(pdf).decode())

    def test_pdf_content_strings(self) -> None:
        # Balanced nested parens, hex strings, TJ arrays with
        # "]" inside a string, and the ' / " operators all
        # extracted nothing under the old regex.
        self.assertIn("a(b)c",
                      self._pdf(b"BT (a(b)c) Tj ET")
                      ["text_preview"])
        self.assertIn("Hello",
                      self._pdf(b"BT <48656C6C6F> Tj ET")
                      ["text_preview"])
        self.assertIn("a]b c",
                      self._pdf(b"BT [(a]b) 10 (c)] TJ ET")
                      ["text_preview"])
        self.assertIn("Hello",
                      self._pdf(b'BT 1 2 (Hello) " ET')
                      ["text_preview"])
        long_out = self._pdf(b"BT (" + b"A" * 1500 + b") Tj ET")
        self.assertEqual(long_out["strings_extracted"], 1)
        self.assertTrue(long_out["preview_truncated"])

    def test_capability_max_covers_action_rungs(self) -> None:
        from nomorals.tools import partial_parity as pp

        captured = {}

        class _Registry:
            def register(self, name, **kwargs):
                captured[name] = kwargs
                return lambda fn: fn

        pp.register(_Registry())
        # Screenshot/screenrecord rungs are exec.shell, so the
        # tool maximum must be exec.shell, not media.gen.
        fmt = captured["format_studio"]
        self.assertEqual(fmt["capability"], "exec.shell")
        self.assertEqual(
            fmt["action_capabilities"]["screenshot"],
            "exec.shell")
        surf = captured["surface_utilities"]
        self.assertEqual(surf["capability"], "net.out")


class Striker4RegressionTests(unittest.TestCase):
    def _pdf(self, body: bytes) -> dict:
        pdf = b"%PDF-1.4\n" + body + b"\n%%EOF"
        return format_studio(
            action="pdf",
            text=base64.b64encode(pdf).decode())

    def test_pdf_page_count_scanner(self) -> None:
        # The old regex counted "/Type /Page" inside literal
        # strings, comments and stream data as pages.
        fake = self._pdf(
            b"1 0 obj<</Type /Page>>endobj "
            b"BT (/Type /Page /Type /Page /Type /Page) Tj ET")
        self.assertEqual(fake["pages"], 1)
        self.assertEqual(fake["page_objects"], 1)
        stream = self._pdf(
            b"1 0 obj<</Length 22>>stream\n"
            b"/Type /Page /Type /Page\nendstream endobj")
        self.assertEqual(stream["pages"], 0)
        # /Pages /Count is the tree total when page dicts
        # omit the optional /Type entry.
        counted = self._pdf(
            b"1 0 obj<</Type /Pages /Count 3 "
            b"/Kids[2 0 R 3 0 R 4 0 R]>>endobj "
            b"2 0 obj<</Parent 1 0 R>>endobj")
        self.assertEqual(counted["pages"], 3)
        self.assertEqual(counted["page_objects"], 0)
        self.assertEqual(counted["declared_pages_count"], 3)
        self.assertEqual(counted["pages_source"], "pages_count")
        self.assertTrue(counted["pages_mismatch"])
        # #xx name escapes are real name tokens.
        escaped = self._pdf(
            b"1 0 obj<</Typ#65 /Pag#65>>endobj")
        self.assertEqual(escaped["pages"], 1)
        # Catalog-root count wins over an unreferenced
        # /Pages dict claiming 99.
        rooted = self._pdf(
            b"1 0 obj<</Type /Catalog /Pages 2 0 R>>endobj "
            b"2 0 obj<</Type /Pages /Count 2>>endobj "
            b"3 0 obj<</Type /Page>>endobj "
            b"4 0 obj<</Type /Page>>endobj "
            b"9 0 obj<</Type /Pages /Count 99>>endobj "
            b"trailer<</Root 1 0 R>>")
        self.assertEqual(rooted["pages"], 2)
        self.assertEqual(rooted["declared_pages_count"], 2)

    def test_tts_capability_is_exec_shell(self) -> None:
        from nomorals.tools import partial_parity as pp

        captured = {}

        class _Registry:
            def register(self, name, **kwargs):
                captured[name] = kwargs
                return lambda fn: fn

        pp.register(_Registry())
        # tts execs the edge-tts binary (subprocess rung), so
        # its action capability is exec.shell, not media.gen.
        fmt = captured["format_studio"]
        self.assertEqual(
            fmt["action_capabilities"]["tts"], "exec.shell")
        self.assertEqual(fmt["capability"], "exec.shell")


class Striker5RegressionTests(unittest.TestCase):
    def _pdf(self, body: bytes) -> dict:
        pdf = b"%PDF-1.4\n" + body + b"\n%%EOF"
        return format_studio(
            action="pdf",
            text=base64.b64encode(pdf).decode())

    def test_pdf_dict_depth_capped(self) -> None:
        out = self._pdf(b"<<" * 5000)
        self.assertEqual(out["error_kind"], "bad_input")
        self.assertIn("depth", out["error"])

    def test_pdf_tj_array_collection_capped(self) -> None:
        body = b"BT [" + b"(x) " * 5000 + b"] TJ ET"
        out = self._pdf(body)
        self.assertTrue(out["ok"])
        self.assertTrue(out["preview_truncated"])
        self.assertLessEqual(out["strings_extracted"], 50)

    def test_apk_magic_string_is_not_signing_block(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("AndroidManifest.xml", "x")
            z.writestr("note.txt", "APK Sig Block 42")
        out = format_studio(
            action="apk",
            text=base64.b64encode(buf.getvalue()).decode())
        self.assertTrue(out["ok"])
        self.assertFalse(out["signed_v2_v3_block"])
        self.assertFalse(out["signed"])

    def test_apk_real_signing_block_detected(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("AndroidManifest.xml", "x")
        raw = buf.getvalue()
        cd = raw.find(b"PK\x01\x02")
        size = 40
        block = (struct.pack("<Q", size) + b"\x00" * 16
                 + struct.pack("<Q", size)
                 + b"APK Sig Block 42")
        assert len(block) == size + 8
        eocd = raw.rfind(b"PK\x05\x06")
        patched = bytearray(raw[:cd] + block + raw[cd:])
        new_eocd = eocd + len(block)
        patched[new_eocd + 16:new_eocd + 20] = struct.pack(
            "<I", cd + len(block))
        out = format_studio(
            action="apk",
            text=base64.b64encode(bytes(patched)).decode())
        self.assertTrue(out["signed_v2_v3_block"])
        self.assertTrue(out["signed"])

    def test_redirect_off_allowlist_refused(self) -> None:
        import urllib.error
        import urllib.request

        from nomorals.tools import partial_parity as pp

        handler = pp._AllowlistRedirectHandler()
        req = urllib.request.Request("https://pypi.org/x")
        with self.assertRaises(urllib.error.URLError):
            handler.redirect_request(
                req, None, 302, "Found", {},
                "https://evil.example/x")
        with self.assertRaises(urllib.error.URLError):
            handler.redirect_request(
                req, None, 302, "Found", {},
                "http://pypi.org/x")

    def test_pypi_over_cap_named_and_note(self) -> None:
        def big(url: str) -> dict:
            return {"info": {"name": "requests",
                             "version": "1"},
                    "pad": "x" * 2_100_000}
        out = surface_utilities(action="pypi",
                                query="requests",
                                fetcher=big)
        self.assertEqual(out["error_kind"], "rung_failed")
        self.assertIn("cap", out["error"])

        def small(url: str) -> dict:
            return {"info": {"name": "requests",
                             "version": "2.34.2",
                             "summary": "s",
                             "requires_python": ">=3.8"}}
        out = surface_utilities(action="pypi",
                                query="requests",
                                fetcher=small)
        self.assertTrue(out["ok"])
        self.assertIn("2MB fetch cap", out["payload_note"])

    def test_png_ihdr_and_jpeg_markers(self) -> None:
        fake = (b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
                + struct.pack(">II", 100, 50))
        out = format_studio(
            action="image",
            text=base64.b64encode(fake).decode())
        self.assertEqual(out["error_kind"], "bad_input")
        # JPEG with 0xFF padding + standalone RST0 before SOF0.
        jpeg = (b"\xff\xd8\xff\xff\xff\xd0"
                b"\xff\xc0" + struct.pack(">H", 17)
                + b"\x08" + struct.pack(">HH", 50, 100)
                + b"\x03" + b"\x00" * 9)
        out = format_studio(
            action="image",
            text=base64.b64encode(jpeg).decode())
        self.assertTrue(out["ok"])
        self.assertEqual((out["width"], out["height"]),
                         (100, 50))

    def test_text_transform_caps(self) -> None:
        big = "a" * 1_000_000
        for out in (
                format_studio(action="fancytext",
                              query="bold", text=big),
                surface_utilities(action="dev",
                                  query="base64", text=big),
                surface_utilities(action="dev", query="url",
                                  text=big),
                surface_utilities(action="random",
                                  query="choice",
                                  text="a," + big)):
            self.assertEqual(out["error_kind"], "bad_input")


class Striker6RegressionTests(unittest.TestCase):
    """Narrow residual on 57d1e1e: PDF objects retention,
    redirect port pin, emoji query cap."""

    def _pdf(self, body: bytes) -> dict:
        pdf = b"%PDF-1.4\n" + body + b"\n%%EOF"
        return format_studio(
            action="pdf",
            text=base64.b64encode(pdf).decode())

    def test_pdf_many_objects_refused_by_cap(self) -> None:
        body = b"".join(b"%d 0 obj<<>>endobj\n" % i
                         for i in range(1, 250_001))
        out = self._pdf(body)
        self.assertEqual(out["error_kind"], "bad_input")
        self.assertIn("object count over", out["error"])

    def test_pdf_many_page_objects_refused_by_cap(self) -> None:
        body = b"".join(
            b"%d 0 obj<</Type/Page>>endobj\n" % i
            for i in range(1, 30_001))
        out = self._pdf(body)
        self.assertEqual(out["error_kind"], "bad_input")
        self.assertIn("cap", out["error"])

    def test_pdf_relevant_dict_flood_refused_by_cap(self) -> None:
        # Catalog/Pages-looking dicts are the only retained
        # ones, so retention itself must be capped too.
        body = b"".join(
            b"%d 0 obj<</Type/Pages/Count 1>>endobj\n" % i
            for i in range(1, 6_001))
        out = self._pdf(body)
        self.assertEqual(out["error_kind"], "bad_input")
        self.assertIn("catalog/Pages", out["error"])

    def test_pdf_catalog_root_still_resolves(self) -> None:
        body = (b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
                b"2 0 obj<</Type/Pages/Count 3>>endobj\n"
                b"3 0 obj<</Type/Page>>endobj\n"
                b"trailer<</Root 1 0 R>>")
        out = self._pdf(body)
        self.assertTrue(out["ok"])
        self.assertEqual(out["pages"], 3)
        self.assertEqual(out["declared_pages_count"], 3)

    def test_rung_port_pinned(self) -> None:
        import urllib.error
        import urllib.request

        from nomorals.tools import partial_parity as pp

        handler = pp._AllowlistRedirectHandler()
        req = urllib.request.Request("https://pypi.org/x")
        with self.assertRaises(urllib.error.URLError):
            handler.redirect_request(
                req, None, 302, "Found", {},
                "https://pypi.org:8443/x")
        allowed = handler.redirect_request(
            req, None, 302, "Found", {},
            "https://pypi.org:443/x")
        self.assertIsNotNone(allowed)
        calls = []

        def fetcher(url: str) -> dict:
            calls.append(url)
            return {"ok": True}

        out = pp._fetch_json("https://pypi.org:8443/x",
                             fetcher=fetcher)
        self.assertEqual(out["error_kind"], "refused")
        self.assertEqual(calls, [])
        out = pp._fetch_json("https://pypi.org:443/x",
                             fetcher=fetcher)
        self.assertTrue(out["ok"])

    def test_emoji_query_capped(self) -> None:
        out = format_studio(action="emoji",
                            query="x" * 1_000_000)
        self.assertEqual(out["error_kind"], "bad_input")
        self.assertIn("cap", out["error"])
        out = format_studio(action="emoji", query="fire")
        self.assertTrue(out["ok"])
        self.assertGreater(out["total"], 0)

    def test_apk_signed_semantics_named(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("AndroidManifest.xml", "x")
            z.writestr("META-INF/CERT.RSA", "")
        out = format_studio(
            action="apk",
            text=base64.b64encode(buf.getvalue()).decode())
        self.assertTrue(out["signed"])
        self.assertIn("not cryptographically verified",
                      out["signed_semantics"])


class Striker7RegressionTests(unittest.TestCase):
    """Narrow residual on 363a3a5: total PDF scan work had
    no token/byte budget, so token/name/bracket soup with no
    obj/<< tokens walked ~6MB byte-at-a-time (17s) without
    tripping the count caps."""

    def _pdf(self, body: bytes) -> dict:
        pdf = b"%PDF-1.4\n" + body + b"\n%%EOF"
        return format_studio(
            action="pdf",
            text=base64.b64encode(pdf).decode())

    def test_pdf_token_soup_refused_by_step_cap(self) -> None:
        out = self._pdf(b"a " * 600_000)
        self.assertEqual(out["error_kind"], "bad_input")
        self.assertIn("step cap", out["error"])

    def test_pdf_name_and_bracket_soup_refused(self) -> None:
        for body in (b"/a " * 400_000, b"[" * 400_000,
                     b"a " * 300_000 + b"".join(
                         b"%d 0 obj<<>>endobj\n" % i
                         for i in range(25_000))):
            out = self._pdf(body)
            self.assertEqual(out["error_kind"], "bad_input")
            self.assertIn("cap", out["error"])

    def test_pdf_comment_and_space_soup_ok(self) -> None:
        # Fast-skipped spans must not be refused: comment and
        # whitespace runs are C-level skips, off-budget.
        out = self._pdf(b"%" + b"x" * 2_000_000 + b"\n"
                        b"1 0 obj<</Type/Page>>endobj")
        self.assertTrue(out["ok"])
        self.assertEqual(out["pages"], 1)
        self.assertFalse(out["scan_truncated"])
        out = self._pdf(b" " * 2_000_000
                        + b"1 0 obj<</Type/Page>>endobj")
        self.assertTrue(out["ok"])
        self.assertEqual(out["pages"], 1)

    def test_pdf_stream_soup_text_scan_truncated(self) -> None:
        body = (b"1 0 obj<</Type/Page>>endobj\n"
                b"2 0 obj<</Length 5>>stream\n"
                + b"x " * 600_000
                + b"\nendstream endobj")
        out = self._pdf(body)
        self.assertTrue(out["ok"])
        self.assertEqual(out["pages"], 1)
        self.assertTrue(out["scan_truncated"])
        self.assertTrue(out["preview_truncated"])
        self.assertIn("step budget", out["text_note"])

    def test_pdf_literal_soup_bounded(self) -> None:
        out = self._pdf(b"(" * 300_000)
        self.assertEqual(out["error_kind"], "bad_input")
        self.assertIn("literal string scan", out["error"])
        out = self._pdf(b"BT (" + b"x" * 2_000_000 + b") Tj ET")
        self.assertTrue(out["ok"])
        self.assertTrue(out["preview_truncated"])
        self.assertEqual(len(out["text_preview"]), 1000)

    def test_pdf_count_soup_refused_and_legit_pages_ok(
            self) -> None:
        out = self._pdf(b"<<" + b"/Count 1 " * 200_000 + b">>")
        self.assertEqual(out["error_kind"], "bad_input")
        self.assertIn("cap", out["error"])
        body = b"".join(b"%d 0 obj<</Type/Page>>endobj\n" % i
                        for i in range(1, 5_001))
        out = self._pdf(body)
        self.assertTrue(out["ok"])
        self.assertEqual(out["pages"], 5_000)



if __name__ == "__main__":
    unittest.main()
