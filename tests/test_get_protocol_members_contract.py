import unittest
from nomorals.agents.get_protocol_members_contract import scan, check_ratchet, KINDS
H="from typing import get_protocol_members\n"; HE="from typing_extensions import get_protocol_members\n"
def one(src,**kw): return scan({"a.py":src},**kw)
def kinds(r): return [v["kind"] for v in r["violations"]]
class GetProtocolMembersContract(unittest.TestCase):
    def test_kinds(self): self.assertEqual(len(KINDS),8)
    def test_safe(self):
        r=one(H+"from typing import List\na=get_protocol_members(List[int])\n")
        self.assertEqual((r["verdict"],r["denominator"],r["safe"]),("clean",1,1))
    def test_safe_extensions(self): self.assertEqual(one(HE+"a=get_protocol_members(tp)\n")["verdict"],"clean")
    def test_safe_alias(self): self.assertEqual(one("from typing import get_protocol_members as ga\na=ga(tp)\n")["verdict"],"clean")
    def test_safe_attribute(self): self.assertEqual(one("import typing\na=typing.get_protocol_members(tp)\n")["verdict"],"clean")
    def test_safe_attribute_alias(self): self.assertEqual(one("import typing as t\na=t.get_protocol_members(tp)\n")["verdict"],"clean")
    def test_safe_local_alias(self): self.assertEqual(one(H+"ga=get_protocol_members\na=ga(tp)\n")["verdict"],"clean")
    def test_call_kw_tp(self): self.assertEqual(kinds(one(H+"a=get_protocol_members(tp=List[int])\n")),["get_protocol_members_call"])
    def test_safe_name(self): self.assertEqual(one(H+"a=get_protocol_members(tp)\n")["verdict"],"clean")
    def test_safe_attribute_arg(self): self.assertEqual(one(H+"a=get_protocol_members(mod.T)\n")["verdict"],"clean")
    def test_safe_call_arg(self): self.assertEqual(one(H+"a=get_protocol_members(make())\n")["verdict"],"clean")
    def test_safe_subscript_arg(self): self.assertEqual(one(H+"a=get_protocol_members(Dict[str,int])\n")["verdict"],"clean")
    def test_call_zero(self): self.assertEqual(kinds(one(H+"a=get_protocol_members()\n")),["get_protocol_members_call"])
    def test_call_two(self): self.assertEqual(kinds(one(H+"a=get_protocol_members(tp,int)\n")),["get_protocol_members_call"])
    def test_call_unknown_kw(self): self.assertEqual(kinds(one(H+"a=get_protocol_members(tp,foo=1)\n")),["get_protocol_members_call"])
    def test_call_dup_tp(self): self.assertEqual(kinds(one(H+"a=get_protocol_members(tp,tp=int)\n")),["get_protocol_members_call"])
    def test_call_no_tp_kw(self): self.assertEqual(kinds(one(H+"a=get_protocol_members(foo=tp)\n")),["get_protocol_members_call"])
    def test_shape_int(self): self.assertEqual(kinds(one(H+"a=get_protocol_members(1)\n")),["get_protocol_members_shape"])
    def test_shape_str(self): self.assertEqual(kinds(one(H+"a=get_protocol_members('List[int]')\n")),["get_protocol_members_shape"])
    def test_shape_dict(self): self.assertEqual(kinds(one(H+"a=get_protocol_members({})\n")),["get_protocol_members_shape"])
    def test_shape_list(self): self.assertEqual(kinds(one(H+"a=get_protocol_members([int])\n")),["get_protocol_members_shape"])
    def test_shape_set(self): self.assertEqual(kinds(one(H+"a=get_protocol_members({int})\n")),["get_protocol_members_shape"])
    def test_shape_tuple(self): self.assertEqual(kinds(one(H+"a=get_protocol_members((int,str))\n")),["get_protocol_members_shape"])
    def test_shape_none(self): self.assertEqual(kinds(one(H+"a=get_protocol_members(None)\n")),["get_protocol_members_shape"])
    def test_shape_bool(self): self.assertEqual(kinds(one(H+"a=get_protocol_members(True)\n")),["get_protocol_members_shape"])
    def test_shape_fstring(self): self.assertEqual(kinds(one(H+"a=get_protocol_members(f'{tp}')\n")),["get_protocol_members_shape"])
    def test_call_kw_literal(self): self.assertEqual(kinds(one(H+"a=get_protocol_members(tp=1)\n")),["get_protocol_members_call"])
    def test_dynamic_starred(self):
        r=one(H+"a=get_protocol_members(*args)\n"); self.assertEqual((r["verdict"],r["dynamic_skipped"],r["safe"]),("clean",1,0))
    def test_dynamic_kwargs(self):
        r=one(H+"a=get_protocol_members(**kw)\n"); self.assertEqual((r["dynamic_skipped"],r["safe"]),(1,0))
    def test_decorator_bare(self): self.assertEqual(kinds(one(H+"@get_protocol_members\ndef f(): pass\n")),["get_protocol_members_as_decorator"])
    def test_decorator_call(self): self.assertEqual(kinds(one(H+"@get_protocol_members(tp)\ndef g(): pass\n")),["get_protocol_members_as_decorator"])
    def test_decorator_class(self): self.assertEqual(kinds(one(H+"@get_protocol_members\nclass A: pass\n")),["get_protocol_members_as_decorator"])
    def test_subscript(self): self.assertEqual(kinds(one(H+"x=get_protocol_members[int]\n")),["get_protocol_members_subscript"])
    def test_annotation_param(self): self.assertEqual(kinds(one(H+"def f(x:get_protocol_members): pass\n")),["get_protocol_members_annotation"])
    def test_annotation_return(self): self.assertEqual(kinds(one(H+"def f()->get_protocol_members: pass\n")),["get_protocol_members_annotation"])
    def test_annotation_string(self): self.assertEqual(kinds(one(H+"def f(x:'get_protocol_members'): pass\n")),["get_protocol_members_annotation"])
    def test_annotation_nested(self): self.assertEqual(kinds(one(H+"from typing import List\ndef f(x:List[get_protocol_members]): pass\n")),["get_protocol_members_annotation"])
    def test_as_base(self): self.assertEqual(kinds(one(H+"class A(get_protocol_members): pass\n")),["get_protocol_members_as_base"])
    def test_isinstance(self): self.assertEqual(kinds(one(H+"isinstance(1,get_protocol_members)\n")),["get_protocol_members_isinstance"])
    def test_issubclass(self): self.assertEqual(kinds(one(H+"issubclass(int,get_protocol_members)\n")),["get_protocol_members_isinstance"])
    def test_isinstance_tuple(self): self.assertEqual(kinds(one(H+"isinstance(1,(int,get_protocol_members))\n")),["get_protocol_members_isinstance"])
    def test_bare(self): self.assertEqual(kinds(one(H+"def f():\n    return get_protocol_members\n")),["bare_get_protocol_members"])
    def test_bare_list(self): self.assertEqual(kinds(one(H+"x=[get_protocol_members]\n")),["bare_get_protocol_members"])
    def test_foreign(self):
        r=one("from other import get_protocol_members\na=get_protocol_members(1)\n")
        self.assertEqual((r["verdict"],r["denominator"],r["foreign_markers"]),("no_sites",0,1))
    def test_foreign_attribute(self):
        r=one("import other\na=other.get_protocol_members(1)\n"); self.assertEqual((r["denominator"],r["foreign_markers"]),(0,1))
    def test_unimported_unknown(self): self.assertEqual(one("a=get_protocol_members(tp)\n")["verdict"],"unknown")
    def test_shadowed_unknown(self): self.assertEqual(one(H+"def get_protocol_members(tp): return None\na=get_protocol_members(tp)\n")["verdict"],"unknown")
    def test_param_shadow_unknown(self): self.assertEqual(one(H+"def g(get_protocol_members):\n    return get_protocol_members\n")["verdict"],"unknown")
    def test_conditional_unknown(self): self.assertEqual(one("if True:\n    from typing import get_protocol_members\na=get_protocol_members(tp)\n")["verdict"],"unknown")
    def test_star_unknown(self): self.assertEqual(one("from typing import *\na=get_protocol_members(tp)\n")["verdict"],"unknown")
    def test_parse_error(self):
        r=one(H+"def f(:\n"); self.assertEqual((r["verdict"],r["unknown"][0]["kind"]),("unknown","parse_error"))
    def test_no_sites(self):
        r=one("x=1\n"); self.assertEqual((r["verdict"],r["denominator"],r["safe"]),("no_sites",0,0))
    def test_bad_input(self):
        self.assertEqual(scan("nope")["verdict"],"bad_input"); self.assertEqual(scan({"a.py":1})["verdict"],"bad_input")
        self.assertEqual(scan({"a.py":"x=1\n"},exclusions="a.py")["verdict"],"bad_input")
    def test_no_sources(self): self.assertEqual(scan({})["verdict"],"no_sources")
    def test_denominator_mixed(self):
        r=one(H+"a=get_protocol_members(tp)\nb=get_protocol_members(1)\n"); self.assertEqual((r["denominator"],r["safe"],len(r["violations"])),(2,1,1))
    def test_identity_line_move(self):
        a=one(H+"a=get_protocol_members(1)\n")["violations"][0]["identity"]
        b=one("\n\n"+H+"a=get_protocol_members(1)\n")["violations"][0]["identity"]; self.assertEqual(a,b)
    def test_no_raw_source(self): self.assertNotIn("secret_name",str(one(H+"secret_name=get_protocol_members\n")["violations"]))
    def test_test_exempt(self):
        r=scan({"tests/test_a.py":H+"a=get_protocol_members(1)\n"}); self.assertEqual((r["verdict"],r["test_exempt"]),("no_sites",1))
    def test_include_tests(self): self.assertEqual(kinds(scan({"tests/test_a.py":H+"a=get_protocol_members(1)\n"},include_tests=True)),["get_protocol_members_shape"])
    def test_exclusion(self):
        r=scan({"a.py":H+"a=get_protocol_members(1)\n"},exclusions=["a.py","nope.py"]); self.assertEqual((r["excluded"],r["unused_exclusions"]),(1,["nope.py"]))
    def test_exclusion_dir(self): self.assertEqual(scan({"pkg/a.py":H+"a=get_protocol_members(1)\n"},exclusions=["pkg"])["excluded"],1)
    def test_ratchet_ok(self):
        r=one(H+"a=get_protocol_members(1)\n"); self.assertEqual(check_ratchet(r,[v["identity"] for v in r["violations"]])["verdict"],"ok")
    def test_ratchet_regression(self):
        out=check_ratchet(one(H+"a=get_protocol_members(1)\n"),[]); self.assertEqual((out["verdict"],len(out["regressions"])),("regression",1))
    def test_ratchet_stale(self):
        out=check_ratchet(one(H+"a=get_protocol_members(tp)\n"),["a.py:gone:abc"]); self.assertEqual((out["verdict"],out["stale_baseline"]),("ok",["a.py:gone:abc"]))
    def test_ratchet_unknown(self): self.assertEqual(check_ratchet(one("a=get_protocol_members(tp)\n"),[])["verdict"],"unknown")
    def test_ratchet_bad(self):
        self.assertEqual(check_ratchet(None,[])["verdict"],"bad_input"); self.assertEqual(check_ratchet({"verdict":"clean"},"x")["verdict"],"bad_input")
if __name__=="__main__": unittest.main()
