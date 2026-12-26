import unittest
from nomorals.agents.typeguard_contract import scan, check_ratchet, KINDS
def S(src, **kw): return scan({"a.py": src}, **kw)
def kinds(r): return [v["kind"] for v in r["violations"]]
IMP="from typing import TypeGuard\n"
GOOD="def f(x) -> TypeGuard[int]: pass\n"
class T(unittest.TestCase):
 def test_kinds(self): self.assertEqual(len(KINDS),8)
 def test_safe(self):
  r=S(IMP+GOOD); self.assertEqual((r["verdict"],r["safe"]),("clean",1))
 def test_safe_async(self): self.assertEqual(S(IMP+"async def f(x) -> TypeGuard[str]: pass\n")["verdict"],"clean")
 def test_safe_none(self): self.assertEqual(S(IMP+"def f(x) -> TypeGuard[None]: pass\n")["verdict"],"clean")
 def test_safe_string_arg(self): self.assertEqual(S(IMP+"def f(x) -> TypeGuard['int']: pass\n")["verdict"],"clean")
 def test_safe_union(self): self.assertEqual(S(IMP+"def f(x) -> TypeGuard[int|str]: pass\n")["verdict"],"clean")
 def test_safe_generic(self): self.assertEqual(S(IMP+"def f(x) -> TypeGuard[list[int]]: pass\n")["verdict"],"clean")
 def test_safe_class(self): self.assertEqual(S(IMP+"class C: pass\ndef f(x) -> TypeGuard[C]: pass\n")["verdict"],"clean")
 def test_safe_attribute(self): self.assertEqual(S("import typing\ndef f(x) -> typing.TypeGuard[int]: pass\n")["verdict"],"clean")
 def test_safe_alias(self): self.assertEqual(S("from typing import TypeGuard as TG\ndef f(x) -> TG[int]: pass\n")["verdict"],"clean")
 def test_safe_typing_extensions(self): self.assertEqual(S("from typing_extensions import TypeGuard\ndef f(x) -> TypeGuard[int]: pass\n")["verdict"],"clean")
 def test_safe_local_alias(self): self.assertEqual(S(IMP+"TG=TypeGuard\ndef f(x) -> TG[int]: pass\n")["verdict"],"clean")
 def test_safe_string_annotation(self): self.assertEqual(S(IMP+"def f(x) -> 'TypeGuard[int]': pass\n")["verdict"],"clean")
 def test_safe_method(self): self.assertEqual(S(IMP+"class C:\n def m(self,x) -> TypeGuard[int]: pass\n")["verdict"],"clean")
 def test_call(self): self.assertEqual(kinds(S(IMP+"TypeGuard()\n")),["typeguard_call"])
 def test_call_arg(self): self.assertEqual(kinds(S(IMP+"TypeGuard(int)\n")),["typeguard_call"])
 def test_shape_two(self): self.assertEqual(kinds(S(IMP+"def f(x) -> TypeGuard[int,str]: pass\n")),["typeguard_shape"])
 def test_shape_empty_tuple(self): self.assertEqual(kinds(S(IMP+"def f(x) -> TypeGuard[()]: pass\n")),["typeguard_shape"])
 def test_shape_literal(self): self.assertEqual(kinds(S(IMP+"def f(x) -> TypeGuard[5]: pass\n")),["typeguard_shape"])
 def test_shape_list(self): self.assertEqual(kinds(S(IMP+"def f(x) -> TypeGuard[[int]]: pass\n")),["typeguard_shape"])
 def test_shape_lambda(self): self.assertEqual(kinds(S(IMP+"def f(x) -> TypeGuard[lambda:1]: pass\n")),["typeguard_shape"])
 def test_shape_literal_bound(self): self.assertEqual(kinds(S(IMP+"q=5\ndef f(x) -> TypeGuard[q]: pass\n")),["typeguard_shape"])
 def test_shape_function(self): self.assertEqual(kinds(S(IMP+"def g(): pass\ndef f(x) -> TypeGuard[g]: pass\n")),["typeguard_shape"])
 def test_shape_operator(self): self.assertEqual(kinds(S(IMP+"def f(x) -> TypeGuard[int+str]: pass\n")),["typeguard_shape"])
 def test_misplaced_param(self): self.assertEqual(kinds(S(IMP+"def f(x: TypeGuard[int]): pass\n")),["typeguard_misplaced"])
 def test_misplaced_var(self): self.assertEqual(kinds(S(IMP+"x: TypeGuard[int]\n")),["typeguard_misplaced"])
 def test_misplaced_assign(self): self.assertEqual(kinds(S(IMP+"X=TypeGuard[int]\n")),["typeguard_misplaced"])
 def test_misplaced_nested_return(self): self.assertEqual(kinds(S(IMP+"def f(x) -> list[TypeGuard[int]]: pass\n")),["typeguard_misplaced"])
 def test_misplaced_and_shape(self): self.assertEqual(kinds(S(IMP+"X=TypeGuard[int,str]\n")),["typeguard_misplaced","typeguard_shape"])
 def test_dynamic_starred(self): self.assertEqual(S(IMP+"def f(x) -> TypeGuard[*a]: pass\n")["dynamic_skipped"],1)
 def test_decorator(self): self.assertEqual(kinds(S(IMP+"@TypeGuard\ndef f(): pass\n")),["typeguard_as_decorator"])
 def test_decorator_call(self): self.assertEqual(kinds(S(IMP+"@TypeGuard()\ndef f(): pass\n")),["typeguard_as_decorator"])
 def test_annotation_param(self): self.assertEqual(kinds(S(IMP+"def f(x:TypeGuard): pass\n")),["typeguard_annotation"])
 def test_annotation_return_bare(self): self.assertEqual(kinds(S(IMP+"def f()->TypeGuard: pass\n")),["typeguard_annotation"])
 def test_annotation_var(self): self.assertEqual(kinds(S(IMP+"x: TypeGuard = 1\n")),["typeguard_annotation"])
 def test_annotation_string(self): self.assertEqual(kinds(S(IMP+"def f(x:'TypeGuard'): pass\n")),["typeguard_annotation"])
 def test_annotation_call(self): self.assertEqual(kinds(S(IMP+"def f(x:TypeGuard()): pass\n")),["typeguard_annotation"])
 def test_base(self): self.assertEqual(kinds(S(IMP+"class C(TypeGuard): pass\n")),["typeguard_as_base"])
 def test_base_subscript(self): self.assertEqual(kinds(S(IMP+"class C(TypeGuard[int]): pass\n")),["typeguard_as_base"])
 def test_isinstance(self): self.assertEqual(kinds(S(IMP+"isinstance(1,TypeGuard)\n")),["typeguard_isinstance"])
 def test_issubclass_tuple(self): self.assertEqual(kinds(S(IMP+"issubclass(int,(str,TypeGuard))\n")),["typeguard_isinstance"])
 def test_bare(self): self.assertEqual(kinds(S(IMP+"print(TypeGuard)\n")),["bare_typeguard"])
 def test_bare_attribute(self): self.assertEqual(kinds(S("import typing\nprint(typing.TypeGuard)\n")),["bare_typeguard"])
 def test_foreign(self):
  r=S("from other import TypeGuard\nTypeGuard()\n"); self.assertEqual((r["verdict"],r["denominator"],r["foreign_markers"]),("no_sites",0,1))
 def test_foreign_attribute(self):
  r=S("import other\nother.TypeGuard()\n"); self.assertEqual((r["verdict"],r["foreign_markers"]),("no_sites",1))
 def test_unimported_unknown(self): self.assertEqual(S("TypeGuard()\n")["verdict"],"unknown")
 def test_shadowed_unknown(self): self.assertEqual(S(IMP+"def TypeGuard(): pass\nTypeGuard()\n")["verdict"],"unknown")
 def test_star_unknown(self): self.assertEqual(S("from typing import *\nTypeGuard()\n")["verdict"],"unknown")
 def test_conditional_unknown(self): self.assertEqual(S("if True:\n from typing import TypeGuard\nTypeGuard()\n")["verdict"],"unknown")
 def test_parse_unknown(self): self.assertEqual(S("def f(:\n")["verdict"],"unknown")
 def test_no_sites(self): self.assertEqual(S("x=1\n")["verdict"],"no_sites")
 def test_bad_input(self):
  self.assertEqual(scan("x")["verdict"],"bad_input"); self.assertEqual(scan({"a.py":1})["verdict"],"bad_input")
 def test_no_sources(self): self.assertEqual(scan({})["verdict"],"no_sources")
 def test_identity_stable(self):
  a=S(IMP+"TypeGuard()\n")["violations"][0]["identity"]; b=S("\n\n"+IMP+"TypeGuard()\n")["violations"][0]["identity"]; self.assertEqual(a,b)
 def test_no_raw_source(self):
  r=S(IMP+"print(TypeGuard); TypeGuard(secret_value)\n"); self.assertNotIn("secret_value",str(r["violations"]))
 def test_test_exempt(self):
  r=scan({"tests/test_a.py":IMP+"TypeGuard()\n"}); self.assertEqual((r["test_exempt"],r["denominator"]),(1,0))
  self.assertEqual(kinds(scan({"tests/test_a.py":IMP+"TypeGuard()\n"},include_tests=True)),["typeguard_call"])
 def test_exclusions(self):
  r=scan({"a.py":IMP+"TypeGuard()\n","b.py":"x=1\n"},exclusions=["a.py","zzz/"])
  self.assertEqual((r["excluded"],r["unused_exclusions"]),(1,["zzz/"]))
 def test_denominator(self):
  r=S(IMP+GOOD+"TypeGuard()\n"); self.assertEqual((r["denominator"],r["safe"]),(2,1))
 def test_ratchet(self):
  r=S(IMP+"TypeGuard()\n"); ident=r["violations"][0]["identity"]
  self.assertEqual(check_ratchet(r,[ident])["verdict"],"ok")
  self.assertEqual(check_ratchet(r,[])["verdict"],"regression")
  self.assertEqual(check_ratchet(r,[ident,"old"])["stale_baseline"],["old"])
  self.assertEqual(check_ratchet(S("x=1\n"),[])["verdict"],"unknown")
  self.assertEqual(check_ratchet("x",[])["verdict"],"bad_input")
if __name__=="__main__": unittest.main()
