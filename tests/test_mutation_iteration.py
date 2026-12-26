import unittest

from nomorals.agents.mutation_iteration import (
    check_ratchet, scan, validate_baseline_transition,
)


def src(body, path="nomorals/x.py"):
    return {path: body}


class MutationIterationTests(unittest.TestCase):
    def test_seeded_remove_red_copy_green(self):
        red = scan(src("def f(items):\n    for x in items:\n        items.remove(x)\n"))
        self.assertEqual(red.status, "findings")
        self.assertEqual(red.findings[0].kind, "mutate_while_iterating")
        green = scan(src("def f(items):\n    for x in list(items):\n        items.remove(x)\n"))
        self.assertEqual(green.status, "clean")
        self.assertEqual(green.counts["safe_copy_loops"], 1)

    def test_copy_forms_safe(self):
        for form in ("items[:]", "sorted(items)", "items.copy()", "tuple(items)"):
            r = scan(src(f"def f(items):\n    for x in {form}:\n        items.append(x)\n"))
            self.assertEqual(r.status, "clean", form)

    def test_dict_view_and_enumerate_live(self):
        r = scan(src("def f(d):\n    for k in d.keys():\n        d[k] = 1\n"))
        self.assertEqual([f.kind for f in r.findings], ["assign_while_iterating"])
        r = scan(src("def f(items):\n    for i, x in enumerate(items):\n        items.pop(i)\n"))
        self.assertEqual(len(r.findings), 1)

    def test_alias_mutation_flagged(self):
        r = scan(src("def f(items):\n    alias = items\n    for x in items:\n        alias.append(x)\n"))
        self.assertEqual(len(r.findings), 1)
        self.assertEqual(r.findings[0].collection, "items")

    def test_mutate_then_break_safe_conditional_without_break_red(self):
        green = scan(src(
            "def f(items):\n    for x in items:\n        if x:\n            items.remove(x)\n            break\n"))
        self.assertEqual(green.status, "clean")
        self.assertEqual(green.counts["mutate_then_exit"], 1)
        red = scan(src(
            "def f(items):\n    for x in items:\n        if x:\n            items.remove(x)\n"))
        self.assertEqual(red.status, "findings")

    def test_different_collection_and_rebind_safe(self):
        r = scan(src(
            "def f(items, out):\n    for x in items:\n        out.append(x)\n"
            "        items = items + [x]\n"))
        self.assertEqual(r.status, "clean")
        self.assertEqual(r.counts["different_collection_mutations"], 1)
        self.assertEqual(r.counts["rebind_safe"], 1)

    def test_delete_assign_augassign_kinds(self):
        r = scan(src("def f(d):\n    for k in d:\n        del d[k]\n"))
        self.assertEqual(r.findings[0].kind, "delete_while_iterating")
        r = scan(src("def f(items):\n    for x in items:\n        items += [x]\n"))
        self.assertEqual(r.findings[0].kind, "mutate_while_iterating")
        r = scan(src("def f(items):\n    for x in items:\n        items[0] += x\n"))
        self.assertEqual(r.findings[0].kind, "assign_while_iterating")

    def test_reorder_sort_and_shuffle(self):
        r = scan(src("def f(items):\n    for x in items:\n        items.sort()\n"))
        self.assertEqual(r.findings[0].kind, "reorder_while_iterating")
        r = scan(src("from random import shuffle\ndef f(items):\n    for x in items:\n        shuffle(items)\n"))
        self.assertEqual(r.findings[0].operation, "shuffle")

    def test_comprehension_mutation(self):
        r = scan(src("def f(items):\n    return [items.pop() for x in items]\n"))
        self.assertEqual([f.kind for f in r.findings], ["comprehension_mutation"])

    def test_helper_and_closure_unknown_never_guessed(self):
        r = scan(src("def f(items):\n    for x in items:\n        process(items)\n"))
        self.assertEqual(r.status, "clean")
        self.assertEqual(r.counts["unknown_helper_calls"], 1)
        r = scan(src(
            "def f(items):\n    for x in items:\n"
            "        def later():\n            items.append(x)\n"))
        self.assertEqual(r.status, "clean")
        self.assertEqual(r.counts["closure_unknown"], 1)

    def test_while_drain_uncertain(self):
        r = scan(src("def f(items):\n    while items:\n        items.pop()\n    for x in items:\n        pass\n"))
        self.assertEqual(r.status, "clean")
        self.assertEqual(r.counts["while_uncertain"], 1)

    def test_attribute_collection_and_nested_loop(self):
        r = scan(src(
            "class C:\n    def f(self, other):\n"
            "        for x in self.items:\n"
            "            for y in other:\n"
            "                self.items.append(y)\n"))
        self.assertEqual(len(r.findings), 1)
        self.assertEqual(r.findings[0].collection, "self.items")
        self.assertEqual(r.findings[0].qualname, "C.f")

    def test_async_for(self):
        r = scan(src("async def f(items):\n    async for x in items:\n        items.clear()\n"))
        self.assertEqual(len(r.findings), 1)

    def test_shadowed_wrapper_unknown(self):
        r = scan(src("def f(items, list):\n    for x in list(items):\n        items.append(x)\n"))
        self.assertEqual(r.status, "clean")
        self.assertEqual(r.counts["shadowed_wrapper"], 1)
        self.assertEqual(r.counts["unknown_iter_source"], 1)

    def test_test_exemption_opt_in(self):
        body = "def f(items):\n    for x in items:\n        items.remove(x)\n"
        r = scan({"tests/test_x.py": body})
        self.assertEqual(r.status, "unknown")
        self.assertEqual(r.counts["test_files_exempt"], 1)
        r = scan({"tests/test_x.py": body}, include_tests=True)
        self.assertEqual(r.status, "findings")

    def test_identity_stable_across_line_moves(self):
        a = scan(src("def f(items):\n    for x in items:\n        items.remove(x)\n"))
        b = scan(src("\n\n\ndef f(items):\n    for x in items:\n        items.remove(x)\n"))
        self.assertEqual(a.findings[0].identity, b.findings[0].identity)

    def test_garbage_empty_parse_no_sites(self):
        self.assertEqual(scan("nope").status, "bad_input")
        self.assertEqual(scan({}).status, "no_sources")
        self.assertEqual(scan(src("def broken(:\n")).status, "unknown")
        self.assertEqual(scan(src("x = 1\n")).status, "no_iteration_sites")

    def test_exclusions_counted_unused_named(self):
        body = "def f(items):\n    for x in items:\n        items.remove(x)\n"
        ident = scan(src(body)).findings[0].identity
        r = scan(src(body), exclusions=[ident, "nomorals/x.py:f:mutate_while_iterating:gone:remove"])
        self.assertEqual(r.status, "clean")
        self.assertEqual(r.counts["excluded"], 1)
        self.assertEqual(len(r.unused_exclusions), 1)

    def test_ratchet_falling_total_stale_widening_unknown(self):
        body = ("def f(items):\n    for x in items:\n        items.remove(x)\n"
                "def g(items):\n    for x in items:\n        items.append(x)\n")
        r = scan(src(body))
        ids = [f.identity for f in r.findings]
        self.assertEqual(check_ratchet(r, ids)["status"], "pass")
        # total falls (one fixed) but a new site appears: regression
        body2 = "def h(items):\n    for x in items:\n        items.clear()\n"
        verdict = check_ratchet(scan(src(body2)), ids)
        self.assertEqual(verdict["status"], "regression")
        self.assertEqual(len(verdict["stale"]), 2)
        self.assertEqual(validate_baseline_transition(ids, ids[:1])["status"], "pass")
        widened = validate_baseline_transition(ids[:1], ids)
        self.assertEqual(widened["status"], "widening_refused")
        self.assertEqual(check_ratchet(scan({}), ids)["status"], "unknown")
        self.assertEqual(check_ratchet(r, "garbage")["status"], "bad_input")


if __name__ == "__main__":
    unittest.main()
