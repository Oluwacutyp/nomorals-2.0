"""Semantic pin for the CI/measurement concurrency contract.

Queue root cause (2026-12-25 audit): ci.yml grouped every non-PR run
by github.run_id, so each wave push to main queued its own full suite
and exact-head PR runs waited behind dead main states.

Breaker F1/F2 (PR56): the first measurement expression keyed PR runs
``repo:branch`` but dispatch runs bare ``branch``, so cross-event
duplicates never shared a group — and the pinning test only
string-matched the expression, so it passed while the contract was
broken. This test therefore *evaluates* the group/cancel expressions
parsed out of the workflow files over an event matrix (a small
GitHub-expression evaluator: ``&&``/``||`` operand semantics,
``==``/``!=``, parentheses, string literals, ``format()`` and dotted
context names). Reverting to either broken expression turns it red.

Contract:
* ci push-to-main: one shared ``ci-main`` group, cancel false; the
  running suite completes, only the newest pending main survives.
* ci pull_request: per-PR group, superseded heads cancel.
* ci workflow_dispatch: own run_id group, never displaces main/PR.
* measurement same-repo PR + branch dispatch: one ``repo:branch``
  group, superseded duplicates cancel; fork PRs key on the fork
  repo and never collide with same-repo branches.
* measurement dispatch-on-main and push-to-main: distinct groups;
  push runs coalesce, never cancelled in progress.
"""

import re
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"
REPO = "Oluwacutyp/nomorals-2.0"


def _concurrency_exprs(name):
    lines = (WORKFLOWS / name).read_text(encoding="utf-8").splitlines()
    start = lines.index("concurrency:")
    block = {}
    for line in lines[start + 1:]:
        if line.startswith("  ") and ":" in line:
            key, value = line.strip().split(":", 1)
            block[key] = value.strip()
        elif line.strip():
            break
    return block["group"], block["cancel-in-progress"]


_TOKEN = re.compile(
    r"\s*(?:(?P<op>&&|\|\||==|!=|\(|\)|,)"
    r"|(?P<str>'[^']*')"
    r"|(?P<name>[A-Za-z_][A-Za-z0-9_.]*))")


def _tokens(expr):
    out, pos = [], 0
    while pos < len(expr):
        match = _TOKEN.match(expr, pos)
        assert match, f"unparseable expression at {expr[pos:]!r}"
        pos = match.end()
        kind = match.lastgroup
        out.append((kind, match.group(kind)))
    return out


class _Parser:
    def __init__(self, tokens, context):
        self.tokens, self.context, self.pos = tokens, context, 0

    def peek(self):
        if self.pos < len(self.tokens):
            return self.tokens[self.pos][1]
        return None

    def take(self, value=None):
        token = self.tokens[self.pos]
        assert value is None or token[1] == value, (value, token)
        self.pos += 1
        return token

    def parse(self):
        value = self.parse_or()
        assert self.pos == len(self.tokens), self.tokens[self.pos:]
        return value

    def parse_or(self):
        value = self.parse_and()
        while self.peek() == "||":
            self.take("||")
            right = self.parse_and()
            value = value if _truthy(value) else right
        return value

    def parse_and(self):
        value = self.parse_equality()
        while self.peek() == "&&":
            self.take("&&")
            right = self.parse_equality()
            value = right if _truthy(value) else value
        return value

    def parse_equality(self):
        value = self.parse_primary()
        while self.peek() in ("==", "!="):
            op = self.take()[1]
            right = self.parse_primary()
            equal = str(value).lower() == str(right).lower()
            value = equal if op == "==" else not equal
        return value

    def parse_primary(self):
        kind, text = self.take()
        if text == "(":
            value = self.parse_or()
            self.take(")")
            return value
        if kind == "str":
            return text[1:-1]
        if text == "format" and self.peek() == "(":
            self.take("(")
            args = [self.parse_or()]
            while self.peek() == ",":
                self.take(",")
                args.append(self.parse_or())
            self.take(")")
            result = str(args[0])
            for index, arg in enumerate(args[1:]):
                result = result.replace("{%d}" % index, str(arg))
            return result
        assert text in self.context, f"unknown context name {text}"
        return self.context[text]


def _truthy(value):
    return value not in (False, None, "", 0, "false")


def _evaluate(template, context):
    def replace(match):
        value = _Parser(_tokens(match.group(1).strip()),
                        context).parse()
        return str(value).lower() if isinstance(value, bool) \
            else str(value)
    return re.sub(r"\$\{\{(.*?)\}\}", replace, template)


def _event(event_name, ref, ref_name, run_id=1, head_ref="",
           head_repo=REPO):
    return {
        "github.event_name": event_name,
        "github.ref": ref,
        "github.ref_name": ref_name,
        "github.run_id": run_id,
        "github.head_ref": head_ref,
        "github.repository": REPO,
        "github.event.pull_request.head.repo.full_name": head_repo,
    }


def _group_cancel(workflow, context):
    group, cancel = _concurrency_exprs(workflow)
    return _evaluate(group, context), _evaluate(cancel, context)


def test_ci_push_to_main_coalesces_without_cancelling():
    first = _event("push", "refs/heads/main", "main", run_id=11)
    second = _event("push", "refs/heads/main", "main", run_id=12)
    group1, cancel1 = _group_cancel("ci.yml", first)
    group2, cancel2 = _group_cancel("ci.yml", second)
    assert group1 == group2 == "ci-main"
    assert cancel1 == cancel2 == "false"


def test_ci_pull_requests_are_per_pr_and_cancel_superseded():
    pr56 = _event("pull_request", "refs/pull/56/merge", "56/merge",
                  head_ref="anu/ci-main-concurrency")
    pr57 = _event("pull_request", "refs/pull/57/merge", "57/merge",
                  head_ref="other")
    group56, cancel56 = _group_cancel("ci.yml", pr56)
    group57, _cancel = _group_cancel("ci.yml", pr57)
    assert group56 != group57
    assert group56 != "ci-main"
    assert cancel56 == "true"


def test_ci_dispatch_never_displaces_main_or_pr():
    dispatch1 = _event("workflow_dispatch", "refs/heads/main", "main",
                       run_id=21)
    dispatch2 = _event("workflow_dispatch", "refs/heads/main", "main",
                       run_id=22)
    group1, cancel1 = _group_cancel("ci.yml", dispatch1)
    group2, _cancel = _group_cancel("ci.yml", dispatch2)
    assert group1 != group2
    assert group1 != "ci-main"
    assert cancel1 == "false"


def test_measurement_pr_and_branch_dispatch_share_one_group():
    branch = "anu/ci-main-concurrency"
    pr = _event("pull_request", "refs/pull/56/merge", "56/merge",
                head_ref=branch)
    dispatch = _event("workflow_dispatch", f"refs/heads/{branch}",
                      branch, run_id=31)
    pr_group, pr_cancel = _group_cancel("measurement.yml", pr)
    dispatch_group, dispatch_cancel = _group_cancel(
        "measurement.yml", dispatch)
    assert pr_group == dispatch_group
    assert pr_group.endswith(f"{REPO}:{branch}")
    assert pr_cancel == dispatch_cancel == "true"


def test_measurement_fork_pr_never_collides_with_same_repo_branch():
    branch = "anu/ci-main-concurrency"
    fork_pr = _event("pull_request", "refs/pull/56/merge", "56/merge",
                     head_ref=branch, head_repo="someone/nomorals-2.0")
    dispatch = _event("workflow_dispatch", f"refs/heads/{branch}",
                      branch, run_id=32)
    other_branch = _event("pull_request", "refs/pull/57/merge",
                          "57/merge", head_ref="other")
    fork_group, _c = _group_cancel("measurement.yml", fork_pr)
    dispatch_group, _c = _group_cancel("measurement.yml", dispatch)
    other_group, _c = _group_cancel("measurement.yml", other_branch)
    assert fork_group != dispatch_group
    assert fork_group != other_group


def test_measurement_push_and_dispatch_on_main_stay_distinct():
    push1 = _event("push", "refs/heads/main", "main", run_id=41)
    push2 = _event("push", "refs/heads/main", "main", run_id=42)
    dispatch = _event("workflow_dispatch", "refs/heads/main", "main",
                      run_id=43)
    pr_main = _event("pull_request", "refs/pull/58/merge", "58/merge",
                     head_ref="main")
    push_group1, push_cancel = _group_cancel("measurement.yml", push1)
    push_group2, _c = _group_cancel("measurement.yml", push2)
    dispatch_group, dispatch_cancel = _group_cancel(
        "measurement.yml", dispatch)
    pr_group, _c = _group_cancel("measurement.yml", pr_main)
    assert push_group1 == push_group2
    assert len({push_group1, dispatch_group, pr_group}) == 3
    assert push_cancel == dispatch_cancel == "false"
