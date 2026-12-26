import unittest
from nomorals.agents.reveal_type_contract import scan, check_ratchet, KINDS
def S(src, **kw): return scan({"a.py": src}, **kw)
def kinds(r): return [v["kind"] for v in r["violations"]]
IMP="from typing import reveal_type\n"
class T(unittest.TestCase):
 def test_kinds(self): self.assertEqual(len(KINDS),7)
 def test_safe(self):
  r=S(IMP+"reveal_type(1)\n"); self.assertEqual((r["verdict"],r["safe"]),("clean",1))
 def test_safe_name(self):
  r=S(IMP+"x=1\nreveal_type(x)\n"); self.assertEqual(r["verdict"],"clean")
 def test_safe_none(self):
  r=S(IMP+"reveal_type(None)\n"); self.assertEqual(r["verdict"],"clean")
 def test_safe_attribute(self):
  r=S("import typing\ntyping.reveal_type(1)\n"); self.assertEqual(r["verdict"],"clean")
 def test_safe_alias(self):
  r=S("from typing import reveal_type as rt\nrt(1)\n"); self.assertEqual(r["verdict"],"clean")
 def test_safe_typing_extensions(self):
  r=S("from typing_extensions import reveal_type\nreveal_type(1)\n"); self.assertEqual(r["verdict"],"clean")
 def test_safe_local_alias(self):
  r=S(IMP+"rt=reveal_type\nrt(1)\n"); self.assertEqual(r["verdict"],"clean")
 def test_safe_nested(self):
  r=S(IMP+"reveal_type(reveal_type(1))\n"); self.assertEqual((r["verdict"],r["safe"]),("clean",2))
 def test_safe_in_function(self):
  r=S(IMP+"def f(x):\n reveal_type(x)\n"); self.assertEqual(r["verdict"],"clean")
 def test_arity_zero(self):
  r=S(IMP+"reveal_type()\n"); self.assertEqual(kinds(r),["reveal_type_arity"])
 def test_arity_two(self):
  r=S(IMP+"reveal_type(1,int)\n"); self.assertEqual(kinds(r),["reveal_type_arity"])
 def test_arity_three(self):
  r=S(IMP+"reveal_type(1,2,3)\n"); self.assertEqual(kinds(r),["reveal_type_arity"])
 def test_keyword_positional_only(self):
  r=S(IMP+"reveal_type(obj=1)\n"); self.assertEqual(kinds(r),["reveal_type_arity"])
 def test_keyword_extra(self):
  r=S(IMP+"reveal_type(1,extra=2)\n"); self.assertEqual(kinds(r),["reveal_type_arity"])
 def test_dynamic_starred(self):
  r=S(IMP+"reveal_type(*args)\n"); self.assertEqual((r["dynamic_skipped"],r["safe"]),(1,0))
 def test_dynamic_kwargs(self):
  r=S(IMP+"reveal_type(**kw)\n"); self.assertEqual(r["dynamic_skipped"],1)
 def test_decorator(self):
  r=S(IMP+"@reveal_type\ndef f(): pass\n"); self.assertEqual(kinds(r),["reveal_type_as_decorator"])
 def test_decorator_call(self):
  r=S(IMP+"@reveal_type(1)\ndef f(): pass\n"); self.assertEqual(kinds(r),["reveal_type_as_decorator"])
 def test_annotation_param(self):
  r=S(IMP+"def f(x:reveal_type): pass\n"); self.assertEqual(kinds(r),["reveal_type_annotation"])
 def test_annotation_return(self):
  r=S(IMP+"def f()->reveal_type: pass\n"); self.assertEqual(kinds(r),["reveal_type_annotation"])
 def test_annotation_var(self):
  r=S(IMP+"x: reveal_type = 1\n"); self.assertEqual(kinds(r),["reveal_type_annotation"])
 def test_annotation_string(self):
  r=S(IMP+"def f(x:'reveal_type'): pass\n"); self.assertEqual(kinds(r),["reveal_type_annotation"])
 def test_annotation_nested(self):
  r=S(IMP+"def f(x:list[reveal_type]): pass\n"); self.assertEqual(kinds(r),["reveal_type_annotation"])
 def test_subscript(self):
  r=S(IMP+"x=reveal_type[int]\n"); self.assertEqual(kinds(r),["reveal_type_subscript"])
 def test_base(self):
  r=S(IMP+"class C(reveal_type): pass\n"); self.assertEqual(kinds(r),["reveal_type_as_base"])
 def test_isinstance(self):
  r=S(IMP+"isinstance(1,reveal_type)\n"); self.assertEqual(kinds(r),["reveal_type_isinstance"])
 def test_issubclass_tuple(self):
  r=S(IMP+"issubclass(int,(str,reveal_type))\n"); self.assertEqual(kinds(r),["reveal_type_isinstance"])
 def test_bare(self):
  r=S(IMP+"print(reveal_type)\n"); self.assertEqual(kinds(r),["bare_reveal_type"])
 def test_bare_attribute(self):
  r=S("import typing\nprint(typing.reveal_type)\n"); self.assertEqual(kinds(r),["bare_reveal_type"])
 def test_foreign_outside_denominator(self):
  r=S("from other import reveal_type\nreveal_type(1)\n"); self.assertEqual((r["verdict"],r["denominator"],r["foreign_markers"]),("no_sites",0,1))
 def test_foreign_attribute(self):
  r=S("import other\nother.reveal_type(1)\n"); self.assertEqual((r["verdict"],r["foreign_markers"]),("no_sites",1))
 def test_unimported_unknown(self):
  r=S("reveal_type(1)\n"); self.assertEqual(r["verdict"],"unknown")
 def test_shadowed_unknown(self):
  r=S(IMP+"def reveal_type(a): pass\nreveal_type(1)\n"); self.assertEqual(r["verdict"],"unknown")
 def test_star_unknown(self):
  r=S("from typing import *\nreveal_type(1)\n"); self.assertEqual(r["verdict"],"unknown")
 def test_conditional_unknown(self):
  r=S("if True:\n from typing import reveal_type\nreveal_type(1)\n"); self.assertEqual(r["verdict"],"unknown")
 def test_parse_unknown(self):
  r=S("def f(:\n"); self.assertEqual(r["verdict"],"unknown")
 def test_no_sites_never_clean(self):
  r=S("x=1\n"); self.assertEqual(r["verdict"],"no_sites")
 def test_bad_input(self):
  self.assertEqual(scan("x")["verdict"],"bad_input"); self.assertEqual(scan({"a.py":1})["verdict"],"bad_input")
 def test_no_sources(self): self.assertEqual(scan({})["verdict"],"no_sources")
 def test_identity_line_move_stable(self):
  a=S(IMP+"reveal_type()\n")["violations"][0]["identity"]; b=S("\n\n"+IMP+"reveal_type()\n")["violations"][0]["identity"]; self.assertEqual(a,b)
 def test_no_raw_source(self):
  r=S(IMP+"print(reveal_type); reveal_type(secret_value,1)\n"); self.assertNotIn("secret_value",str(r["violations"]))
 def test_test_exempt_counted(self):
  r=scan({"tests/test_a.py":IMP+"reveal_type()\n"}); self.assertEqual((r["test_exempt"],r["denominator"]),(1,0))
  r2=scan({"tests/test_a.py":IMP+"reveal_type()\n"},include_tests=True); self.assertEqual(kinds(r2),["reveal_type_arity"])
 def test_exclusions_counted_unused_named(self):
  r=scan({"a.py":IMP+"reveal_type()\n","b.py":"x=1\n"},exclusions=["a.py","zzz/"])
  self.assertEqual((r["excluded"],r["unused_exclusions"]),(1,["zzz/"]))
 def test_denominator_safe(self):
  r=S(IMP+"reveal_type(1)\nreveal_type()\n"); self.assertEqual((r["denominator"],r["safe"]),(2,1))
 def test_ratchet_ok_regression_stale_unknown(self):
  r=S(IMP+"reveal_type()\n"); ident=r["violations"][0]["identity"]
  self.assertEqual(check_ratchet(r,[ident])["verdict"],"ok")
  self.assertEqual(check_ratchet(r,[])["verdict"],"regression")
  self.assertEqual(check_ratchet(r,[ident,"old"])["stale_baseline"],["old"])
  self.assertEqual(check_ratchet(S("x=1\n"),[])["verdict"],"unknown")
  self.assertEqual(check_ratchet("x",[])["verdict"],"bad_input")
if __name__=="__main__": unittest.main()
