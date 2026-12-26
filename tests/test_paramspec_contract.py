import unittest
from nomorals.agents.paramspec_contract import scan, check_ratchet, KINDS
def S(src, **kw): return scan({"a.py": src}, **kw)
def kinds(r): return [v["kind"] for v in r["violations"]]
IMP="from typing import ParamSpec\n"
class T(unittest.TestCase):
 def test_kinds(self): self.assertEqual(len(KINDS),7)
 def test_safe(self):
  r=S(IMP+"P=ParamSpec('P')\n"); self.assertEqual((r["verdict"],r["safe"]),("clean",1))
 def test_safe_name_kw(self): self.assertEqual(S(IMP+"ParamSpec(name='P')\n")["verdict"],"clean")
 def test_safe_bound(self): self.assertEqual(S(IMP+"ParamSpec('P',bound=int)\n")["verdict"],"clean")
 def test_safe_covariant(self): self.assertEqual(S(IMP+"ParamSpec('P',covariant=True)\n")["verdict"],"clean")
 def test_safe_contravariant(self): self.assertEqual(S(IMP+"ParamSpec('P',contravariant=True)\n")["verdict"],"clean")
 def test_safe_literal_bound_name(self): self.assertEqual(S(IMP+"n='P'\nParamSpec(n)\n")["verdict"],"clean")
 def test_safe_attribute(self): self.assertEqual(S("import typing\ntyping.ParamSpec('P')\n")["verdict"],"clean")
 def test_safe_alias(self): self.assertEqual(S("from typing import ParamSpec as PS\nPS('P')\n")["verdict"],"clean")
 def test_safe_typing_extensions(self): self.assertEqual(S("from typing_extensions import ParamSpec\nParamSpec('P')\n")["verdict"],"clean")
 def test_safe_local_alias(self): self.assertEqual(S(IMP+"PS=ParamSpec\nPS('P')\n")["verdict"],"clean")
 def test_safe_in_function(self): self.assertEqual(S(IMP+"def f():\n return ParamSpec('P')\n")["verdict"],"clean")
 def test_shape_zero(self): self.assertEqual(kinds(S(IMP+"ParamSpec()\n")),["paramspec_shape"])
 def test_shape_two_pos(self): self.assertEqual(kinds(S(IMP+"ParamSpec('P',1)\n")),["paramspec_shape"])
 def test_shape_name_int(self): self.assertEqual(kinds(S(IMP+"ParamSpec(1)\n")),["paramspec_shape"])
 def test_shape_name_none(self): self.assertEqual(kinds(S(IMP+"ParamSpec(None)\n")),["paramspec_shape"])
 def test_shape_name_list(self): self.assertEqual(kinds(S(IMP+"ParamSpec(['P'])\n")),["paramspec_shape"])
 def test_shape_name_literal_bound_int(self): self.assertEqual(kinds(S(IMP+"n=1\nParamSpec(n)\n")),["paramspec_shape"])
 def test_shape_dup_name(self): self.assertEqual(kinds(S(IMP+"ParamSpec('P',name='Q')\n")),["paramspec_shape"])
 def test_shape_unknown_kw(self): self.assertEqual(kinds(S(IMP+"ParamSpec('P',default=int)\n")),["paramspec_shape"])
 def test_shape_bivariant(self): self.assertEqual(kinds(S(IMP+"ParamSpec('P',covariant=True,contravariant=True)\n")),["paramspec_shape"])
 def test_dynamic_name(self):
  r=S(IMP+"ParamSpec(n)\n"); self.assertEqual((r["dynamic_skipped"],r["safe"]),(1,0))
 def test_dynamic_starred(self): self.assertEqual(S(IMP+"ParamSpec(*a)\n")["dynamic_skipped"],1)
 def test_dynamic_kwargs(self): self.assertEqual(S(IMP+"ParamSpec(**kw)\n")["dynamic_skipped"],1)
 def test_decorator(self): self.assertEqual(kinds(S(IMP+"@ParamSpec\ndef f(): pass\n")),["paramspec_as_decorator"])
 def test_decorator_call(self): self.assertEqual(kinds(S(IMP+"@ParamSpec('P')\ndef f(): pass\n")),["paramspec_as_decorator"])
 def test_annotation_param(self): self.assertEqual(kinds(S(IMP+"def f(x:ParamSpec): pass\n")),["paramspec_annotation"])
 def test_annotation_return(self): self.assertEqual(kinds(S(IMP+"def f()->ParamSpec: pass\n")),["paramspec_annotation"])
 def test_annotation_var(self): self.assertEqual(kinds(S(IMP+"x: ParamSpec = 1\n")),["paramspec_annotation"])
 def test_annotation_string(self): self.assertEqual(kinds(S(IMP+"def f(x:'ParamSpec'): pass\n")),["paramspec_annotation"])
 def test_annotation_nested(self): self.assertEqual(kinds(S(IMP+"def f(x:list[ParamSpec]): pass\n")),["paramspec_annotation"])
 def test_subscript(self): self.assertEqual(kinds(S(IMP+"x=ParamSpec[int]\n")),["paramspec_subscript"])
 def test_base(self): self.assertEqual(kinds(S(IMP+"class C(ParamSpec): pass\n")),["paramspec_as_base"])
 def test_isinstance(self): self.assertEqual(kinds(S(IMP+"isinstance(1,ParamSpec)\n")),["paramspec_isinstance"])
 def test_issubclass_tuple(self): self.assertEqual(kinds(S(IMP+"issubclass(int,(str,ParamSpec))\n")),["paramspec_isinstance"])
 def test_bare(self): self.assertEqual(kinds(S(IMP+"print(ParamSpec)\n")),["bare_paramspec"])
 def test_bare_attribute(self): self.assertEqual(kinds(S("import typing\nprint(typing.ParamSpec)\n")),["bare_paramspec"])
 def test_foreign(self):
  r=S("from other import ParamSpec\nParamSpec('P')\n"); self.assertEqual((r["verdict"],r["denominator"],r["foreign_markers"]),("no_sites",0,1))
 def test_foreign_attribute(self):
  r=S("import other\nother.ParamSpec('P')\n"); self.assertEqual((r["verdict"],r["foreign_markers"]),("no_sites",1))
 def test_unimported_unknown(self): self.assertEqual(S("ParamSpec('P')\n")["verdict"],"unknown")
 def test_shadowed_unknown(self): self.assertEqual(S(IMP+"def ParamSpec(a): pass\nParamSpec('P')\n")["verdict"],"unknown")
 def test_star_unknown(self): self.assertEqual(S("from typing import *\nParamSpec('P')\n")["verdict"],"unknown")
 def test_conditional_unknown(self): self.assertEqual(S("if True:\n from typing import ParamSpec\nParamSpec('P')\n")["verdict"],"unknown")
 def test_parse_unknown(self): self.assertEqual(S("def f(:\n")["verdict"],"unknown")
 def test_no_sites(self): self.assertEqual(S("x=1\n")["verdict"],"no_sites")
 def test_bad_input(self):
  self.assertEqual(scan("x")["verdict"],"bad_input"); self.assertEqual(scan({"a.py":1})["verdict"],"bad_input")
 def test_no_sources(self): self.assertEqual(scan({})["verdict"],"no_sources")
 def test_identity_stable(self):
  a=S(IMP+"ParamSpec()\n")["violations"][0]["identity"]; b=S("\n\n"+IMP+"ParamSpec()\n")["violations"][0]["identity"]; self.assertEqual(a,b)
 def test_no_raw_source(self):
  r=S(IMP+"print(ParamSpec); ParamSpec(secret_value,1)\n"); self.assertNotIn("secret_value",str(r["violations"]))
 def test_test_exempt(self):
  r=scan({"tests/test_a.py":IMP+"ParamSpec()\n"}); self.assertEqual((r["test_exempt"],r["denominator"]),(1,0))
  self.assertEqual(kinds(scan({"tests/test_a.py":IMP+"ParamSpec()\n"},include_tests=True)),["paramspec_shape"])
 def test_exclusions(self):
  r=scan({"a.py":IMP+"ParamSpec()\n","b.py":"x=1\n"},exclusions=["a.py","zzz/"])
  self.assertEqual((r["excluded"],r["unused_exclusions"]),(1,["zzz/"]))
 def test_denominator(self):
  r=S(IMP+"ParamSpec('P')\nParamSpec()\n"); self.assertEqual((r["denominator"],r["safe"]),(2,1))
 def test_ratchet(self):
  r=S(IMP+"ParamSpec()\n"); ident=r["violations"][0]["identity"]
  self.assertEqual(check_ratchet(r,[ident])["verdict"],"ok")
  self.assertEqual(check_ratchet(r,[])["verdict"],"regression")
  self.assertEqual(check_ratchet(r,[ident,"old"])["stale_baseline"],["old"])
  self.assertEqual(check_ratchet(S("x=1\n"),[])["verdict"],"unknown")
  self.assertEqual(check_ratchet("x",[])["verdict"],"bad_input")
if __name__=="__main__": unittest.main()
