import sys, unittest
sys.path.insert(0, ".")
from nomorals.agents.type_contract import (
    scan_sources, ratchet_verdict, make_baseline,
    validate_baseline_transition, department_of)

class Scan(unittest.TestCase):
    def test_full(self):
        r = scan_sources({"a.py": "def f(x: int) -> str: return ''\n"})
        self.assertTrue(r["ok"]); self.assertEqual(r["coverage"], 1.0)
        self.assertEqual(r["fully_annotated"], 1)
    def test_missing_named(self):
        r = scan_sources({"a.py": "def f(x, y: int): pass\n"})
        self.assertEqual(r["unannotated"], ["a.py:f->return", "a.py:f.x"])
        self.assertAlmostEqual(r["coverage"], 1/3)
    def test_any_is_unannotated_strength(self):
        r = scan_sources({"a.py": "from typing import Any\ndef f(x: Any) -> Any: return x\n"})
        self.assertEqual(r["coverage"], 0.0); self.assertEqual(r["strong"], 0)
        self.assertEqual(r["weak_any_slots"], 2); self.assertEqual(r["fully_annotated"], 0)
    def test_nested_any_weak(self):
        r = scan_sources({"a.py": "from typing import Any, Optional\n"
                                   "def f(x: list[Any], y: dict[str, int]) -> Optional[Any]: pass\n"})
        self.assertEqual(r["weak_any"], ["a.py:f->return", "a.py:f.x"])
        self.assertAlmostEqual(r["coverage"], 1/3)
    def test_string_annotations_resolved(self):
        r = scan_sources({"a.py": "def f(x: 'int', y: \"list[str]\") -> 'str': pass\n"})
        self.assertEqual(r["coverage"], 1.0)
    def test_string_any_resolved_weak(self):
        r = scan_sources({"a.py": "def f(x: 'Any', y: 'typing.Any') -> 'int': pass\n"})
        self.assertEqual(r["weak_any"], ["a.py:f.x", "a.py:f.y"])
    def test_any_aliases(self):
        src = ("from typing import Any as A\nimport typing as t\n"
               "def f(x: A, y: t.Any) -> int: pass\n")
        r = scan_sources({"a.py": src})
        self.assertEqual(r["weak_any"], ["a.py:f.x", "a.py:f.y"])
    def test_unresolved_string_named_strength_zero(self):
        r = scan_sources({"a.py": "def f(x: 'int |') -> int: pass\n"})
        self.assertEqual(r["unresolved"], ["a.py:f.x"]); self.assertEqual(r["coverage"], 0.5)
    def test_private_skipped_dunder_counted(self):
        src = ("def _g(x): pass\nclass C:\n"
               " def __init__(self, x: int) -> None: pass\n"
               " def _hidden(self, y): pass\n")
        r = scan_sources({"a.py": src})
        self.assertEqual(r["functions"], 1); self.assertEqual(r["coverage"], 1.0)
        self.assertEqual(r["rows"][0]["qualname"], "C.__init__")
    def test_staticmethod_first_arg_real(self):
        src = ("class C:\n @staticmethod\n def f(self) -> int: pass\n"
               " @classmethod\n def g(cls, x: int) -> int: pass\n"
               " @property\n def h(self) -> int: pass\n")
        r = scan_sources({"a.py": src})
        self.assertEqual(r["unannotated"], ["a.py:C.f.self"])
        self.assertEqual(r["slots"], 5)
    def test_plain_self_arg_real(self):
        r = scan_sources({"a.py": "def f(self) -> int: pass\n"})
        self.assertEqual(r["unannotated"], ["a.py:f.self"])
    def test_overload_and_nested_counted(self):
        src = ("from typing import overload\n@overload\ndef f(x: int) -> int: ...\n"
               "def outer(a: int) -> int:\n def inner(b): pass\n return a\n")
        r = scan_sources({"a.py": src})
        self.assertIn("a.py:outer.inner.b", r["unannotated"])
        self.assertEqual(r["functions"], 3)
    def test_varargs_async(self):
        r = scan_sources({"a.py": "async def f(*args: int, **kw: str) -> None: pass\n"})
        self.assertEqual((r["slots"], r["coverage"]), (3, 1.0))
    def test_garbage_empty_syntax(self):
        for bad in [None, {}, [], {"a.py": 3}, {3: "x"}]:
            self.assertEqual(scan_sources(bad)["kind"], "bad_input")
        self.assertEqual(scan_sources({"a.py": "x=1\n"})["kind"], "empty")
        r = scan_sources({"a.py": "def f(:\n"})
        self.assertEqual(r["kind"], "unknown"); self.assertTrue(r["parse_errors"])
        self.assertEqual(scan_sources({"a.py": "def f(x: int) -> int: pass\n"},
                                      exclusions="x")["kind"], "bad_input")
    def test_department_of(self):
        self.assertEqual(department_of("nomorals/agents/x.py"), "agents")
        self.assertEqual(department_of("tests/test_x.py"), "tests")
        self.assertEqual(department_of("x.py"), "(root)")
    def test_per_department(self):
        r = scan_sources({"nomorals/agents/a.py": "def f(x: int) -> int: pass\n",
                          "nomorals/media/b.py": "def g(y): pass\n"})
        self.assertEqual(r["by_department"]["agents"]["coverage"], 1.0)
        self.assertEqual(r["by_department"]["media"]["coverage"], 0.0)
    def test_exclusions_counted_named_unused(self):
        src = {"nomorals/voice/rvc.py": "def f(x): pass\n",
               "a.py": "def g(y: int) -> int: pass\n"}
        r = scan_sources(src, exclusions=["nomorals/voice/", "nope/"])
        self.assertEqual(r["coverage"], 1.0)
        self.assertEqual(r["excluded"], ["nomorals/voice/rvc.py:f"])
        self.assertEqual(r["excluded_slots"], 2)
        self.assertEqual(r["unused_exclusions"], ["nope/"])
    def test_per_slot_detail(self):
        r = scan_sources({"a.py": "def f(x: int, y) -> Any: pass\n"})
        detail = {s["name"]: (s["status"], s["strength"])
                  for s in r["rows"][0]["slot_detail"]}
        self.assertEqual(detail, {"x": ("strong", 1), "y": ("missing", 0),
                                  "return": ("weak_any", 0)})

class Ratchet(unittest.TestCase):
    def base(self, src):
        return make_baseline(scan_sources(src))
    def test_held_improved(self):
        b = self.base({"a.py": "def f(x) -> int: pass\n"})
        s = scan_sources({"a.py": "def f(x) -> int: pass\n"})
        self.assertEqual(ratchet_verdict(s, b)["verdict"], "held")
        s2 = scan_sources({"a.py": "def f(x: int) -> int: pass\n"})
        v = ratchet_verdict(s2, b)
        self.assertEqual(v["verdict"], "improved"); self.assertEqual(v["risen_slots"], ["a.py:f.x"])
    def test_int_to_any_is_drop(self):
        b = self.base({"a.py": "def f(x: int) -> int: pass\n"})
        s = scan_sources({"a.py": "def f(x: Any) -> int: pass\n"})
        v = ratchet_verdict(s, b)
        self.assertEqual(v["verdict"], "regressed"); self.assertEqual(v["dropped_slots"], ["a.py:f.x"])
    def test_new_weak_named_even_if_coverage_up(self):
        b = self.base({"a.py": "def f(x) -> int: pass\n"})
        s = scan_sources({"a.py": "def f(x: int) -> int: pass\ndef g(y): pass\n"})
        v = ratchet_verdict(s, b)
        self.assertEqual(v["verdict"], "regressed")
        self.assertIn("a.py:g.y", v["new_weak_slots"])
    def test_department_floor_blocks_global_rise(self):
        b = self.base({"nomorals/agents/a.py": "def f(x: int) -> int: pass\n",
                       "nomorals/media/b.py": "def g(y: int) -> int: pass\n"})
        s = scan_sources({"nomorals/agents/a.py": "def f(x: int) -> int: pass\n"
                                                  "def h(z: int) -> int: pass\n",
                          "nomorals/media/b.py": "def g(y) -> int: pass\n"})
        v = ratchet_verdict(s, b)
        self.assertEqual(v["verdict"], "regressed")
        self.assertEqual([d["department"] for d in v["department_regressions"]], ["media"])
    def test_added_exclusion_regression(self):
        b = self.base({"a.py": "def f(x) -> int: pass\n"})
        s = scan_sources({"a.py": "def f(x) -> int: pass\n",
                          "b.py": "def g(y) -> int: pass\n"}, exclusions=["b.py"])
        v = ratchet_verdict(s, b)
        self.assertEqual(v["verdict"], "regressed"); self.assertEqual(v["added_exclusions"], ["b.py"])
    def test_removed_slots_named(self):
        b = self.base({"a.py": "def f(x: int) -> int: pass\ndef g(y: int) -> int: pass\n"})
        s = scan_sources({"a.py": "def f(x: int) -> int: pass\n"})
        v = ratchet_verdict(s, b)
        self.assertEqual(v["removed_slots"], ["a.py:g->return", "a.py:g.y"])
    def test_legacy_baseline(self):
        s = scan_sources({"a.py": "def f(x: int) -> int: pass\ndef g(y): pass\n"})
        v = ratchet_verdict(s, {"coverage": 0.0, "unannotated": []})
        self.assertEqual(v["verdict"], "regressed")
    def test_garbage_baseline(self):
        s = scan_sources({"a.py": "def f(x: int) -> int: pass\n"})
        for b in [None, {"coverage": 2}, {"coverage": True},
                  {"coverage": 0, "unannotated": "x"},
                  {"coverage": 0, "department_floors": {"a": 2}},
                  {"coverage": 0, "slot_strength": {"a.py:f.x": 2}}]:
            self.assertEqual(ratchet_verdict(s, b)["kind"], "bad_input")
    def test_tighten_only_transition(self):
        old = self.base({"a.py": "def f(x: int) -> int: pass\n"})
        same = self.base({"a.py": "def f(x: int) -> int: pass\n"})
        self.assertEqual(validate_baseline_transition(old, same)["verdict"],
                         "tightened_or_held")
        looser = self.base({"a.py": "def f(x) -> int: pass\n"})
        v = validate_baseline_transition(old, looser)
        self.assertEqual(v["verdict"], "loosened"); self.assertTrue(v["loosened"])
        blessed = dict(same); blessed["exclusions"] = ["a.py"]
        self.assertEqual(validate_baseline_transition(old, blessed)["verdict"], "loosened")

if __name__ == "__main__":
    unittest.main()
