import unittest
from nomorals.agents.paramspec_contract import scan, check_ratchet, KINDS
def S(src, **kw): return scan({"a.py": src}, **kw)
def kinds(r): return [v["kind"] for v in r["violations"]]
IMP="from typing import ParamSpec\n"
class T(unittest.TestCase):
 def test_kinds(self): self.assertEqual(len(KINDS),6); self.assertNotIn("paramspec_shape",KINDS)
 # Construction shape is W103's verdict: delegated, never judged here.
 def test_construction_delegated(self):
  r=S(IMP+"P=ParamSpec('P')\n"); self.assertEqual((r["verdict"],r["construction_sites"],r["safe"]),("clean",1,0))
 def test_construction_empty_name_delegated(self): self.assertEqual(kinds(S(IMP+"P=ParamSpec('')\n")),[])
 def test_construction_name_mismatch_delegated(self): self.assertEqual(kinds(S(IMP+"P=ParamSpec('Q')\n")),[])
 def test_construction_in_function_delegated(self): self.assertEqual(S(IMP+"def f():\n return ParamSpec('P')\n")["verdict"],"clean")
 def test_construction_redefinition_delegated(self): self.assertEqual(S(IMP+"P=ParamSpec('P')\nP=ParamSpec('P')\n")["construction_sites"],2)
 def test_construction_bivariance_delegated(self): self.assertEqual(kinds(S(IMP+"ParamSpec('P',covariant=1,contravariant=1)\n")),[])
 def test_construction_infer_variance_delegated(self): self.assertEqual(kinds(S(IMP+"ParamSpec('P',infer_variance=True)\n")),[])
 def test_construction_default_delegated(self): self.assertEqual(kinds(S("from typing_extensions import ParamSpec\nParamSpec('P',default=[int,int])\n")),[])
 def test_construction_zero_args_delegated(self): self.assertEqual(kinds(S(IMP+"ParamSpec()\n")),[])
 def test_construction_starred_delegated(self): self.assertEqual(S(IMP+"ParamSpec(*a,**kw)\n")["construction_sites"],1)
 def test_construction_attribute_delegated(self): self.assertEqual(S("import typing\ntyping.ParamSpec('P')\n")["construction_sites"],1)
 def test_construction_alias_delegated(self): self.assertEqual(S("from typing import ParamSpec as PS\nPS('P')\n")["construction_sites"],1)
 def test_nested_marker_in_construction_judged(self): self.assertEqual(kinds(S(IMP+"ParamSpec(ParamSpec)\n")),["bare_paramspec"])
 def test_alias_assignment_safe(self):
  r=S(IMP+"PS=ParamSpec\n"); self.assertEqual((r["verdict"],r["safe"],r["denominator"]),("clean",1,1))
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
 def test_bad_input_exclusions_garbage(self):
  for ex in (5,None,"a.py",[1],{"a.py":1}):
   self.assertEqual(S(IMP+"ParamSpec('P')\n",exclusions=ex)["verdict"],"bad_input",ex)
 def test_bad_input_include_tests_garbage(self): self.assertEqual(S("x=1\n",include_tests="yes")["verdict"],"bad_input")
 def test_no_sources(self): self.assertEqual(scan({})["verdict"],"no_sources")
 def test_identity_stable(self):
  a=S(IMP+"print(ParamSpec)\n")["violations"][0]["identity"]; b=S("\n\n"+IMP+"print(ParamSpec)\n")["violations"][0]["identity"]; self.assertEqual(a,b)
 def test_no_raw_source(self):
  r=S(IMP+"print(ParamSpec); ParamSpec(secret_value,1)\n"); self.assertNotIn("secret_value",str(r["violations"]))
 def test_test_exempt(self):
  r=scan({"tests/test_a.py":IMP+"print(ParamSpec)\n"}); self.assertEqual((r["test_exempt"],r["denominator"]),(1,0))
  self.assertEqual(kinds(scan({"tests/test_a.py":IMP+"print(ParamSpec)\n"},include_tests=True)),["bare_paramspec"])
 def test_exclusions(self):
  r=scan({"a.py":IMP+"print(ParamSpec)\n","b.py":"x=1\n"},exclusions=["a.py","zzz/"])
  self.assertEqual((r["excluded"],r["unused_exclusions"]),(1,["zzz/"]))
 def test_denominator(self):
  r=S(IMP+"PS=ParamSpec\nprint(ParamSpec)\n"); self.assertEqual((r["denominator"],r["safe"]),(2,1))
 def test_ratchet(self):
  r=S(IMP+"print(ParamSpec)\n"); ident=r["violations"][0]["identity"]
  self.assertEqual(check_ratchet(r,[ident])["verdict"],"ok")
  self.assertEqual(check_ratchet(r,[])["verdict"],"regression")
  self.assertEqual(check_ratchet(r,[ident,"old"])["stale_baseline"],["old"])
  self.assertEqual(check_ratchet(S("x=1\n"),[])["verdict"],"unknown")
  self.assertEqual(check_ratchet("x",[])["verdict"],"bad_input")
 def test_ratchet_garbage_baseline(self):
  r=S(IMP+"print(ParamSpec)\n")
  for base in (5,None,"x",[1]):
   self.assertEqual(check_ratchet(r,base)["verdict"],"bad_input",base)
 def test_ratchet_malformed_violations(self):
  for v in ([5],[{}],[{"identity":1}],"x",None):
   self.assertEqual(check_ratchet({"verdict":"violations","violations":v},[])["verdict"],"bad_input",v)
if __name__=="__main__": unittest.main()
