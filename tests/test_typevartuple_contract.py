import unittest
from nomorals.agents.typevartuple_contract import scan, check_ratchet, KINDS
def S(src, **kw): return scan({"a.py": src}, **kw)
def kinds(r): return [v["kind"] for v in r["violations"]]
IMP="from typing import TypeVarTuple\n"
class T(unittest.TestCase):
 def test_kinds(self): self.assertEqual(len(KINDS),7)
 def test_safe(self):
  r=S(IMP+"Ts=TypeVarTuple('Ts')\n"); self.assertEqual((r["verdict"],r["safe"]),("clean",1))
 def test_safe_name_kw(self): self.assertEqual(S(IMP+"TypeVarTuple(name='Ts')\n")["verdict"],"clean")
 def test_shape_bound_kw(self): self.assertEqual(kinds(S(IMP+"TypeVarTuple('Ts',bound=int)\n")),["typevartuple_shape"])
 def test_shape_covariant_kw(self): self.assertEqual(kinds(S(IMP+"TypeVarTuple('Ts',covariant=True)\n")),["typevartuple_shape"])
 def test_shape_default_kw(self): self.assertEqual(kinds(S(IMP+"TypeVarTuple('Ts',default=int)\n")),["typevartuple_shape"])
 def test_safe_literal_bound_name(self): self.assertEqual(S(IMP+"n='Ts'\nTypeVarTuple(n)\n")["verdict"],"clean")
 def test_safe_attribute(self): self.assertEqual(S("import typing\ntyping.TypeVarTuple('Ts')\n")["verdict"],"clean")
 def test_safe_alias(self): self.assertEqual(S("from typing import TypeVarTuple as TVT\nTVT('Ts')\n")["verdict"],"clean")
 def test_safe_typing_extensions(self): self.assertEqual(S("from typing_extensions import TypeVarTuple\nTypeVarTuple('Ts')\n")["verdict"],"clean")
 def test_safe_local_alias(self): self.assertEqual(S(IMP+"TVT=TypeVarTuple\nTVT('Ts')\n")["verdict"],"clean")
 def test_safe_in_function(self): self.assertEqual(S(IMP+"def f():\n return TypeVarTuple('Ts')\n")["verdict"],"clean")
 def test_shape_zero(self): self.assertEqual(kinds(S(IMP+"TypeVarTuple()\n")),["typevartuple_shape"])
 def test_shape_two_pos(self): self.assertEqual(kinds(S(IMP+"TypeVarTuple('Ts',1)\n")),["typevartuple_shape"])
 def test_shape_name_int(self): self.assertEqual(kinds(S(IMP+"TypeVarTuple(1)\n")),["typevartuple_shape"])
 def test_shape_name_none(self): self.assertEqual(kinds(S(IMP+"TypeVarTuple(None)\n")),["typevartuple_shape"])
 def test_shape_name_list(self): self.assertEqual(kinds(S(IMP+"TypeVarTuple(['Ts'])\n")),["typevartuple_shape"])
 def test_shape_name_literal_bound_int(self): self.assertEqual(kinds(S(IMP+"n=1\nTypeVarTuple(n)\n")),["typevartuple_shape"])
 def test_shape_dup_name(self): self.assertEqual(kinds(S(IMP+"TypeVarTuple('Ts',name='Us')\n")),["typevartuple_shape"])
 def test_shape_unknown_kw(self): self.assertEqual(kinds(S(IMP+"TypeVarTuple('Ts',default=int)\n")),["typevartuple_shape"])
 def test_shape_name_kw_int(self): self.assertEqual(kinds(S(IMP+"TypeVarTuple(name=1)\n")),["typevartuple_shape"])
 def test_dynamic_name(self):
  r=S(IMP+"TypeVarTuple(n)\n"); self.assertEqual((r["dynamic_skipped"],r["safe"]),(1,0))
 def test_dynamic_starred(self): self.assertEqual(S(IMP+"TypeVarTuple(*a)\n")["dynamic_skipped"],1)
 def test_dynamic_kwargs(self): self.assertEqual(S(IMP+"TypeVarTuple(**kw)\n")["dynamic_skipped"],1)
 def test_decorator(self): self.assertEqual(kinds(S(IMP+"@TypeVarTuple\ndef f(): pass\n")),["typevartuple_as_decorator"])
 def test_decorator_call(self): self.assertEqual(kinds(S(IMP+"@TypeVarTuple('Ts')\ndef f(): pass\n")),["typevartuple_as_decorator"])
 def test_annotation_param(self): self.assertEqual(kinds(S(IMP+"def f(x:TypeVarTuple): pass\n")),["typevartuple_annotation"])
 def test_annotation_return(self): self.assertEqual(kinds(S(IMP+"def f()->TypeVarTuple: pass\n")),["typevartuple_annotation"])
 def test_annotation_var(self): self.assertEqual(kinds(S(IMP+"x: TypeVarTuple = 1\n")),["typevartuple_annotation"])
 def test_annotation_string(self): self.assertEqual(kinds(S(IMP+"def f(x:'TypeVarTuple'): pass\n")),["typevartuple_annotation"])
 def test_annotation_nested(self): self.assertEqual(kinds(S(IMP+"def f(x:list[TypeVarTuple]): pass\n")),["typevartuple_annotation"])
 def test_subscript(self): self.assertEqual(kinds(S(IMP+"x=TypeVarTuple[int]\n")),["typevartuple_subscript"])
 def test_base(self): self.assertEqual(kinds(S(IMP+"class C(TypeVarTuple): pass\n")),["typevartuple_as_base"])
 def test_isinstance(self): self.assertEqual(kinds(S(IMP+"isinstance(1,TypeVarTuple)\n")),["typevartuple_isinstance"])
 def test_issubclass_tuple(self): self.assertEqual(kinds(S(IMP+"issubclass(int,(str,TypeVarTuple))\n")),["typevartuple_isinstance"])
 def test_bare(self): self.assertEqual(kinds(S(IMP+"print(TypeVarTuple)\n")),["bare_typevartuple"])
 def test_bare_attribute(self): self.assertEqual(kinds(S("import typing\nprint(typing.TypeVarTuple)\n")),["bare_typevartuple"])
 def test_foreign(self):
  r=S("from other import TypeVarTuple\nTypeVarTuple('Ts')\n"); self.assertEqual((r["verdict"],r["denominator"],r["foreign_markers"]),("no_sites",0,1))
 def test_foreign_attribute(self):
  r=S("import other\nother.TypeVarTuple('Ts')\n"); self.assertEqual((r["verdict"],r["foreign_markers"]),("no_sites",1))
 def test_unimported_unknown(self): self.assertEqual(S("TypeVarTuple('Ts')\n")["verdict"],"unknown")
 def test_shadowed_unknown(self): self.assertEqual(S(IMP+"def TypeVarTuple(a): pass\nTypeVarTuple('Ts')\n")["verdict"],"unknown")
 def test_star_unknown(self): self.assertEqual(S("from typing import *\nTypeVarTuple('Ts')\n")["verdict"],"unknown")
 def test_conditional_unknown(self): self.assertEqual(S("if True:\n from typing import TypeVarTuple\nTypeVarTuple('Ts')\n")["verdict"],"unknown")
 def test_parse_unknown(self): self.assertEqual(S("def f(:\n")["verdict"],"unknown")
 def test_no_sites(self): self.assertEqual(S("x=1\n")["verdict"],"no_sites")
 def test_bad_input(self):
  self.assertEqual(scan("x")["verdict"],"bad_input"); self.assertEqual(scan({"a.py":1})["verdict"],"bad_input")
 def test_no_sources(self): self.assertEqual(scan({})["verdict"],"no_sources")
 def test_identity_stable(self):
  a=S(IMP+"TypeVarTuple()\n")["violations"][0]["identity"]; b=S("\n\n"+IMP+"TypeVarTuple()\n")["violations"][0]["identity"]; self.assertEqual(a,b)
 def test_no_raw_source(self):
  r=S(IMP+"print(TypeVarTuple); TypeVarTuple(secret_value,1)\n"); self.assertNotIn("secret_value",str(r["violations"]))
 def test_test_exempt(self):
  r=scan({"tests/test_a.py":IMP+"TypeVarTuple()\n"}); self.assertEqual((r["test_exempt"],r["denominator"]),(1,0))
  self.assertEqual(kinds(scan({"tests/test_a.py":IMP+"TypeVarTuple()\n"},include_tests=True)),["typevartuple_shape"])
 def test_exclusions(self):
  r=scan({"a.py":IMP+"TypeVarTuple()\n","b.py":"x=1\n"},exclusions=["a.py","zzz/"])
  self.assertEqual((r["excluded"],r["unused_exclusions"]),(1,["zzz/"]))
 def test_denominator(self):
  r=S(IMP+"TypeVarTuple('Ts')\nTypeVarTuple()\n"); self.assertEqual((r["denominator"],r["safe"]),(2,1))
 def test_ratchet(self):
  r=S(IMP+"TypeVarTuple()\n"); ident=r["violations"][0]["identity"]
  self.assertEqual(check_ratchet(r,[ident])["verdict"],"ok")
  self.assertEqual(check_ratchet(r,[])["verdict"],"regression")
  self.assertEqual(check_ratchet(r,[ident,"old"])["stale_baseline"],["old"])
  self.assertEqual(check_ratchet(S("x=1\n"),[])["verdict"],"unknown")
  self.assertEqual(check_ratchet("x",[])["verdict"],"bad_input")
if __name__=="__main__": unittest.main()
