"""Devon web installable manifest + icons (audit99).

Before: neither UI declared a web app manifest or a
touch icon, so Add to Home Screen / Install produced
a plain browser shortcut -- browser chrome kept, the
page title as the name, a screenshot or blank icon --
instead of a standalone Devon app window with its own
name, icon and splash colours. The console CSP also
had no manifest-src, so even a linked manifest would
have been blocked there.

After: both UIs link a manifest (standalone display,
Devon name, the UI's own dark --bg as theme/background,
192px and 512px PNG icons matching the favicon mark)
plus apple-touch-icon and capable metas. The console
serves its manifest and icons on secret-free public
routes (the browser fetches them without the owner
token) and its CSP allows manifest-src 'self'.
"""
import json
import pathlib
import struct
import time
import unittest
import urllib.error
import urllib.request

from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
INDEX = (ROOT / "web/vercel/index.html").read_text()
CONSOLE = web_mod._CONSOLE_PAGE
PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _png_size(data):
    assert data[:8] == PNG_SIG, "not a PNG"
    assert data[12:16] == b"IHDR", "no IHDR"
    return struct.unpack(">II", data[16:24])


def _icon_sizes(manifest):
    return {icon["sizes"] for icon in manifest["icons"]}


class VercelManifestTests(unittest.TestCase):
    def test_head_links_manifest_and_touch_icon(self):
        self.assertTrue(
            '<link rel="manifest" '
            'href="manifest.webmanifest">' in INDEX)
        self.assertTrue(
            '<link rel="apple-touch-icon" '
            'href="icon-192.png">' in INDEX)
        self.assertTrue(
            '<meta name="mobile-web-app-capable" '
            'content="yes">' in INDEX)
        self.assertTrue(
            '<meta name="apple-mobile-web-app-title" '
            'content="Devon">' in INDEX)

    def test_manifest_and_icons_on_disk(self):
        path = ROOT / "web/vercel/manifest.webmanifest"
        manifest = json.loads(path.read_text())
        self.assertEqual(manifest["short_name"], "Devon")
        self.assertIn("Devon", manifest["name"])
        self.assertEqual(manifest["display"], "standalone")
        self.assertEqual(manifest["theme_color"], "#0f1115")
        self.assertEqual(
            manifest["background_color"], "#0f1115")
        self.assertTrue(
            {"192x192", "512x512"} <= _icon_sizes(manifest))
        for icon in manifest["icons"]:
            data = (ROOT / "web/vercel" / icon["src"]
                    ).read_bytes()
            want = tuple(
                int(n) for n in icon["sizes"].split("x"))
            self.assertEqual(_png_size(data), want,
                             icon["src"])
            self.assertEqual(icon["type"], "image/png")


class ConsoleManifestTests(unittest.TestCase):
    def test_head_links_manifest_and_touch_icon(self):
        self.assertTrue(
            '<link rel="manifest" '
            'href="/console/manifest.webmanifest">'
            in CONSOLE)
        self.assertTrue(
            '<link rel="apple-touch-icon" '
            'href="/console/icon-192.png">' in CONSOLE)
        self.assertTrue(
            '<meta name="mobile-web-app-capable" '
            'content="yes">' in CONSOLE)
        self.assertTrue(
            '<meta name="apple-mobile-web-app-title" '
            'content="Devon">' in CONSOLE)

    def test_public_routes_serve_manifest_and_icons(self):
        adapter = WebAdapter(
            host="127.0.0.1", port=0,
            token="audit99-" + "tok")
        self.assertTrue(adapter.start(lambda message: None))
        self.addCleanup(adapter.stop)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        base = f"http://127.0.0.1:{adapter.port}"

        def get(path):
            try:
                with urllib.request.urlopen(
                        base + path, timeout=5) as resp:
                    return (resp.status, resp.headers,
                            resp.read())
            except urllib.error.HTTPError as exc:
                return exc.code, exc.headers, exc.read()

        # No owner token: the browser fetches the
        # manifest and icons without it.
        status, headers, body = get(
            "/console/manifest.webmanifest")
        self.assertEqual(status, 200)
        self.assertIn("application/manifest+json",
                      headers.get("Content-Type", ""))
        manifest = json.loads(body)
        self.assertEqual(manifest["short_name"], "Devon")
        self.assertEqual(manifest["display"], "standalone")
        self.assertEqual(manifest["start_url"], "/console")
        self.assertEqual(manifest["theme_color"], "#101418")
        self.assertEqual(
            manifest["background_color"], "#101418")
        self.assertTrue(
            {"192x192", "512x512"} <= _icon_sizes(manifest))
        for icon in manifest["icons"]:
            status, headers, body = get(icon["src"])
            self.assertEqual(status, 200, icon["src"])
            self.assertIn("image/png",
                          headers.get("Content-Type", ""))
            want = tuple(
                int(n) for n in icon["sizes"].split("x"))
            self.assertEqual(_png_size(body), want,
                             icon["src"])
        # The page CSP must let the manifest load.
        status, headers, _body = get("/console")
        self.assertEqual(status, 200)
        self.assertIn(
            "manifest-src 'self'",
            headers.get("Content-Security-Policy", ""))


if __name__ == "__main__":
    unittest.main()
