import unittest
from nomorals.agents.never_contract import scan, check_ratchet, KINDS
def S(src, **kw): return scan({"a.py": src}, **kw)
def kinds(r): return [v["kind"] for v in r["violations"]]
IMP="from typing import Never\n"
class T(unittest.TestCase):
 def test_kinds(self): self.assertEqual(len(KINDS),6)
 def test_return_safe(self):
  r=S(IMP+"def f()->Never: raise SystemExit\n"); self.assertEqual((r["verdict"],r["safe"]),("clean",1))
 def test_param_safe(self): # distinct from NoReturn W113
  r=S(IMP+"def f(x:Never)->int: return 1\n"); self.assertEqual(r["verdict"],"clean")
 def test_var_safe(self):
  r=S(IMP+"x: Never\n"); self.assertEqual(r["verdict"],"clean")
 def test_union_safe(self):
  r=S(IMP+"def f(x:int|Never): pass\n"); self.assertEqual(r["verdict"],"clean")
 def test_container_safe(self):
  r=S(IMP+"def f(x:list[Never]): pass\n"); self.assertEqual(r["verdict"],"clean")
 def test_callable_param_safe(self):
  r=S("from typing import Never, Callable\ndef f(g:Callable[[Never],int]): pass\n"); self.assertEqual(r["verdict"],"clean")
 def test_callable_return_safe(self):
  r=S("from typing import Never, Callable\ndef f(g:Callable[...,Never]): pass\n"); self.assertEqual(r["verdict"],"clean")
 def test_string_annotation_safe(self):
  r=S(IMP+"def f(x:'Never'): pass\n"); self.assertEqual(r["verdict"],"clean")
 def test_alias_safe(self):
  r=S("from typing import Never as N\ndef f(x:N): pass\n"); self.assertEqual(r["verdict"],"clean")
 def test_attribute_safe(self):
  r=S("import typing\ndef f(x:typing.Never): pass\n"); self.assertEqual(r["verdict"],"clean")
 def test_typing_extensions_safe(self):
  r=S("from typing_extensions import Never\ndef f(x:Never): pass\n"); self.assertEqual(r["verdict"],"clean")
 def test_local_alias_safe(self):
  r=S(IMP+"N=Never\ndef f(x:N): pass\n"); self.assertEqual(r["verdict"],"clean")
 def test_call(self):
  r=S(IMP+"Never()\n"); self.assertEqual(kinds(r),["never_call"])
 def test_decorator(self):
  r=S(IMP+"@Never\ndef f(): pass\n"); self.assertEqual(kinds(r),["never_as_decorator"])
 def test_decorator_call(self):
  r=S(IMP+"@Never()\ndef f(): pass\n"); self.assertEqual(kinds(r),["never_as_decorator"])
 def test_subscript(self):
  r=S(IMP+"x=Never[int]\n"); self.assertEqual(kinds(r),["never_subscript"])
 def test_subscript_annotation(self):
  r=S(IMP+"def f(x:Never[int]): pass\n"); self.assertEqual(kinds(r),["never_subscript"])
 def test_base(self):
  r=S(IMP+"class C(Never): pass\n"); self.assertEqual(kinds(r),["never_as_base"])
 def test_isinstance(self):
  r=S(IMP+"isinstance(1,Never)\n"); self.assertEqual(kinds(r),["never_isinstance"])
 def test_issubclass_tuple(self):
  r=S(IMP+"issubclass(int,(str,Never))\n"); self.assertEqual(kinds(r),["never_isinstance"])
 def test_bare(self):
  r=S(IMP+"print(Never)\n"); self.assertEqual(kinds(r),["bare_never"])
 def test_foreign_outside_denominator(self):
  r=S("from other import Never\ndef f(x:Never): pass\n"); self.assertEqual((r["verdict"],r["denominator"],r["foreign_markers"]),("no_sites",0,1))
 def test_foreign_attribute(self):
  r=S("import other\nx=other.Never\n"); self.assertEqual(r["foreign_markers"],1)
 def test_unimported_unknown(self):
  r=S("def f(x:Never): pass\n"); self.assertEqual(r["verdict"],"unknown")
 def test_shadowed_unknown(self):
  r=S(IMP+"def Never(): pass\ndef f(x:Never): pass\n"); self.assertEqual(r["verdict"],"unknown")
 def test_star_unknown(self):
  r=S("from typing import *\ndef f(x:Never): pass\n"); self.assertEqual(r["verdict"],"unknown")
 def test_conditional_unknown(self):
  r=S("if True:\n from typing import Never\ndef f(x:Never): pass\n"); self.assertEqual(r["verdict"],"unknown")
 def test_parse_unknown(self):
  r=S("def f(:\n"); self.assertEqual(r["verdict"],"unknown")
 def test_no_sites_never_clean(self):
  r=S("x=1\n"); self.assertEqual(r["verdict"],"no_sites")
 def test_bad_input(self):
  self.assertEqual(scan("x")["verdict"],"bad_input"); self.assertEqual(scan({"a.py":1})["verdict"],"bad_input")
 def test_no_sources(self): self.assertEqual(scan({})["verdict"],"no_sources")
 def test_identity_line_move_stable(self):
  a=S(IMP+"Never()\n")["violations"][0]["identity"]; b=S("\n\n"+IMP+"Never()\n")["violations"][0]["identity"]; self.assertEqual(a,b)
 def test_no_raw_source(self):
  r=S(IMP+"Never(secret_value)\n"); self.assertNotIn("secret_value",str(r["violations"]))
 def test_test_exempt_counted(self):
  r=scan({"tests/test_a.py":IMP+"Never()\n"}); self.assertEqual((r["test_exempt"],r["denominator"]),(1,0))
  r2=scan({"tests/test_a.py":IMP+"Never()\n"},include_tests=True); self.assertEqual(kinds(r2),["never_call"])
 def test_exclusions_counted_unused_named(self):
  r=scan({"a.py":IMP+"Never()\n","b.py":"x=1\n"},exclusions=["a.py","zzz/"])
  self.assertEqual((r["excluded"],r["unused_exclusions"]),(1,["zzz/"]))
 def test_denominator_safe(self):
  r=S(IMP+"def f(x:Never): pass\nNever()\n"); self.assertEqual((r["denominator"],r["safe"]), (2,1))
 def test_ratchet_ok_regression_stale_unknown(self):
  r=S(IMP+"Never()\n"); ident=r["violations"][0]["identity"]
  self.assertEqual(check_ratchet(r,[ident])["verdict"],"ok")
  self.assertEqual(check_ratchet(r,[])["verdict"],"regression")
  self.assertEqual(check_ratchet(r,[ident,"old"])["stale_baseline"],["old"])
  self.assertEqual(check_ratchet(S("x=1\n"),[])["verdict"],"unknown")
  self.assertEqual(check_ratchet("x",[])["verdict"],"bad_input")
if __name__=="__main__": unittest.main()
