import copy
import itertools
import json
import unittest

from nomorals.agents.deterministic_review import (
    anchor_comments,
    group_key,
    plan_review,
    resolve_rule,
)

BASE, HEAD = "a" * 40, "b" * 40
RULES = [
    {"id": "py", "pattern": "*.py", "text": "python rules"},
    {"id": "docs", "pattern": "docs/**", "text": "docs rules"},
]


def req(files, **kw):
    r = {"base_sha": BASE, "head_sha": HEAD, "current_head_sha": HEAD,
         "files": files, "rules": RULES}
    r.update(kw)
    return r


def f(path, churn=200, **kw):
    d = {"path": path, "status": "modified", "additions": churn, "deletions": 0,
         "diff": f"diff for {path}"}
    d.update(kw)
    return d


class PlanTests(unittest.TestCase):
    def test_ready_packet_rules_and_counts(self):
        plan = plan_review(req([f("src/a.py"), f("docs/x.md")]))
        self.assertEqual(plan["status"], "ready")
        self.assertEqual(plan["counts"], {"files": 2, "selected": 2, "excluded": 0,
                                           "groups": 2, "no_rule_match": 0})
        by_path = {x["path"]: x for p in plan["packets"] for x in p["files"]}
        self.assertEqual(by_path["src/a.py"]["rule_id"], "py")
        self.assertEqual(by_path["docs/x.md"]["rule_id"], "docs")

    def test_order_invariant_grouping_all_permutations(self):
        files = [f("src/foo.py"), f("tests/test_foo.py"), f("src/bar.py"),
                 f("docs/guide.md"), f("web/app.ts")]
        seen = set()
        for perm in itertools.permutations(files):
            plan = plan_review(req([copy.deepcopy(x) for x in perm]))
            seen.add(json.dumps([p["paths"] for p in plan["packets"]], sort_keys=True))
            seen.add(json.dumps(plan["counts"], sort_keys=True))
        # one grouping + one counts blob across all 120 input orders
        self.assertEqual(len(seen), 2)
        plan = plan_review(req(files))
        groups = [tuple(p["paths"]) for p in plan["packets"]]
        self.assertIn(("src/bar.py", "src/foo.py", "tests/test_foo.py"), groups)

    def test_no_rule_match_named_never_silent(self):
        plan = plan_review(req([f("src/a.py"), f("data/blob.xyz")]))
        self.assertEqual(plan["status"], "partial")
        self.assertEqual(plan["no_rule_match"], ["data/blob.xyz"])
        self.assertEqual(plan["counts"]["no_rule_match"], 1)
        pkt = [p for p in plan["packets"] if "data/blob.xyz" in p["paths"]][0]
        self.assertEqual(pkt["no_rule_match"], ["data/blob.xyz"])
        entry = pkt["files"][0]
        self.assertEqual(entry["rule_status"], "no_rule_match")
        self.assertIsNone(entry["rule_id"])

    def test_default_rule_is_named_source_default(self):
        plan = plan_review(req([f("data/blob.xyz")],
                               default_rule={"id": "fallback", "text": "generic"}))
        self.assertEqual(plan["status"], "ready")
        entry = plan["packets"][0]["files"][0]
        self.assertEqual((entry["rule_id"], entry["source"]), ("fallback", "default"))

    def test_stale_head_refusal_no_packets(self):
        plan = plan_review(req([f("src/a.py")], current_head_sha="c" * 40))
        self.assertEqual(plan["status"], "stale_head")
        self.assertEqual(plan["packets"], [])

    def test_secret_path_beats_include_glob(self):
        plan = plan_review(req([f(".ssh/id_rsa"), f("src/a.py")], include=["**"]))
        self.assertEqual(plan["excluded"], [{"path": ".ssh/id_rsa", "reason": "secret_path"}])
        self.assertNotIn("id_rsa", json.dumps(plan["packets"]))

    def test_selection_gates_named(self):
        plan = plan_review(req([
            f("src/a.py"), f("src/b.py", binary=True),
            f("src/c.py", status="deleted"), f("src/d.py", churn=99999),
            f("vendor/e.py"),
        ], exclude=["vendor/**"]))
        reasons = {e["path"]: e["reason"] for e in plan["excluded"]}
        self.assertEqual(reasons, {
            "src/b.py": "binary",
            "src/c.py": "deleted_retained_not_dispatched",
            "src/d.py": "over_file_churn_ceiling",
            "vendor/e.py": "excluded_by_pattern",
        })
        self.assertEqual(plan["counts"]["selected"], 1)

    def test_sibling_canary_isolation(self):
        canary = "CANARY_SIBLING_SECRET_12345"
        plan = plan_review(req([
            f("src/a.py", diff=f"+{canary}"),
            f("docs/b.md", diff="+ordinary"),
        ]))
        self.assertEqual(len(plan["packets"]), 2)
        for pkt in plan["packets"]:
            blob = json.dumps(pkt)
            if "src/a.py" in pkt["paths"]:
                self.assertIn(canary, blob)
                self.assertNotIn("docs/b.md", blob)
            else:
                self.assertNotIn(canary, blob)
                self.assertNotIn("src/a.py", blob)

    def test_packet_mutation_does_not_leak(self):
        plan = plan_review(req([f("src/a.py"), f("docs/b.md")]))
        plan["packets"][0]["files"][0]["diff"] = "MUTATED"
        plan["packets"][0]["paths"].append("evil.py")
        self.assertNotIn("MUTATED", json.dumps(plan["packets"][1]))
        fresh = plan_review(req([f("src/a.py"), f("docs/b.md")]))
        self.assertNotIn("MUTATED", json.dumps(fresh))
        self.assertNotIn("evil.py", json.dumps(fresh))

    def test_small_changeset_bundles_all(self):
        plan = plan_review(req([f("src/a.py", churn=5), f("docs/b.md", churn=5)]))
        self.assertEqual(len(plan["packets"]), 1)
        self.assertEqual(plan["packets"][0]["paths"], ["docs/b.md", "src/a.py"])

    def test_group_caps_split_deterministically(self):
        files = [f(f"pkg/mod{i:02d}.py", churn=100) for i in range(25)]
        plan = plan_review(req(files, max_files_per_group=10, max_group_churn=100000))
        self.assertEqual([len(p["paths"]) for p in plan["packets"]], [10, 10, 5])
        again = plan_review(req(list(reversed(files)), max_files_per_group=10,
                                max_group_churn=100000))
        self.assertEqual([p["group_key"] for p in plan["packets"]],
                         [p["group_key"] for p in again["packets"]])

    def test_group_churn_ceiling_split_and_oversize_singleton(self):
        plan = plan_review(req([f("pkg/a.py", churn=500), f("pkg/b.py", churn=500),
                                f("pkg/c.py", churn=500)], max_group_churn=800))
        self.assertEqual([len(p["paths"]) for p in plan["packets"]], [1, 1, 1])
        big = plan_review(req([f("pkg/a.py", churn=1500)], max_group_churn=800))
        self.assertEqual(len(big["packets"]), 1)

    def test_first_match_wins_and_braces(self):
        rules = [{"id": "specific", "pattern": "src/*.{py,pyi}", "text": "s"},
                 {"id": "generic", "pattern": "*.py", "text": "g"}]
        self.assertEqual(resolve_rule("src/a.pyi", rules)["rule_id"], "specific")
        self.assertEqual(resolve_rule("lib/a.py", rules)["rule_id"], "generic")
        self.assertEqual(resolve_rule("lib/a.rs", rules)["rule_status"], "no_rule_match")

    def test_glob_double_star_and_basename(self):
        rules = [{"id": "wf", "pattern": ".github/workflows/**", "text": "w"},
                 {"id": "py", "pattern": "*.py", "text": "p"}]
        self.assertEqual(resolve_rule(".github/workflows/ci.yml", rules)["rule_id"], "wf")
        self.assertEqual(resolve_rule("a/b/c.py", rules)["rule_id"], "py")
        self.assertEqual(resolve_rule(".github/other.yml", rules)["rule_status"], "no_rule_match")

    def test_empty_and_all_excluded_never_clean(self):
        self.assertEqual(plan_review(req([]))["status"], "no_files")
        plan = plan_review(req([f("src/a.py", binary=True)]))
        self.assertEqual(plan["status"], "no_selected_files")
        self.assertEqual(plan["excluded"][0]["reason"], "binary")

    def test_garbage_named(self):
        self.assertEqual(plan_review("nope")["status"], "bad_input")
        self.assertEqual(plan_review(req([f("../escape.py")]))["field"], "files[0].path")
        self.assertEqual(plan_review(req([f("/abs.py")]))["status"], "bad_input")
        dup = plan_review(req([f("src/a.py"), f("src/a.py")]))
        self.assertIn("duplicate", dup["detail"])
        self.assertEqual(plan_review(req([f("src/a.py")], head_sha="zz"))["field"], "head_sha")
        bad_rule = plan_review(req([f("src/a.py")], rules=[{"id": "x"}]))
        self.assertEqual(bad_rule["field"], "rules")
        neg = plan_review(req([f("src/a.py", additions=-1)]))
        self.assertEqual(neg["status"], "bad_input")

    def test_group_key_sorted_paths(self):
        self.assertEqual(group_key(["b.py", "a.py"]), group_key(["a.py", "b.py"]))
        self.assertTrue(group_key(["a.py"]).endswith(":a.py"))


class AnchorTests(unittest.TestCase):
    def setUp(self):
        self.plan = plan_review(req([
            f("src/a.py", hunks=[{"new_start": 10, "lines": ["x = 1", "y = compute(x)", "return y"]}]),
            f("docs/b.md", hunks=[{"new_start": 1, "lines": ["sibling only line"]}]),
        ]))
        self.key = {p["paths"][0]: p["group_key"] for p in self.plan["packets"]}

    def comment(self, **kw):
        c = {"group_key": self.key["src/a.py"], "path": "src/a.py",
             "existing_code": "y = compute(x)", "content": "check compute"}
        c.update(kw)
        return c

    def test_anchor_exact_lines(self):
        out = anchor_comments(self.plan, [self.comment()], HEAD)
        self.assertEqual(out["status"], "anchored")
        self.assertEqual((out["anchored"][0]["start_line"], out["anchored"][0]["end_line"]), (11, 11))

    def test_anchor_multiline_and_diff_marker(self):
        out = anchor_comments(self.plan, [self.comment(existing_code="+y = compute(x)\n+return y")], HEAD)
        self.assertEqual((out["anchored"][0]["start_line"], out["anchored"][0]["end_line"]), (11, 12))

    def test_sibling_snippet_refused_not_relocated(self):
        out = anchor_comments(self.plan, [self.comment(existing_code="sibling only line")], HEAD)
        self.assertEqual(out["status"], "all_refused")
        self.assertEqual(out["refused"][0]["reason"], "anchor_not_found_in_packet")

    def test_path_outside_packet_refused(self):
        out = anchor_comments(self.plan, [self.comment(path="docs/b.md",
                                                       existing_code="sibling only line")], HEAD)
        self.assertEqual(out["refused"][0]["reason"], "path_outside_packet")

    def test_ambiguous_anchor_named(self):
        plan = plan_review(req([f("src/a.py", hunks=[
            {"new_start": 1, "lines": ["dup()", "mid", "dup()"]}])]))
        key = plan["packets"][0]["group_key"]
        out = anchor_comments(plan, [{"group_key": key, "path": "src/a.py",
                                      "existing_code": "dup()", "content": "x"}], HEAD)
        self.assertEqual(out["refused"][0]["reason"], "ambiguous_anchor")

    def test_stale_head_comments_refused(self):
        out = anchor_comments(self.plan, [self.comment()], "c" * 40)
        self.assertEqual(out["status"], "stale_head")
        self.assertEqual(out["anchored"], [])

    def test_empty_batch_and_bad_shape(self):
        self.assertEqual(anchor_comments(self.plan, [], HEAD)["status"], "no_comments")
        out = anchor_comments(self.plan, [{"path": "src/a.py"}], HEAD)
        self.assertEqual(out["refused"][0]["reason"], "bad_comment_shape")
        out = anchor_comments(self.plan, [self.comment(group_key="nope")], HEAD)
        self.assertEqual(out["refused"][0]["reason"], "unknown_group_key")


if __name__ == "__main__":
    unittest.main()
