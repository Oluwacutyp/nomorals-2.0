import unittest

from nomorals.agents.override_contract import (
    check_ratchet, scan, validate_baseline_transition,
)


def src(body, path="nomorals/x.py"):
    return {path: body}


BASE = "class Base:\n    def run(self, job, retries=3):\n        return job\n"


class OverrideContractTests(unittest.TestCase):
    def test_seeded_dropped_red_compatible_green(self):
        red = scan(src(BASE + "class Sub(Base):\n    def run(self, job):\n        return job\n"))
        self.assertEqual(red.status, "findings")
        self.assertEqual([f.kind for f in red.findings], ["dropped_parameter"])
        self.assertEqual(red.findings[0].parameter, "retries")
        green = scan(src(BASE + "class Sub(Base):\n    def run(self, job, retries=3):\n        return job\n"))
        self.assertEqual(green.status, "clean")
        self.assertEqual(green.counts["compatible_overrides"], 1)

    def test_renamed_parameter_red_kwargs_swallow_counted(self):
        red = scan(src(BASE + "class Sub(Base):\n    def run(self, task, retries=3):\n        return task\n"))
        self.assertEqual([f.kind for f in red.findings], ["parameter_renamed"])
        swallowed = scan(src(BASE + "class Sub(Base):\n    def run(self, task, retries=3, **kw):\n        return task\n"))
        self.assertEqual(swallowed.status, "clean")
        self.assertEqual(swallowed.counts["kwargs_swallowed"], 1)

    def test_added_required_red_added_optional_green(self):
        red = scan(src(BASE + "class Sub(Base):\n    def run(self, job, retries, token):\n        return job\n"))
        kinds = [f.kind for f in red.findings]
        self.assertIn("added_required_parameter", kinds)
        self.assertIn("default_dropped", kinds)
        green = scan(src(BASE + "class Sub(Base):\n    def run(self, job, retries=3, token=None):\n        return job\n"))
        self.assertEqual(green.status, "clean")
        self.assertGreaterEqual(green.counts["widening_safe"], 1)

    def test_keyword_and_positional_narrowing(self):
        red = scan(src(BASE + "class Sub(Base):\n    def run(self, job, retries=3, /):\n        return job\n"))
        self.assertEqual([f.kind for f in red.findings],
                         ["keyword_narrowed", "keyword_narrowed"])
        self.assertEqual([f.parameter for f in red.findings],
                         ["job", "retries"])
        red = scan(src(BASE + "class Sub(Base):\n    def run(self, job, *, retries=3):\n        return job\n"))
        self.assertEqual([f.kind for f in red.findings], ["positional_narrowed"])

    def test_posonly_rename_safe(self):
        body = ("class Base:\n    def run(self, job, /):\n        return job\n"
                "class Sub(Base):\n    def run(self, task, /):\n        return task\n")
        r = scan(src(body))
        self.assertEqual(r.status, "clean")
        self.assertEqual(r.counts["posonly_rename_safe"], 1)

    def test_varargs_kwargs_dropped_and_widening(self):
        base = "class Base:\n    def run(self, *args, **kw):\n        return args\n"
        red = scan(src(base + "class Sub(Base):\n    def run(self):\n        return None\n"))
        self.assertEqual(sorted(f.kind for f in red.findings),
                         ["kwargs_dropped", "varargs_dropped"])
        green = scan(src(BASE + "class Sub(Base):\n    def run(self, job, retries=3, *args, **kw):\n        return job\n"))
        self.assertEqual(green.status, "clean")

    def test_async_and_descriptor_mismatch(self):
        red = scan(src(BASE + "class Sub(Base):\n    async def run(self, job, retries=3):\n        return job\n"))
        self.assertEqual([f.kind for f in red.findings], ["async_mismatch"])
        red = scan(src(BASE + "class Sub(Base):\n    @classmethod\n    def run(cls, job, retries=3):\n        return job\n"))
        self.assertEqual([f.kind for f in red.findings], ["descriptor_mismatch"])
        base = "class Base:\n    @property\n    def size(self):\n        return 1\n"
        red = scan(src(base + "class Sub(Base):\n    def size(self):\n        return 2\n"))
        self.assertEqual([f.kind for f in red.findings], ["descriptor_mismatch"])
        green = scan(src(base + "class Sub(Base):\n    @property\n    def size(self):\n        return 2\n"))
        self.assertEqual(green.status, "clean")

    def test_final_method_and_final_class(self):
        base = ("from typing import final\nclass Base:\n    @final\n"
                "    def run(self):\n        return 1\n")
        red = scan(src(base + "class Sub(Base):\n    def run(self):\n        return 2\n"))
        self.assertEqual([f.kind for f in red.findings], ["final_overridden"])
        base = "from typing import final\n@final\nclass Base:\n    pass\n"
        red = scan(src(base + "class Sub(Base):\n    pass\n"))
        self.assertEqual([f.kind for f in red.findings], ["final_subclassed"])

    def test_init_without_super_red_super_green(self):
        base = ("class Base:\n    def __init__(self, name):\n"
                "        self.name = name\n")
        red = scan(src(base + "class Sub(Base):\n    def __init__(self):\n        self.x = 1\n"))
        self.assertEqual([f.kind for f in red.findings],
                         ["init_without_super_call"])
        green = scan(src(base + "class Sub(Base):\n    def __init__(self, name):\n        super().__init__(name)\n"))
        self.assertEqual(green.status, "clean")
        self.assertEqual(green.counts["init_super_safe"], 1)
        green = scan(src(base + "class Sub(Base):\n    def __init__(self, name):\n        Base.__init__(self, name)\n"))
        self.assertEqual(green.status, "clean")

    def test_init_trivial_ancestor_and_helper_unknown(self):
        base = "class Base:\n    def __init__(self):\n        pass\n"
        r = scan(src(base + "class Sub(Base):\n    def __init__(self):\n        self.x = 1\n"))
        self.assertEqual(r.status, "clean")
        self.assertEqual(r.counts["init_trivial_ancestor"], 1)
        base = ("class Base:\n    def __init__(self):\n"
                "        self.ready = True\n")
        r = scan(src(base + "class Sub(Base):\n    def __init__(self):\n        self._setup()\n"))
        self.assertEqual(r.status, "clean")
        self.assertEqual(r.counts["init_helper_unknown"], 1)

    def test_abstract_instantiated_red_intermediate_counted(self):
        base = ("from abc import ABC, abstractmethod\nclass Base(ABC):\n"
                "    @abstractmethod\n    def run(self):\n        ...\n")
        red = scan(src(base + "class Sub(Base):\n    pass\nsub = Sub()\n"))
        self.assertEqual([f.kind for f in red.findings],
                         ["abstract_unimplemented_instantiated"])
        r = scan(src(base + "class Sub(Base):\n    pass\n"))
        self.assertEqual(r.status, "clean")
        self.assertEqual(r.counts["intermediate_abstract"], 1)
        green = scan(src(base + "class Sub(Base):\n    def run(self):\n        return 1\nsub = Sub()\n"))
        self.assertEqual(green.status, "clean")
        self.assertEqual(green.counts["abstract_implemented"], 1)

    def test_unknown_base_counted_never_guessed(self):
        r = scan(src("from elsewhere import Base\nclass Sub(Base):\n    def run(self):\n        return 1\n"))
        self.assertEqual(r.status, "no_override_sites")
        self.assertEqual(r.counts["unknown_base_classes"], 1)
        self.assertEqual(r.findings, [])

    def test_transitive_grandparent_and_multi_base(self):
        body = (BASE + "class Mid(Base):\n    pass\n"
                "class Sub(Mid):\n    def run(self, job):\n        return job\n")
        red = scan(src(body))
        self.assertEqual([f.kind for f in red.findings], ["dropped_parameter"])
        body = (BASE + "class Other:\n    def run(self, job, retries, mode):\n        return job\n"
                "class Sub(Base, Other):\n    def run(self, job, retries=3):\n        return job\n")
        red = scan(src(body))
        self.assertEqual(red.counts["multi_base_overrides"], 1)
        self.assertEqual([f.parameter for f in red.findings], ["mode"])

    def test_private_not_override_and_assigned_unknown(self):
        body = ("class Base:\n    def __secret(self):\n        return 1\n"
                "    def run(self):\n        return 1\n"
                "class Sub(Base):\n    def __secret(self):\n        return 2\n"
                "    run = lambda self: 3\n")
        r = scan(src(body))
        self.assertEqual(r.counts["private_not_override"], 1)
        self.assertEqual(r.counts["assigned_method_unknown"], 1)
        self.assertEqual(r.findings, [])

    def test_dataclass_init_unknown(self):
        body = ("from dataclasses import dataclass\n@dataclass\n"
                "class Base:\n    name: str = 'x'\n"
                "class Sub(Base):\n    def __init__(self):\n        self.x = 1\n")
        r = scan(src(body))
        self.assertEqual(r.findings, [])
        self.assertEqual(r.counts["dataclass_init_unknown"], 1)

    def test_test_exemption_opt_in(self):
        body = BASE + "class Sub(Base):\n    def run(self, job):\n        return job\n"
        r = scan({"tests/test_x.py": body})
        self.assertEqual(r.status, "unknown")
        self.assertEqual(r.counts["test_files_exempt"], 1)
        r = scan({"tests/test_x.py": body}, include_tests=True)
        self.assertEqual(r.status, "findings")

    def test_identity_stable_across_line_moves(self):
        body = BASE + "class Sub(Base):\n    def run(self, job):\n        return job\n"
        a = scan(src(body))
        b = scan(src("\n\n\n" + body))
        self.assertEqual(a.findings[0].identity, b.findings[0].identity)

    def test_garbage_empty_parse_no_sites(self):
        self.assertEqual(scan("nope").status, "bad_input")
        self.assertEqual(scan({}).status, "no_sources")
        self.assertEqual(scan(src("class Broken(:\n")).status, "unknown")
        self.assertEqual(scan(src("x = 1\n")).status, "no_override_sites")

    def test_exclusions_and_ratchet(self):
        body = (BASE + "class Sub(Base):\n    def run(self, job):\n        return job\n"
                "class Sub2(Base):\n    def run(self, job):\n        return job\n")
        r = scan(src(body))
        ids = [f.identity for f in r.findings]
        self.assertEqual(len(ids), 2)
        excluded = scan(src(body), exclusions=[ids[0], "nomorals/x.py:Nope:run:dropped_parameter:gone"])
        self.assertEqual(excluded.counts["excluded"], 1)
        self.assertEqual(len(excluded.unused_exclusions), 1)
        self.assertEqual(check_ratchet(r, ids)["status"], "pass")
        # total falls but a new site appears: regression
        body2 = BASE + "class New(Base):\n    def run(self, job):\n        return job\n"
        verdict = check_ratchet(scan(src(body2)), ids)
        self.assertEqual(verdict["status"], "regression")
        self.assertEqual(len(verdict["stale"]), 2)
        self.assertEqual(
            validate_baseline_transition(ids, ids[:1])["status"], "pass")
        self.assertEqual(
            validate_baseline_transition(ids[:1], ids)["status"],
            "widening_refused")
        self.assertEqual(check_ratchet(scan({}), ids)["status"], "unknown")
        self.assertEqual(check_ratchet(r, "garbage")["status"], "bad_input")


if __name__ == "__main__":
    unittest.main()
