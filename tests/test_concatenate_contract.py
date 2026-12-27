import unittest

from nomorals.agents.concatenate_contract import KINDS, check_ratchet, scan


def S(src, **kw): return scan({"a.py": src}, **kw)
def kinds(r): return [v["kind"] for v in r["violations"]]
IMP="from typing import Concatenate, Callable, ParamSpec\nP=ParamSpec('P')\n"
GOOD="def f(x: Callable[Concatenate[int,P],str]): pass\n"
class T(unittest.TestCase):
 def test_kinds(self): self.assertEqual(len(KINDS),8)
 def test_safe(self):
  r=S(IMP+GOOD); self.assertEqual((r["verdict"],r["safe"]),("clean",1))
 def test_safe_ellipsis(self): self.assertEqual(S(IMP+"def f(x: Callable[Concatenate[int,...],str]): pass\n")["verdict"],"clean")
 def test_safe_only_paramspec(self): self.assertEqual(S(IMP+"def f(x: Callable[Concatenate[P],str]): pass\n")["verdict"],"clean")
 def test_safe_return(self): self.assertEqual(S(IMP+"def f() -> Callable[Concatenate[int,P],str]: pass\n")["verdict"],"clean")
 def test_safe_var(self): self.assertEqual(S(IMP+"x: Callable[Concatenate[int,P],str]\n")["verdict"],"clean")
 def test_safe_assign_callable(self): self.assertEqual(S(IMP+"X=Callable[Concatenate[int,P],str]\n")["verdict"],"clean")
 def test_safe_attribute(self): self.assertEqual(S("import typing\nP=typing.ParamSpec('P')\ndef f(x: typing.Callable[typing.Concatenate[int,P],str]): pass\n")["verdict"],"clean")
 def test_safe_alias(self): self.assertEqual(S("from typing import Concatenate as Cat, Callable, ParamSpec\nP=ParamSpec('P')\ndef f(x: Callable[Cat[int,P],str]): pass\n")["verdict"],"clean")
 def test_safe_typing_extensions(self): self.assertEqual(S("from typing_extensions import Concatenate, Callable, ParamSpec\nP=ParamSpec('P')\ndef f(x: Callable[Concatenate[int,P],str]): pass\n")["verdict"],"clean")
 def test_safe_local_alias(self): self.assertEqual(S(IMP+"Cat=Concatenate\ndef f(x: Callable[Cat[int,P],str]): pass\n")["verdict"],"clean")
 def test_safe_string_annotation(self): self.assertEqual(S(IMP+"def f(x: 'Callable[Concatenate[int,P],str]'): pass\n")["verdict"],"clean")
 def test_safe_nested_callable(self): self.assertEqual(S(IMP+"def f(x: list[Callable[Concatenate[int,P],str]]): pass\n")["verdict"],"clean")
 def test_call(self): self.assertEqual(kinds(S(IMP+"Concatenate()\n")),["concatenate_call"])
 def test_call_arg(self): self.assertEqual(kinds(S(IMP+"Concatenate(int)\n")),["concatenate_call"])
 def test_shape_empty(self): self.assertEqual(kinds(S(IMP+"def f(x: Callable[Concatenate[()],str]): pass\n")),["concatenate_shape"])
 def test_shape_last_int_type(self): self.assertEqual(kinds(S(IMP+"def f(x: Callable[Concatenate[int],str]): pass\n")),["concatenate_shape"])
 def test_shape_last_literal(self): self.assertEqual(kinds(S(IMP+"def f(x: Callable[Concatenate[int,5],str]): pass\n")),["concatenate_shape"])
 def test_shape_last_list(self): self.assertEqual(kinds(S(IMP+"def f(x: Callable[Concatenate[int,[P]],str]): pass\n")),["concatenate_shape"])
 def test_shape_last_lambda(self): self.assertEqual(kinds(S(IMP+"def f(x: Callable[Concatenate[int,lambda:1],str]): pass\n")),["concatenate_shape"])
 def test_shape_last_literal_bound(self): self.assertEqual(kinds(S(IMP+"q=5\ndef f(x: Callable[Concatenate[int,q],str]): pass\n")),["concatenate_shape"])
 def test_shape_last_function(self): self.assertEqual(kinds(S(IMP+"def g(): pass\ndef f(x: Callable[Concatenate[int,g],str]): pass\n")),["concatenate_shape"])
 def test_misplaced_assign(self): self.assertEqual(kinds(S(IMP+"X=Concatenate[int,P]\n")),["concatenate_misplaced"])
 def test_misplaced_list(self): self.assertEqual(kinds(S(IMP+"def f(x: list[Concatenate[int,P]]): pass\n")),["concatenate_misplaced"])
 def test_misplaced_callable_list(self): self.assertEqual(kinds(S(IMP+"def f(x: Callable[[Concatenate[int,P]],str]): pass\n")),["concatenate_misplaced"])
 def test_misplaced_second(self): self.assertEqual(kinds(S(IMP+"def f(x: Callable[[int],Concatenate[int,P]]): pass\n")),["concatenate_misplaced"])
 def test_misplaced_and_shape(self): self.assertEqual(kinds(S(IMP+"X=Concatenate[int]\n")),["concatenate_misplaced","concatenate_shape"])
 def test_dynamic_starred(self): self.assertEqual(S(IMP+"def f(x: Callable[Concatenate[*a],str]): pass\n")["dynamic_skipped"],1)
 def test_decorator(self): self.assertEqual(kinds(S(IMP+"@Concatenate\ndef f(): pass\n")),["concatenate_as_decorator"])
 def test_decorator_call(self): self.assertEqual(kinds(S(IMP+"@Concatenate()\ndef f(): pass\n")),["concatenate_as_decorator"])
 def test_annotation_param(self): self.assertEqual(kinds(S(IMP+"def f(x:Concatenate): pass\n")),["concatenate_annotation"])
 def test_annotation_return(self): self.assertEqual(kinds(S(IMP+"def f()->Concatenate: pass\n")),["concatenate_annotation"])
 def test_annotation_var(self): self.assertEqual(kinds(S(IMP+"x: Concatenate = 1\n")),["concatenate_annotation"])
 def test_annotation_string(self): self.assertEqual(kinds(S(IMP+"def f(x:'Concatenate'): pass\n")),["concatenate_annotation"])
 def test_annotation_call(self): self.assertEqual(kinds(S(IMP+"def f(x:Concatenate()): pass\n")),["concatenate_annotation"])
 def test_base(self): self.assertEqual(kinds(S(IMP+"class C(Concatenate): pass\n")),["concatenate_as_base"])
 def test_isinstance(self): self.assertEqual(kinds(S(IMP+"isinstance(1,Concatenate)\n")),["concatenate_isinstance"])
 def test_issubclass_tuple(self): self.assertEqual(kinds(S(IMP+"issubclass(int,(str,Concatenate))\n")),["concatenate_isinstance"])
 def test_bare(self): self.assertEqual(kinds(S(IMP+"print(Concatenate)\n")),["bare_concatenate"])
 def test_bare_attribute(self): self.assertEqual(kinds(S("import typing\nprint(typing.Concatenate)\n")),["bare_concatenate"])
 def test_foreign(self):
  r=S("from other import Concatenate\nConcatenate()\n"); self.assertEqual((r["verdict"],r["denominator"],r["foreign_markers"]),("no_sites",0,1))
 def test_foreign_attribute(self):
  r=S("import other\nother.Concatenate()\n"); self.assertEqual((r["verdict"],r["foreign_markers"]),("no_sites",1))
 def test_unimported_unknown(self): self.assertEqual(S("Concatenate()\n")["verdict"],"unknown")
 def test_shadowed_unknown(self): self.assertEqual(S(IMP+"def Concatenate(): pass\nConcatenate()\n")["verdict"],"unknown")
 def test_star_unknown(self): self.assertEqual(S("from typing import *\nConcatenate()\n")["verdict"],"unknown")
 def test_conditional_unknown(self): self.assertEqual(S("if True:\n from typing import Concatenate\nConcatenate()\n")["verdict"],"unknown")
 def test_parse_unknown(self): self.assertEqual(S("def f(:\n")["verdict"],"unknown")
 def test_no_sites(self): self.assertEqual(S("x=1\n")["verdict"],"no_sites")
 def test_bad_input(self):
  self.assertEqual(scan("x")["verdict"],"bad_input"); self.assertEqual(scan({"a.py":1})["verdict"],"bad_input")
 def test_no_sources(self): self.assertEqual(scan({})["verdict"],"no_sources")
 def test_identity_stable(self):
  a=S(IMP+"Concatenate()\n")["violations"][0]["identity"]; b=S("\n\n"+IMP+"Concatenate()\n")["violations"][0]["identity"]; self.assertEqual(a,b)
 def test_no_raw_source(self):
  r=S(IMP+"print(Concatenate); Concatenate(secret_value)\n"); self.assertNotIn("secret_value",str(r["violations"]))
 def test_test_exempt(self):
  r=scan({"tests/test_a.py":IMP+"Concatenate()\n"}); self.assertEqual((r["test_exempt"],r["denominator"]),(1,0))
  self.assertEqual(kinds(scan({"tests/test_a.py":IMP+"Concatenate()\n"},include_tests=True)),["concatenate_call"])
 def test_exclusions(self):
  r=scan({"a.py":IMP+"Concatenate()\n","b.py":"x=1\n"},exclusions=["a.py","zzz/"])
  self.assertEqual((r["excluded"],r["unused_exclusions"]),(1,["zzz/"]))
 def test_denominator(self):
  r=S(IMP+GOOD+"Concatenate()\n"); self.assertEqual((r["denominator"],r["safe"]),(2,1))
 def test_ratchet(self):
  r=S(IMP+"Concatenate()\n"); ident=r["violations"][0]["identity"]
  self.assertEqual(check_ratchet(r,[ident])["verdict"],"ok")
  self.assertEqual(check_ratchet(r,[])["verdict"],"regression")
  self.assertEqual(check_ratchet(r,[ident,"old"])["stale_baseline"],["old"])
  self.assertEqual(check_ratchet(S("x=1\n"),[])["verdict"],"unknown")
  self.assertEqual(check_ratchet("x",[])["verdict"],"bad_input")
if __name__=="__main__": unittest.main()
