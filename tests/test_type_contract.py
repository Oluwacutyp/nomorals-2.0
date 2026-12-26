import sys, unittest
sys.path.insert(0, ".")
from nomorals.agents.type_contract import scan_sources, ratchet_verdict
class T(unittest.TestCase):
    def test_full(self):
        r=scan_sources({"a.py":"def f(x: int) -> str: return ''\n"})
        self.assertTrue(r["ok"]); self.assertEqual(r["coverage"],1.0); self.assertEqual(r["fully_annotated"],1)
    def test_missing_named(self):
        r=scan_sources({"a.py":"def f(x, y: int): pass\n"})
        self.assertEqual(r["unannotated"],["a.py:f->return","a.py:f.x"]); self.assertAlmostEqual(r["coverage"],1/3)
    def test_private_skipped_self_skipped(self):
        r=scan_sources({"a.py":"def _g(x): pass\nclass C:\n def m(self, x: int) -> int: return x\n"})
        self.assertEqual(r["functions"],1); self.assertEqual(r["coverage"],1.0)
    def test_any_weak_not_full(self):
        r=scan_sources({"a.py":"from typing import Any\ndef f(x: Any) -> Any: return x\n"})
        self.assertEqual(r["coverage"],1.0); self.assertEqual(r["fully_annotated"],0); self.assertEqual(r["weak_any_slots"],2)
    def test_garbage(self):
        for bad in [None,{},[],{"a.py":3},{3:"x"}]:
            self.assertEqual(scan_sources(bad)["kind"],"bad_input")
    def test_empty_not_pass(self):
        self.assertEqual(scan_sources({"a.py":"x=1\n"})["kind"],"empty")
    def test_syntax_unknown(self):
        r=scan_sources({"a.py":"def f(:\n"}); self.assertEqual(r["kind"],"unknown"); self.assertTrue(r["parse_errors"])
    def test_varargs(self):
        r=scan_sources({"a.py":"def f(*args: int, **kw: str) -> None: pass\n"})
        self.assertEqual(r["slots"],3); self.assertEqual(r["coverage"],1.0)
    def test_async(self):
        r=scan_sources({"a.py":"async def f(x: int) -> int: return x\n"}); self.assertEqual(r["coverage"],1.0)
    def test_ratchet_held(self):
        s=scan_sources({"a.py":"def f(x): pass\n"})
        v=ratchet_verdict(s,{"coverage":s["coverage"],"unannotated":s["unannotated"]})
        self.assertEqual(v["verdict"],"held")
    def test_ratchet_new_named_even_if_coverage_up(self):
        s=scan_sources({"a.py":"def f(x: int) -> int: return x\ndef g(y): pass\n"})
        v=ratchet_verdict(s,{"coverage":0.0,"unannotated":[]})
        self.assertEqual(v["verdict"],"regressed"); self.assertIn("a.py:g.y",v["new_unannotated"])
    def test_ratchet_improved(self):
        s=scan_sources({"a.py":"def f(x: int) -> int: return x\n"})
        v=ratchet_verdict(s,{"coverage":0.0,"unannotated":["a.py:f.x"]})
        self.assertEqual(v["verdict"],"improved"); self.assertEqual(v["fixed"],["a.py:f.x"])
    def test_ratchet_garbage(self):
        s=scan_sources({"a.py":"def f(x: int) -> int: return x\n"})
        for b in [None,{"coverage":2,"unannotated":[]},{"coverage":True,"unannotated":[]},{"coverage":0,"unannotated":"x"}]:
            self.assertEqual(ratchet_verdict(s,b)["kind"],"bad_input")
        self.assertEqual(ratchet_verdict({"ok":False},{"coverage":0,"unannotated":[]})["kind"],"bad_input")
    def test_deterministic(self):
        src={"b.py":"def g(y): pass\n","a.py":"def f(x): pass\n"}
        self.assertEqual(scan_sources(src)["unannotated"],scan_sources(src)["unannotated"])
if __name__=="__main__": unittest.main()
