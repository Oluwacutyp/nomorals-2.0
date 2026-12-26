"""API-break diff: breaks named, additions free, garbage refused."""

import unittest

from nomorals.agents.api_break import diff_api, extract_public_api

BEFORE = '''
LIMIT = 10
_helper = 1

def fetch(url, timeout=30, *, retries=2):
    return url

async def stream(url):
    yield url

class Client:
    kind = "http"
    def get(self, path, headers=None):
        return path
    def _secret(self):
        return None
'''


def kinds(out):
    return {b["kind"] for b in out["breaks"]}


class TestDiffApi(unittest.TestCase):
    def test_identical_is_compatible_explicitly(self):
        out = diff_api(BEFORE, BEFORE)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["verdict"], "compatible")
        self.assertEqual(out["breaks"], [])
        self.assertGreater(out["counts"]["before_symbols"], 0)

    def test_removed_symbol_and_possible_rename(self):
        after = BEFORE.replace("def fetch(", "def fetch_url(")
        out = diff_api(BEFORE, after)
        self.assertEqual(out["verdict"], "breaking")
        removed = [b for b in out["breaks"] if b["kind"] == "symbol_removed"]
        self.assertEqual(len(removed), 1)
        self.assertIn("possible rename to 'fetch_url'", removed[0]["detail"])

    def test_param_renamed_breaks_keyword_callers(self):
        out = diff_api(BEFORE, BEFORE.replace("timeout=30", "deadline=30"))
        self.assertIn("param_renamed", kinds(out))
        self.assertNotIn("param_removed", kinds(out))

    def test_required_param_added_breaks_optional_is_free(self):
        out = diff_api("def f(a):\n    pass\n",
                       "def f(a, b, c=1):\n    pass\n")
        self.assertIn("required_param_added", kinds(out))
        self.assertTrue(any(x["kind"] == "param_added"
                            for x in out["additions"]))
        ok = diff_api("def f(a):\n    pass\n",
                      "def f(a, b=1, *args, flag=False, **kw):\n    pass\n")
        self.assertEqual(ok["verdict"], "compatible", ok)

    def test_default_dropped_and_changed(self):
        dropped = diff_api(BEFORE, BEFORE.replace("timeout=30", "timeout"))
        self.assertIn("param_became_required", kinds(dropped))
        changed = diff_api(BEFORE, BEFORE.replace("timeout=30", "timeout=5"))
        hit = [b for b in changed["breaks"] if b["kind"] == "default_changed"]
        self.assertEqual(len(hit), 1)
        self.assertEqual(hit[0]["severity"], "behavioral")

    def test_vararg_kwarg_removed(self):
        out = diff_api("def f(a, *args, **kw):\n    pass\n",
                       "def f(a):\n    pass\n")
        self.assertEqual(kinds(out), {"vararg_removed", "kwarg_removed"})

    def test_positional_only_and_async_change(self):
        out = diff_api("def f(a, b):\n    pass\n",
                       "async def f(a, b, /):\n    pass\n")
        self.assertIn("param_became_positional_only", kinds(out))
        self.assertIn("async_changed", kinds(out))

    def test_class_method_attr_base_breaks(self):
        before = ("class C(Base):\n    kind = 'x'\n"
                  "    def get(self, p):\n        return p\n")
        after = "class C:\n    kind = 'y'\n"
        out = diff_api(before, after)
        self.assertTrue({"base_removed", "method_removed", "value_changed"}
                        <= kinds(out), out)

    def test_value_change_is_behavioral_break(self):
        out = diff_api(BEFORE, BEFORE.replace("LIMIT = 10", "LIMIT = 99"))
        hit = [b for b in out["breaks"] if b["symbol"] == "LIMIT"]
        self.assertEqual(hit[0]["severity"], "behavioral")

    def test_private_names_are_not_surface(self):
        out = diff_api(BEFORE, BEFORE.replace("_helper = 1", "_helper = 2")
                       .replace("def _secret", "def _hidden"))
        self.assertEqual(out["verdict"], "compatible", out)

    def test_dunder_all_restricts_and_export_drop_breaks(self):
        before = "__all__ = ['f', '_g']\n\ndef f():\n    pass\n\ndef _g():\n    pass\n\ndef h():\n    pass\n"
        api = extract_public_api(before)
        self.assertEqual(sorted(api["symbols"]), ["_g", "f"])
        after = before.replace("['f', '_g']", "['f']")
        out = diff_api(before, after)
        self.assertEqual(out["verdict"], "breaking")
        self.assertTrue(any(b["symbol"] == "_g" for b in out["breaks"]))

    def test_dynamic_all_named_not_guessed(self):
        src = "__all__ = build()\n\ndef f():\n    pass\n"
        out = diff_api(src, src)
        self.assertEqual(out["verdict"], "compatible")
        self.assertTrue(any("dynamic" in n["detail"] for n in out["notes"]))

    def test_annotation_change_is_note_not_break(self):
        out = diff_api("def f(a: int) -> int:\n    return a\n",
                       "def f(a: str) -> str:\n    return a\n")
        self.assertEqual(out["verdict"], "compatible", out)
        self.assertTrue(out["notes"])

    def test_kind_change_breaks(self):
        out = diff_api("def f():\n    pass\n", "f = 3\n")
        self.assertIn("symbol_kind_changed", kinds(out))

    def test_garbage_and_unparseable_named_by_side(self):
        for before, after, side in [(None, BEFORE, "before"),
                                    (BEFORE, "", "after"),
                                    ("def f(:\n", BEFORE, "before"),
                                    (BEFORE, "class :\n", "after")]:
            out = diff_api(before, after)
            self.assertFalse(out["ok"], out)
            self.assertEqual(out["verdict"], "unknown")
            self.assertIn(side, out["detail"])

    def test_positional_reorder_and_insert_shift_break(self):
        reordered = diff_api("def f(a, b):\n    pass\n",
                             "def f(b, a):\n    pass\n")
        self.assertIn("param_shifted", kinds(reordered))
        inserted = diff_api("def f(a, c=1):\n    pass\n",
                            "def f(a, b=2, c=1):\n    pass\n")
        self.assertIn("param_shifted", kinds(inserted))
        appended = diff_api("def f(a, c=1):\n    pass\n",
                            "def f(a, c=1, b=2):\n    pass\n")
        self.assertEqual(appended["verdict"], "compatible", appended)

    def test_vararg_kwarg_rename_is_invisible(self):
        out = diff_api("def f(a, *args, **kw):\n    pass\n",
                       "def f(a, *rest, **opts):\n    pass\n")
        self.assertEqual(out["verdict"], "compatible", out)

    def test_additions_only_compatible(self):
        out = diff_api(BEFORE, BEFORE + "\n\ndef extra():\n    pass\n")
        self.assertEqual(out["verdict"], "compatible", out)
        self.assertTrue(any(x["symbol"] == "extra"
                            for x in out["additions"]))


if __name__ == "__main__":
    unittest.main()
