import unittest
from nomorals.agents.get_type_hints_contract import scan, check_ratchet, KINDS
H="from typing import get_type_hints\n"; HE="from typing_extensions import get_type_hints\n"
def one(src,**kw): return scan({"a.py":src},**kw)
def kinds(r): return [v["kind"] for v in r["violations"]]
class GetTypeHintsContract(unittest.TestCase):
    def test_kinds(self): self.assertEqual(len(KINDS),8)
    def test_safe(self):
        r=one(H+"def f(x:int): pass\nh=get_type_hints(f)\n")
        self.assertEqual((r["verdict"],r["denominator"],r["safe"]),("clean",1,1))
    def test_safe_extensions(self): self.assertEqual(one(HE+"h=get_type_hints(f)\n")["verdict"],"clean")
    def test_safe_alias(self): self.assertEqual(one("from typing import get_type_hints as gth\nh=gth(f)\n")["verdict"],"clean")
    def test_safe_attribute(self): self.assertEqual(one("import typing\nh=typing.get_type_hints(f)\n")["verdict"],"clean")
    def test_safe_attribute_alias(self): self.assertEqual(one("import typing as t\nh=t.get_type_hints(f)\n")["verdict"],"clean")
    def test_safe_local_alias(self): self.assertEqual(one(H+"gth=get_type_hints\nh=gth(f)\n")["verdict"],"clean")
    def test_safe_two_pos(self): self.assertEqual(one(H+"h=get_type_hints(f,{})\n")["verdict"],"clean")
    def test_safe_three_pos(self): self.assertEqual(one(H+"h=get_type_hints(f,{},{})\n")["verdict"],"clean")
    def test_safe_four_pos(self): self.assertEqual(one(H+"h=get_type_hints(f,{},{},True)\n")["verdict"],"clean")
    def test_safe_kw_obj(self): self.assertEqual(one(H+"h=get_type_hints(obj=f)\n")["verdict"],"clean")
    def test_safe_kw_all(self): self.assertEqual(one(H+"h=get_type_hints(f,globalns={},localns={},include_extras=False)\n")["verdict"],"clean")
    def test_safe_ns_none(self): self.assertEqual(one(H+"h=get_type_hints(f,None,None)\n")["verdict"],"clean")
    def test_safe_ns_name(self): self.assertEqual(one(H+"h=get_type_hints(f,globals(),locals())\n")["verdict"],"clean")
    def test_call_zero(self): self.assertEqual(kinds(one(H+"h=get_type_hints()\n")),["get_type_hints_call"])
    def test_call_five(self): self.assertEqual(kinds(one(H+"h=get_type_hints(f,{},{},True,1)\n")),["get_type_hints_call"])
    def test_call_unknown_kw(self): self.assertEqual(kinds(one(H+"h=get_type_hints(f,foo=1)\n")),["get_type_hints_call"])
    def test_call_dup_obj(self): self.assertEqual(kinds(one(H+"h=get_type_hints(f,obj=g)\n")),["get_type_hints_call"])
    def test_call_dup_globalns(self): self.assertEqual(kinds(one(H+"h=get_type_hints(f,{},globalns={})\n")),["get_type_hints_call"])
    def test_call_no_obj_kw(self): self.assertEqual(kinds(one(H+"h=get_type_hints(globalns={})\n")),["get_type_hints_call"])
    def test_shape_obj_int(self): self.assertEqual(kinds(one(H+"h=get_type_hints(1)\n")),["get_type_hints_shape"])
    def test_shape_obj_str(self): self.assertEqual(kinds(one(H+"h=get_type_hints('f')\n")),["get_type_hints_shape"])
    def test_shape_obj_dict(self): self.assertEqual(kinds(one(H+"h=get_type_hints({})\n")),["get_type_hints_shape"])
    def test_shape_obj_list(self): self.assertEqual(kinds(one(H+"h=get_type_hints([])\n")),["get_type_hints_shape"])
    def test_shape_obj_none(self): self.assertEqual(kinds(one(H+"h=get_type_hints(None)\n")),["get_type_hints_shape"])
    def test_shape_obj_kw_literal(self): self.assertEqual(kinds(one(H+"h=get_type_hints(obj=1)\n")),["get_type_hints_shape"])
    def test_shape_globalns_int(self): self.assertEqual(kinds(one(H+"h=get_type_hints(f,1)\n")),["get_type_hints_shape"])
    def test_shape_localns_str(self): self.assertEqual(kinds(one(H+"h=get_type_hints(f,{},'x')\n")),["get_type_hints_shape"])
    def test_shape_globalns_list(self): self.assertEqual(kinds(one(H+"h=get_type_hints(f,[])\n")),["get_type_hints_shape"])
    def test_shape_include_extras_int(self): self.assertEqual(kinds(one(H+"h=get_type_hints(f,{},{},1)\n")),["get_type_hints_shape"])
    def test_shape_include_extras_str_kw(self): self.assertEqual(kinds(one(H+"h=get_type_hints(f,include_extras='yes')\n")),["get_type_hints_shape"])
    def test_dynamic_starred(self):
        r=one(H+"h=get_type_hints(*args)\n"); self.assertEqual((r["verdict"],r["dynamic_skipped"],r["safe"]),("clean",1,0))
    def test_dynamic_kwargs(self):
        r=one(H+"h=get_type_hints(f,**kw)\n"); self.assertEqual((r["dynamic_skipped"],r["safe"]),(1,0))
    def test_decorator_bare(self): self.assertEqual(kinds(one(H+"@get_type_hints\ndef f(): pass\n")),["get_type_hints_as_decorator"])
    def test_decorator_call(self): self.assertEqual(kinds(one(H+"@get_type_hints(f)\ndef g(): pass\n")),["get_type_hints_as_decorator"])
    def test_decorator_class(self): self.assertEqual(kinds(one(H+"@get_type_hints\nclass A: pass\n")),["get_type_hints_as_decorator"])
    def test_subscript(self): self.assertEqual(kinds(one(H+"x=get_type_hints[int]\n")),["get_type_hints_subscript"])
    def test_annotation_param(self): self.assertEqual(kinds(one(H+"def f(x:get_type_hints): pass\n")),["get_type_hints_annotation"])
    def test_annotation_return(self): self.assertEqual(kinds(one(H+"def f()->get_type_hints: pass\n")),["get_type_hints_annotation"])
    def test_annotation_string(self): self.assertEqual(kinds(one(H+"def f(x:'get_type_hints'): pass\n")),["get_type_hints_annotation"])
    def test_annotation_nested(self): self.assertEqual(kinds(one(H+"from typing import List\ndef f(x:List[get_type_hints]): pass\n")),["get_type_hints_annotation"])
    def test_as_base(self): self.assertEqual(kinds(one(H+"class A(get_type_hints): pass\n")),["get_type_hints_as_base"])
    def test_isinstance(self): self.assertEqual(kinds(one(H+"isinstance(1,get_type_hints)\n")),["get_type_hints_isinstance"])
    def test_issubclass(self): self.assertEqual(kinds(one(H+"issubclass(int,get_type_hints)\n")),["get_type_hints_isinstance"])
    def test_isinstance_tuple(self): self.assertEqual(kinds(one(H+"isinstance(1,(int,get_type_hints))\n")),["get_type_hints_isinstance"])
    def test_bare(self): self.assertEqual(kinds(one(H+"def f():\n    return get_type_hints\n")),["bare_get_type_hints"])
    def test_bare_list(self): self.assertEqual(kinds(one(H+"x=[get_type_hints]\n")),["bare_get_type_hints"])
    def test_foreign(self):
        r=one("from other import get_type_hints\nh=get_type_hints(1)\n")
        self.assertEqual((r["verdict"],r["denominator"],r["foreign_markers"]),("no_sites",0,1))
    def test_foreign_attribute(self):
        r=one("import other\nh=other.get_type_hints(1)\n"); self.assertEqual((r["denominator"],r["foreign_markers"]),(0,1))
    def test_unimported_unknown(self): self.assertEqual(one("h=get_type_hints(f)\n")["verdict"],"unknown")
    def test_shadowed_unknown(self): self.assertEqual(one(H+"def get_type_hints(f): return {}\nh=get_type_hints(f)\n")["verdict"],"unknown")
    def test_param_shadow_unknown(self): self.assertEqual(one(H+"def g(get_type_hints):\n    return get_type_hints\n")["verdict"],"unknown")
    def test_conditional_unknown(self): self.assertEqual(one("if True:\n    from typing import get_type_hints\nh=get_type_hints(f)\n")["verdict"],"unknown")
    def test_star_unknown(self): self.assertEqual(one("from typing import *\nh=get_type_hints(f)\n")["verdict"],"unknown")
    def test_parse_error(self):
        r=one(H+"def f(:\n"); self.assertEqual((r["verdict"],r["unknown"][0]["kind"]),("unknown","parse_error"))
    def test_no_sites(self):
        r=one("x=1\n"); self.assertEqual((r["verdict"],r["denominator"],r["safe"]),("no_sites",0,0))
    def test_bad_input(self):
        self.assertEqual(scan("nope")["verdict"],"bad_input"); self.assertEqual(scan({"a.py":1})["verdict"],"bad_input")
        self.assertEqual(scan({"a.py":"x=1\n"},exclusions="a.py")["verdict"],"bad_input")
    def test_no_sources(self): self.assertEqual(scan({})["verdict"],"no_sources")
    def test_denominator_mixed(self):
        r=one(H+"h=get_type_hints(f)\ng=get_type_hints(1)\n"); self.assertEqual((r["denominator"],r["safe"],len(r["violations"])),(2,1,1))
    def test_identity_line_move(self):
        a=one(H+"h=get_type_hints(1)\n")["violations"][0]["identity"]
        b=one("\n\n"+H+"h=get_type_hints(1)\n")["violations"][0]["identity"]; self.assertEqual(a,b)
    def test_no_raw_source(self): self.assertNotIn("secret_name",str(one(H+"secret_name=get_type_hints\n")["violations"]))
    def test_test_exempt(self):
        r=scan({"tests/test_a.py":H+"h=get_type_hints(1)\n"}); self.assertEqual((r["verdict"],r["test_exempt"]),("no_sites",1))
    def test_include_tests(self): self.assertEqual(kinds(scan({"tests/test_a.py":H+"h=get_type_hints(1)\n"},include_tests=True)),["get_type_hints_shape"])
    def test_exclusion(self):
        r=scan({"a.py":H+"h=get_type_hints(1)\n"},exclusions=["a.py","nope.py"]); self.assertEqual((r["excluded"],r["unused_exclusions"]),(1,["nope.py"]))
    def test_exclusion_dir(self): self.assertEqual(scan({"pkg/a.py":H+"h=get_type_hints(1)\n"},exclusions=["pkg"])["excluded"],1)
    def test_ratchet_ok(self):
        r=one(H+"h=get_type_hints(1)\n"); self.assertEqual(check_ratchet(r,[v["identity"] for v in r["violations"]])["verdict"],"ok")
    def test_ratchet_regression(self):
        out=check_ratchet(one(H+"h=get_type_hints(1)\n"),[]); self.assertEqual((out["verdict"],len(out["regressions"])),("regression",1))
    def test_ratchet_stale(self):
        out=check_ratchet(one(H+"h=get_type_hints(f)\n"),["a.py:gone:abc"]); self.assertEqual((out["verdict"],out["stale_baseline"]),("ok",["a.py:gone:abc"]))
    def test_ratchet_unknown(self): self.assertEqual(check_ratchet(one("h=get_type_hints(f)\n"),[])["verdict"],"unknown")
    def test_ratchet_bad(self):
        self.assertEqual(check_ratchet(None,[])["verdict"],"bad_input"); self.assertEqual(check_ratchet({"verdict":"clean"},"x")["verdict"],"bad_input")
if __name__=="__main__": unittest.main()
