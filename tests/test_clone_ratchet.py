import unittest
from nomorals.agents.clone_ratchet import scan_clones, check_ratchet
A="def f(x):\n    y=x+1\n    z=y*2\n    if z>10:\n        return z-1\n    return z+1\n"
B="def g(q):\n    r=q+1\n    s=r*2\n    if s>10:\n        return s-1\n    return s+1\n"  # renamed clone
C="def h(x):\n    y=x+2\n    z=y*2\n    if z>10:\n        return z-1\n    return z+1\n"  # constant differs
class T(unittest.TestCase):
 def test_renamed_clone_found(self):
  r=scan_clones({"a.py":A,"b.py":B}); self.assertEqual(r["clone_groups"],1); self.assertEqual(r["cloned_functions"],2)
 def test_constant_difference_not_clone(self):
  self.assertEqual(scan_clones({"a.py":A,"c.py":C})["clone_groups"],0)
 def test_docstring_ignored(self):
  self.assertEqual(scan_clones({"a.py":A,"b.py":'def g(q):\n    "doc"\n'+B.split("\n",1)[1]})["clone_groups"],1)
 def test_tiny_not_counted(self):
  self.assertEqual(scan_clones({"a.py":"def f():\n return 1\n","b.py":"def g():\n return 1\n"})["verdict"],"no_clones")
 def test_garbage_refused(self):
  for bad in [{},None,{"a.py":1}]: self.assertEqual(scan_clones(bad)["verdict"],"bad_input")
  self.assertEqual(scan_clones({"a.py":A},min_nodes=1)["verdict"],"bad_input")
 def test_parse_error_named_unmeasurable(self):
  r=scan_clones({"a.py":A,"bad.py":"def ("}); self.assertEqual(len(r["parse_errors"]),1)
  self.assertEqual(check_ratchet(r,0)["verdict"],"unmeasurable")
 def test_ratchet_seed_fault_red_then_green(self):
  clean=scan_clones({"a.py":A}); self.assertTrue(check_ratchet(clean,0)["ok"])
  seeded=scan_clones({"a.py":A,"b.py":B})  # inject clone = seed fault
  self.assertEqual(check_ratchet(seeded,0)["verdict"],"regressed")
  self.assertFalse(check_ratchet(seeded,0)["ok"])
 def test_stale_baseline_named(self):
  self.assertEqual(check_ratchet(scan_clones({"a.py":A}),3)["verdict"],"tighten_baseline")
 def test_ratchet_garbage(self):
  self.assertEqual(check_ratchet({},0)["verdict"],"bad_input")
  self.assertEqual(check_ratchet(scan_clones({"a.py":A}),-1)["verdict"],"bad_input")
if __name__=="__main__": unittest.main()
