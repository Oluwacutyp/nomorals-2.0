import unittest
from nomorals.agents.assert_type_contract import scan, check_ratchet, KINDS
def S(src, **kw): return scan({"a.py": src}, **kw)
def kinds(r): return [v["kind"] for v in r["violations"]]
IMP="from typing import assert_type\n"
class T(unittest.TestCase):
 def test_kinds(self): self.assertEqual(len(KINDS),8)
 def test_safe_builtin(self):
  r=S(IMP+"assert_type(1,int)\n"); self.assertEqual((r["verdict"],r["safe"]),("clean",1))
 def test_safe_none(self):
  r=S(IMP+"assert_type(None,None)\n"); self.assertEqual(r["verdict"],"clean")
 def test_safe_generic_union(self):
  r=S(IMP+"assert_type(x,list[int]|str)\n"); self.assertEqual(r["verdict"],"clean")
 def test_safe_class(self):
  r=S(IMP+"class C: pass\nassert_type(x,C)\n"); self.assertEqual(r["verdict"],"clean")
 def test_safe_typing_name(self):
  r=S("from typing import assert_type, Any\nassert_type(x,Any)\n"); self.assertEqual(r["verdict"],"clean")
 def test_safe_attribute(self):
  r=S("import typing\ntyping.assert_type(1,int)\n"); self.assertEqual(r["verdict"],"clean")
 def test_safe_alias(self):
  r=S("from typing import assert_type as at\nat(1,int)\n"); self.assertEqual(r["verdict"],"clean")
 def test_safe_typing_extensions(self):
  r=S("from typing_extensions import assert_type\nassert_type(1,int)\n"); self.assertEqual(r["verdict"],"clean")
 def test_safe_local_alias(self):
  r=S(IMP+"at=assert_type\nat(1,int)\n"); self.assertEqual(r["verdict"],"clean")
 def test_safe_attribute_type(self):
  r=S("import typing\nfrom typing import assert_type\nassert_type(x,typing.Any)\n"); self.assertEqual(r["verdict"],"clean")
 def test_arity_zero(self):
  r=S(IMP+"assert_type()\n"); self.assertEqual(kinds(r),["assert_type_arity"])
 def test_arity_one(self):
  r=S(IMP+"assert_type(1)\n"); self.assertEqual(kinds(r),["assert_type_arity"])
 def test_arity_three(self):
  r=S(IMP+"assert_type(1,int,3)\n"); self.assertEqual(kinds(r),["assert_type_arity"])
 def test_keyword_positional_only(self):
  r=S(IMP+"assert_type(1,typ=int)\n"); self.assertEqual(kinds(r),["assert_type_arity"])
 def test_keyword_both(self):
  r=S(IMP+"assert_type(val=1,typ=int)\n"); self.assertEqual(kinds(r),["assert_type_arity"])
 def test_non_type_number(self):
  r=S(IMP+"assert_type(1,5)\n"); self.assertEqual(kinds(r),["assert_type_non_type"])
 def test_non_type_string(self):
  r=S(IMP+"assert_type(1,'int')\n"); self.assertEqual(kinds(r),["assert_type_non_type"])
 def test_non_type_collection(self):
  r=S(IMP+"assert_type(1,[int])\n"); self.assertEqual(kinds(r),["assert_type_non_type"])
 def test_non_type_tuple(self):
  r=S(IMP+"assert_type(1,(int,str))\n"); self.assertEqual(kinds(r),["assert_type_non_type"])
 def test_non_type_lambda(self):
  r=S(IMP+"assert_type(1,lambda: int)\n"); self.assertEqual(kinds(r),["assert_type_non_type"])
 def test_non_type_operator(self):
  r=S(IMP+"assert_type(1,int+str)\n"); self.assertEqual(kinds(r),["assert_type_non_type"])
 def test_non_type_union_member(self):
  r=S(IMP+"assert_type(1,int|5)\n"); self.assertEqual(kinds(r),["assert_type_non_type"])
 def test_non_type_function(self):
  r=S(IMP+"def f(): pass\nassert_type(1,f)\n"); self.assertEqual(kinds(r),["assert_type_non_type"])
 def test_non_type_literal_bound(self):
  r=S(IMP+"T=5\nassert_type(1,T)\n"); self.assertEqual(kinds(r),["assert_type_non_type"])
 def test_dynamic_unknown_name(self):
  r=S(IMP+"assert_type(1,SomeType)\n"); self.assertEqual((r["verdict"],r["dynamic_skipped"],r["safe"]),("clean",1,0))
 def test_dynamic_starred(self):
  r=S(IMP+"assert_type(*args)\n"); self.assertEqual(r["dynamic_skipped"],1)
 def test_decorator(self):
  r=S(IMP+"@assert_type\ndef f(): pass\n"); self.assertEqual(kinds(r),["assert_type_as_decorator"])
 def test_annotation_param(self):
  r=S(IMP+"def f(x:assert_type): pass\n"); self.assertEqual(kinds(r),["assert_type_annotation"])
 def test_annotation_return(self):
  r=S(IMP+"def f()->assert_type: pass\n"); self.assertEqual(kinds(r),["assert_type_annotation"])
 def test_annotation_string(self):
  r=S(IMP+"def f(x:'assert_type'): pass\n"); self.assertEqual(kinds(r),["assert_type_annotation"])
 def test_subscript(self):
  r=S(IMP+"x=assert_type[int]\n"); self.assertEqual(kinds(r),["assert_type_subscript"])
 def test_base(self):
  r=S(IMP+"class C(assert_type): pass\n"); self.assertEqual(kinds(r),["assert_type_as_base"])
 def test_isinstance(self):
  r=S(IMP+"isinstance(1,assert_type)\n"); self.assertEqual(kinds(r),["assert_type_isinstance"])
 def test_bare(self):
  r=S(IMP+"print(assert_type)\n"); self.assertEqual(kinds(r),["bare_assert_type"])
 def test_foreign_outside_denominator(self):
  r=S("from other import assert_type\nassert_type(1,int)\n"); self.assertEqual((r["verdict"],r["denominator"],r["foreign_markers"]),("no_sites",0,1))
 def test_unimported_unknown(self):
  r=S("assert_type(1,int)\n"); self.assertEqual(r["verdict"],"unknown")
 def test_shadowed_unknown(self):
  r=S(IMP+"def assert_type(a,b): pass\nassert_type(1,int)\n"); self.assertEqual(r["verdict"],"unknown")
 def test_star_unknown(self):
  r=S("from typing import *\nassert_type(1,int)\n"); self.assertEqual(r["verdict"],"unknown")
 def test_conditional_unknown(self):
  r=S("if True:\n from typing import assert_type\nassert_type(1,int)\n"); self.assertEqual(r["verdict"],"unknown")
 def test_parse_unknown(self):
  r=S("def f(:\n"); self.assertEqual(r["verdict"],"unknown")
 def test_no_sites_never_clean(self):
  r=S("x=1\n"); self.assertEqual(r["verdict"],"no_sites")
 def test_bad_input(self):
  self.assertEqual(scan("x")["verdict"],"bad_input"); self.assertEqual(scan({"a.py":1})["verdict"],"bad_input")
 def test_no_sources(self): self.assertEqual(scan({})["verdict"],"no_sources")
 def test_identity_line_move_stable(self):
  a=S(IMP+"assert_type(1)\n")["violations"][0]["identity"]; b=S("\n\n"+IMP+"assert_type(1)\n")["violations"][0]["identity"]; self.assertEqual(a,b)
 def test_no_raw_source(self):
  r=S(IMP+"assert_type(secret_value)\n"); self.assertNotIn("secret_value",str(r["violations"]))
 def test_test_exempt_counted(self):
  r=scan({"tests/test_a.py":IMP+"assert_type(1)\n"}); self.assertEqual((r["test_exempt"],r["denominator"]),(1,0))
  r2=scan({"tests/test_a.py":IMP+"assert_type(1)\n"},include_tests=True); self.assertEqual(kinds(r2),["assert_type_arity"])
 def test_exclusions_counted_unused_named(self):
  r=scan({"a.py":IMP+"assert_type(1)\n","b.py":"x=1\n"},exclusions=["a.py","zzz/"])
  self.assertEqual((r["excluded"],r["unused_exclusions"]),(1,["zzz/"]))
 def test_denominator_safe(self):
  r=S(IMP+"assert_type(1,int)\nassert_type(1)\n"); self.assertEqual((r["denominator"],r["safe"]),(2,1))
 def test_ratchet_ok_regression_stale_unknown(self):
  r=S(IMP+"assert_type(1)\n"); ident=r["violations"][0]["identity"]
  self.assertEqual(check_ratchet(r,[ident])["verdict"],"ok")
  self.assertEqual(check_ratchet(r,[])["verdict"],"regression")
  self.assertEqual(check_ratchet(r,[ident,"old"])["stale_baseline"],["old"])
  self.assertEqual(check_ratchet(S("x=1\n"),[])["verdict"],"unknown")
  self.assertEqual(check_ratchet("x",[])["verdict"],"bad_input")
if __name__=="__main__": unittest.main()
