"""Devon web app shortcuts: long-press the icon, land somewhere.

Before: audit99 made both UIs installable and the panel
deep links (#/chat/panel/<key>) reopen saved/reminders/
gallery/home from a copied link, but neither manifest
declared ``shortcuts``, so long-pressing the installed
Devon icon offered nothing and every visit started at
the plain chat, hunting panels by hand.

After: both manifests declare the same four shortcuts
(Saved, Reminders, Gallery, Home) whose urls are the
existing panel deep links inside each UI's scope — hash
only, known panel keys only, no query, no words, no
credential ever rides a shortcut.
"""
import json
import pathlib
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]

EXPECTED = [
    ("Saved", "saved"),
    ("Reminders", "remind"),
    ("Gallery", "gallery"),
    ("Home", "home"),
]


class AppShortcutTests(unittest.TestCase):
    def _check(self, manifest, prefix, icon):
        shortcuts = manifest.get("shortcuts")
        self.assertIsInstance(shortcuts, list,
                              "manifest declares no shortcuts")
        self.assertEqual(
            [(s.get("name"), s.get("url"))
             for s in shortcuts],
            [(name, prefix + "#/chat/panel/" + key)
             for name, key in EXPECTED])
        for s in shortcuts:
            self.assertTrue(s.get("short_name"))
            self.assertTrue(s.get("description"))
            # Hash-only deep link: no query string can
            # carry words or a credential into the icon.
            self.assertNotIn("?", s["url"])
            self.assertNotIn("token", s["url"])
            icons = s.get("icons") or []
            self.assertEqual(
                [(i.get("src"), i.get("sizes"))
                 for i in icons],
                [(icon, "192x192")])

    def test_vercel_manifest_shortcuts(self):
        manifest = json.loads(
            (ROOT / "web/vercel/manifest.webmanifest")
            .read_text())
        self._check(manifest, "./", "icon-192.png")
        self.assertTrue(
            (ROOT / "web/vercel/icon-192.png").exists())

    def test_console_manifest_shortcuts(self):
        manifest = json.loads(web_mod._CONSOLE_MANIFEST)
        self._check(manifest, "/console",
                    "/console/icon-192.png")


if __name__ == "__main__":
    unittest.main()
