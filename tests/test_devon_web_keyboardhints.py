"""Devon web mobile keyboard hints.

Before: no field in either UI carried enterkeyhint, so the
phone keyboard's action key showed a generic return arrow
everywhere -- in the composer, where Enter actually sends,
and in all 51 search fields, where Enter searches. Search
fields also left autocapitalize/autocorrect/spellcheck at
their defaults, so phones capitalised and "corrected" the
words people searched for.

After: the composer asks for a Send key, every search field
asks for a Search key with capitalisation, autocorrect and
spellcheck off, token fields ask for Done, and the dynamic
edit box honestly asks for Enter (it inserts a newline).
"""
import pathlib
import re
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
INDEX = (ROOT / "web/vercel/index.html").read_text()
APP = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


def _attrs(tag):
    return dict(re.findall(r'([\w-]+)="([^"]*)"', tag))


def _tags(source, name):
    return [_attrs(t) for t in
            re.findall(r"<%s\b[^>]*>" % name, source)]


class KeyboardHintTests(unittest.TestCase):
    def _check(self, name, source, composer_id):
        areas = {a.get("id"): a for a in _tags(source, "textarea")}
        self.assertIn(composer_id, areas, name + " composer")
        composer = areas[composer_id]
        self.assertEqual(composer.get("enterkeyhint"), "send",
                         name + " composer key is not Send")
        self.assertEqual(composer.get("autocapitalize"),
                         "sentences",
                         name + " composer capitalisation")
        inputs = _tags(source, "input")
        searches = [a for a in inputs
                    if a.get("type") == "search"]
        self.assertGreaterEqual(len(searches), 20,
                                name + " search fields missing")
        for field in searches:
            label = name + " search " + str(field.get("id"))
            self.assertEqual(field.get("enterkeyhint"),
                             "search", label + " key")
            self.assertEqual(field.get("autocapitalize"),
                             "off", label + " capitalisation")
            self.assertEqual(field.get("autocorrect"), "off",
                             label + " autocorrect")
            self.assertEqual(field.get("spellcheck"), "false",
                             label + " spellcheck")
        passwords = [a for a in inputs
                     if a.get("type") == "password"]
        self.assertTrue(passwords, name + " token field")
        for field in passwords:
            self.assertEqual(field.get("enterkeyhint"), "done",
                             name + " token key is not Done")

    def test_vercel_ui_keyboard_hints(self):
        self._check("vercel", INDEX, "chat-input")

    def test_console_ui_keyboard_hints(self):
        self._check("console", CONSOLE, "text")

    def test_edit_box_key_is_enter(self):
        pattern = (r'setAttribute\(\s*"enterkeyhint"\s*,'
                   r'\s*"enter"\s*\)')
        self.assertTrue(re.search(pattern, APP),
                        "vercel edit box key not Enter")
        self.assertTrue(re.search(pattern, CONSOLE),
                        "console edit box key not Enter")


if __name__ == "__main__":
    unittest.main()
