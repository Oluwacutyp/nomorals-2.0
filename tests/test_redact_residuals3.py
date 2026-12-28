"""Redaction residuals 3 (live=False).

No-digit short credential values redact while Title-case
names render, name-shaped values render only in name
context (not free-text containers), preset
secret_redactions cannot inflate, ranked/war door
summaries present on non-corrupt refusals, builder
unknown-junk fields named. Play NGN, real_money=False.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (  # noqa: E402
    _public_dict, _redact_secret_text, septorch)


class T(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.store = str(self.dir / "s.json")
        for i in range(3):
            septorch("join", player=f"p{i}",
                     store_path=self.store)
            septorch("clan_create", player=f"p{i}",
                     clan=f"Clan {i}",
                     store_path=self.store)

    def do(self, action, player="p0", **kw):
        return septorch(action, player=player,
                        store_path=self.store, **kw)

    def corrupt(self, fn):
        state = json.loads(Path(self.store).read_text())
        fn(state)
        Path(self.store).write_text(json.dumps(state))

    def red(self, text, val):
        out = _redact_secret_text(text)
        self.assertNotIn(val, out, text)
        self.assertIn("[redacted]", out, text)

    def renders(self, text):
        self.assertEqual(_redact_secret_text(text), text)

    def test_nodigit_password_token(self):
        self.red("password hunter", "hunter")
        self.red("token abcdef", "abcdef")
        self.red("secret abcdef", "abcdef")
        self.red("pin hunter", "hunter")

    def test_nodigit_twins(self):
        self.red("my password is hunter", "hunter")
        self.red("token-abcdef", "abcdef")
        self.red("t o k e n abcdef", "abcdef")
        self.red("PASSWORD HUNTER", "HUNTER")
        self.red("p4ssword hunter", "hunter")
        self.red("password HuNtEr", "HuNtEr")
        self.red("secret-abcdef", "abcdef")
        self.red("pass-word hunter", "hunter")
        self.red("api key abcdef", "abcdef")
        self.red("password was hunter", "hunter")
        self.red("password equals hunter", "hunter")

    def test_nodigit_glued(self):
        self.red("passwordhunter", "hunter")
        self.red("tokenabcdef", "abcdef")
        self.renders("passwordless")
        self.renders("tokenize")

    def test_legit_names_render(self):
        for t in ("Password Bello", "Secret Society",
                  "Token Bello", "secret society",
                  "secret santa", "password reset",
                  "password manager", "token society",
                  "token launch", "secret level",
                  "pin board"):
            self.renders(t)

    def test_name_context_row_renders(self):
        out = _public_dict(
            {"rows": [{"name": "Token 12345678"}]})
        self.assertEqual(out["rows"][0]["name"],
                         "Token 12345678")
        self.assertNotIn("secret_redactions", out)

    def test_name_context_detail_redacts(self):
        out = _public_dict(
            {"detail": {"name": "Token 12345678"}})
        self.assertNotIn("12345678", str(out))
        self.assertEqual(out["secret_redactions"], 1)

    def test_name_context_nested_detail(self):
        out = _public_dict({"rows": [
            {"name": "Token 12345678",
             "detail": {"clan": "Token 87654321"}}]})
        self.assertEqual(out["rows"][0]["name"],
                         "Token 12345678")
        self.assertNotIn("87654321", str(out))

    def test_name_context_note_redacts(self):
        for k in ("note", "memo", "text", "description",
                  "message", "bridge"):
            out = _public_dict({k: {"name":
                                    "Token 12345678"}})
            self.assertNotIn("12345678", str(out), k)

    def test_name_context_body_redacts(self):
        for k in ("body", "content", "x", "Detail"):
            out = _public_dict({k: {"name":
                                    "Token 12345678"}})
            self.assertNotIn("12345678", str(out), k)

    def test_preset_count_no_inflate(self):
        out = _public_dict({"x": {
            "secret_redactions": 999,
            "note": "token abc123456"}})
        self.assertEqual(out["secret_redactions"], 1)
        self.assertEqual(
            out["x"]["secret_redactions"], 1)
        self.assertEqual(
            out["x"]["redactions_inner"], 999)

    def test_ranked_bad_page_summary(self):
        def fn(st):
            list(st["clans"].values())[0]["rating"] = "x"
        self.corrupt(fn)
        r = self.do("ranked_board", page=999)
        self.assertIn("clan_corrupt_rows", r)
        self.assertIn("clan_corrupt_fields", r)

    def test_ranked_secret_query_summary(self):
        r = self.do("ranked_board", query="token abc123")
        self.assertFalse(r.get("ok", True))
        self.assertIn("clan_corrupt_rows", r)

    def test_ranked_unknown_clan_summary(self):
        r = self.do("ranked_board", clan="Nope Clan")
        self.assertFalse(r.get("ok", True))
        self.assertIn("clan_corrupt_rows", r)
        self.assertEqual(r["clan_corrupt_rows"], 0)

    def test_ranked_ignored_param_summary(self):
        r = self.do("ranked_board", symbol="BTC")
        self.assertFalse(r.get("ok", True))
        self.assertIn("clan_corrupt_rows", r)

    def test_war_board_unknown_clan_summary(self):
        r = self.do("war_board", clan="Nope Clan")
        self.assertFalse(r.get("ok", True))
        self.assertIn("corrupt_rows", r)
        self.assertEqual(r["corrupt_rows"], 0)

    def test_war_board_bad_page_summary(self):
        r = self.do("war_board", page=999)
        self.assertIn("corrupt_rows", r)

    def test_builder_unknown_junk_named(self):
        def fn(st):
            c = list(st["clans"].values())[0]
            c["rating"] = 1300
            c["weird"] = {"nested": [1, 2]}
            c["blob"] = [[1]]
        self.corrupt(fn)
        r = self.do("ranked_board")
        fields = r.get("clan_corrupt_fields", [])
        self.assertTrue(
            any(f.startswith("unknown:") for f in fields),
            r)

    def test_builder_unknown_legit_invisible(self):
        def fn(st):
            c = list(st["clans"].values())[0]
            c["motto"] = "we rise"
            c["tags"] = ["a", "b"]
            c["meta"] = {"level": 3}
        self.corrupt(fn)
        r = self.do("ranked_board")
        self.assertEqual(r["clan_corrupt_rows"], 0, r)

    def test_war_builder_unknown_junk(self):
        def fn(st):
            c = list(st["clans"].values())[0]
            c["weird"] = {"nested": {"deep": 1}}
        self.corrupt(fn)
        r = self.do("war_board")
        self.assertTrue(any(
            f.startswith("unknown:")
            for f in r.get("corrupt_fields", [])), r)

    def test_clean_boards_zero_summary(self):
        r = self.do("ranked_board")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["clan_corrupt_rows"], 0)
        w = self.do("war_board")
        self.assertTrue(w["ok"], w)
        self.assertEqual(w["corrupt_rows"], 0)

    def test_pagination_unchanged(self):
        r = self.do("ranked_board", page=1, limit=2)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["clan_rows_limit"], 2)
        r2 = self.do("war_board", page=1, limit=2)
        self.assertTrue(r2["ok"], r2)
        bad = self.do("ranked_board", page=0)
        self.assertIn("clan_corrupt_rows", bad)
        bad2 = self.do("war_board", limit=51)
        self.assertIn("corrupt_rows", bad2)
        bad3 = self.do("war_board", qty="bogus")
        self.assertFalse(bad3.get("ok", True))
        self.assertIn("corrupt_rows", bad3)


if __name__ == "__main__":
    unittest.main()
