import unittest
from nomorals.agents.typeis_contract import scan, check_ratchet, KINDS
def S(src, **kw): return scan({"a.py": src}, **kw)
def kinds(r): return [v["kind"] for v in r["violations"]]
IMP="from typing import TypeIs\n"
GOOD="def f(x) -> TypeIs[int]: pass\n"
class T(unittest.TestCase):
 def test_kinds(self): self.assertEqual(len(KINDS),8)
 def test_safe(self):
  r=S(IMP+GOOD); self.assertEqual((r["verdict"],r["safe"]),("clean",1))
 def test_safe_async(self): self.assertEqual(S(IMP+"async def f(x) -> TypeIs[str]: pass\n")["verdict"],"clean")
 def test_safe_none(self): self.assertEqual(S(IMP+"def f(x) -> TypeIs[None]: pass\n")["verdict"],"clean")
 def test_safe_string_arg(self): self.assertEqual(S(IMP+"def f(x) -> TypeIs['int']: pass\n")["verdict"],"clean")
 def test_safe_union(self): self.assertEqual(S(IMP+"def f(x) -> TypeIs[int|str]: pass\n")["verdict"],"clean")
 def test_safe_generic(self): self.assertEqual(S(IMP+"def f(x) -> TypeIs[list[int]]: pass\n")["verdict"],"clean")
 def test_safe_class(self): self.assertEqual(S(IMP+"class C: pass\ndef f(x) -> TypeIs[C]: pass\n")["verdict"],"clean")
 def test_safe_attribute(self): self.assertEqual(S("import typing\ndef f(x) -> typing.TypeIs[int]: pass\n")["verdict"],"clean")
 def test_safe_alias(self): self.assertEqual(S("from typing import TypeIs as TG\ndef f(x) -> TG[int]: pass\n")["verdict"],"clean")
 def test_safe_typing_extensions(self): self.assertEqual(S("from typing_extensions import TypeIs\ndef f(x) -> TypeIs[int]: pass\n")["verdict"],"clean")
 def test_safe_local_alias(self): self.assertEqual(S(IMP+"TG=TypeIs\ndef f(x) -> TG[int]: pass\n")["verdict"],"clean")
 def test_safe_string_annotation(self): self.assertEqual(S(IMP+"def f(x) -> 'TypeIs[int]': pass\n")["verdict"],"clean")
 def test_safe_method(self): self.assertEqual(S(IMP+"class C:\n def m(self,x) -> TypeIs[int]: pass\n")["verdict"],"clean")
 def test_call(self): self.assertEqual(kinds(S(IMP+"TypeIs()\n")),["typeis_call"])
 def test_call_arg(self): self.assertEqual(kinds(S(IMP+"TypeIs(int)\n")),["typeis_call"])
 def test_shape_two(self): self.assertEqual(kinds(S(IMP+"def f(x) -> TypeIs[int,str]: pass\n")),["typeis_shape"])
 def test_shape_empty_tuple(self): self.assertEqual(kinds(S(IMP+"def f(x) -> TypeIs[()]: pass\n")),["typeis_shape"])
 def test_shape_literal(self): self.assertEqual(kinds(S(IMP+"def f(x) -> TypeIs[5]: pass\n")),["typeis_shape"])
 def test_shape_list(self): self.assertEqual(kinds(S(IMP+"def f(x) -> TypeIs[[int]]: pass\n")),["typeis_shape"])
 def test_shape_lambda(self): self.assertEqual(kinds(S(IMP+"def f(x) -> TypeIs[lambda:1]: pass\n")),["typeis_shape"])
 def test_shape_literal_bound(self): self.assertEqual(kinds(S(IMP+"q=5\ndef f(x) -> TypeIs[q]: pass\n")),["typeis_shape"])
 def test_shape_function(self): self.assertEqual(kinds(S(IMP+"def g(): pass\ndef f(x) -> TypeIs[g]: pass\n")),["typeis_shape"])
 def test_shape_operator(self): self.assertEqual(kinds(S(IMP+"def f(x) -> TypeIs[int+str]: pass\n")),["typeis_shape"])
 def test_misplaced_param(self): self.assertEqual(kinds(S(IMP+"def f(x: TypeIs[int]): pass\n")),["typeis_misplaced"])
 def test_misplaced_var(self): self.assertEqual(kinds(S(IMP+"x: TypeIs[int]\n")),["typeis_misplaced"])
 def test_misplaced_assign(self): self.assertEqual(kinds(S(IMP+"X=TypeIs[int]\n")),["typeis_misplaced"])
 def test_misplaced_nested_return(self): self.assertEqual(kinds(S(IMP+"def f(x) -> list[TypeIs[int]]: pass\n")),["typeis_misplaced"])
 def test_misplaced_and_shape(self): self.assertEqual(kinds(S(IMP+"X=TypeIs[int,str]\n")),["typeis_misplaced","typeis_shape"])
 def test_dynamic_starred(self): self.assertEqual(S(IMP+"def f(x) -> TypeIs[*a]: pass\n")["dynamic_skipped"],1)
 def test_decorator(self): self.assertEqual(kinds(S(IMP+"@TypeIs\ndef f(): pass\n")),["typeis_as_decorator"])
 def test_decorator_call(self): self.assertEqual(kinds(S(IMP+"@TypeIs()\ndef f(): pass\n")),["typeis_as_decorator"])
 def test_annotation_param(self): self.assertEqual(kinds(S(IMP+"def f(x:TypeIs): pass\n")),["typeis_annotation"])
 def test_annotation_return_bare(self): self.assertEqual(kinds(S(IMP+"def f()->TypeIs: pass\n")),["typeis_annotation"])
 def test_annotation_var(self): self.assertEqual(kinds(S(IMP+"x: TypeIs = 1\n")),["typeis_annotation"])
 def test_annotation_string(self): self.assertEqual(kinds(S(IMP+"def f(x:'TypeIs'): pass\n")),["typeis_annotation"])
 def test_annotation_call(self): self.assertEqual(kinds(S(IMP+"def f(x:TypeIs()): pass\n")),["typeis_annotation"])
 def test_base(self): self.assertEqual(kinds(S(IMP+"class C(TypeIs): pass\n")),["typeis_as_base"])
 def test_base_subscript(self): self.assertEqual(kinds(S(IMP+"class C(TypeIs[int]): pass\n")),["typeis_as_base"])
 def test_isinstance(self): self.assertEqual(kinds(S(IMP+"isinstance(1,TypeIs)\n")),["typeis_isinstance"])
 def test_issubclass_tuple(self): self.assertEqual(kinds(S(IMP+"issubclass(int,(str,TypeIs))\n")),["typeis_isinstance"])
 def test_bare(self): self.assertEqual(kinds(S(IMP+"print(TypeIs)\n")),["bare_typeis"])
 def test_bare_attribute(self): self.assertEqual(kinds(S("import typing\nprint(typing.TypeIs)\n")),["bare_typeis"])
 def test_foreign(self):
  r=S("from other import TypeIs\nTypeIs()\n"); self.assertEqual((r["verdict"],r["denominator"],r["foreign_markers"]),("no_sites",0,1))
 def test_foreign_attribute(self):
  r=S("import other\nother.TypeIs()\n"); self.assertEqual((r["verdict"],r["foreign_markers"]),("no_sites",1))
 def test_unimported_unknown(self): self.assertEqual(S("TypeIs()\n")["verdict"],"unknown")
 def test_shadowed_unknown(self): self.assertEqual(S(IMP+"def TypeIs(): pass\nTypeIs()\n")["verdict"],"unknown")
 def test_star_unknown(self): self.assertEqual(S("from typing import *\nTypeIs()\n")["verdict"],"unknown")
 def test_conditional_unknown(self): self.assertEqual(S("if True:\n from typing import TypeIs\nTypeIs()\n")["verdict"],"unknown")
 def test_parse_unknown(self): self.assertEqual(S("def f(:\n")["verdict"],"unknown")
 def test_no_sites(self): self.assertEqual(S("x=1\n")["verdict"],"no_sites")
 def test_bad_input(self):
  self.assertEqual(scan("x")["verdict"],"bad_input"); self.assertEqual(scan({"a.py":1})["verdict"],"bad_input")
 def test_no_sources(self): self.assertEqual(scan({})["verdict"],"no_sources")
 def test_identity_stable(self):
  a=S(IMP+"TypeIs()\n")["violations"][0]["identity"]; b=S("\n\n"+IMP+"TypeIs()\n")["violations"][0]["identity"]; self.assertEqual(a,b)
 def test_no_raw_source(self):
  r=S(IMP+"print(TypeIs); TypeIs(secret_value)\n"); self.assertNotIn("secret_value",str(r["violations"]))
 def test_test_exempt(self):
  r=scan({"tests/test_a.py":IMP+"TypeIs()\n"}); self.assertEqual((r["test_exempt"],r["denominator"]),(1,0))
  self.assertEqual(kinds(scan({"tests/test_a.py":IMP+"TypeIs()\n"},include_tests=True)),["typeis_call"])
 def test_exclusions(self):
  r=scan({"a.py":IMP+"TypeIs()\n","b.py":"x=1\n"},exclusions=["a.py","zzz/"])
  self.assertEqual((r["excluded"],r["unused_exclusions"]),(1,["zzz/"]))
 def test_denominator(self):
  r=S(IMP+GOOD+"TypeIs()\n"); self.assertEqual((r["denominator"],r["safe"]),(2,1))
 def test_ratchet(self):
  r=S(IMP+"TypeIs()\n"); ident=r["violations"][0]["identity"]
  self.assertEqual(check_ratchet(r,[ident])["verdict"],"ok")
  self.assertEqual(check_ratchet(r,[])["verdict"],"regression")
  self.assertEqual(check_ratchet(r,[ident,"old"])["stale_baseline"],["old"])
  self.assertEqual(check_ratchet(S("x=1\n"),[])["verdict"],"unknown")
  self.assertEqual(check_ratchet("x",[])["verdict"],"bad_input")
if __name__=="__main__": unittest.main()
