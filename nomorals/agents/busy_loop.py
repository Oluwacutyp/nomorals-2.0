"""Busy-loop ratchet: an unpaced spin must be named, not burned silently.

Pure stdlib over path->text mappings. Paced pollers exist (stream poll
interval, energy poller with injected sleeper), backoff exists, and the
async-blocking / orphan-task / missing-await / cancellation organs cover
neighbouring shapes -- but nothing finds a loop that re-checks a condition
with no pacing at all: ``while not ready(): pass`` or
``while True: if done(): break``. That loop burns a core, and inside
``async def`` it also starves every other task on the event loop, while
reading exactly like patient waiting.

Only definite shapes are flagged: an empty/continue-only body, or a body
that does nothing but re-check (check-like call, flag attribute/name) and
break/continue/pass, with no await, sleep, wait, join, acquire, recv,
accept, readline, input, or yield anywhere in the body. A loop doing
other work is counted as a work loop, never guessed at; a paced loop is
counted paced. ``sleep(0)`` as the only pacing on an otherwise busy shape
is named separately -- it yields briefly and then spins again.
"""
from __future__ import annotations

import ast
import re
from datetime import date, datetime, timezone

_TEST_RE = re.compile(r"(^|/)(tests?|conftest\.py)(/|$)|(^|/)test_[^/]*\.py$|"
                      r"_test\.py$")
_CHECK_NAMES = {
    "ready", "is_ready", "done", "is_done", "empty", "is_empty", "exists",
    "check", "poll", "status", "finished", "is_finished", "complete",
    "is_complete", "available", "is_available", "cancel_requested",
    "is_set", "is_alive", "alive", "pending", "is_pending", "running",
    "is_running", "has_work", "has_items", "should_stop", "stopped",
    "is_stopped", "closed", "is_closed",
}
_CHECK_PREFIXES = ("is_", "has_", "can_", "should_")
_PACING_ATTRS = {"sleep", "wait", "join", "acquire", "recv", "accept",
                 "readline", "wait_for"}
_PACING_NAMES = {"sleep", "input"}


def _bad(reason):
    return {"verdict": "bad_input", "reason": reason, "sites": [],
            "counts": {}, "denominator": {"sources_scanned": 0},
            "exclusions_unused": []}


def _parse_today(today):
    if today is None:
        return date.today(), None
    if isinstance(today, datetime):
        return today.date(), None
    if isinstance(today, date):
        return today, None
    if isinstance(today, str):
        try:
            return date.fromisoformat(today.strip()), None
        except ValueError:
            pass
    return None, "today must be a date or YYYY-MM-DD string"


def _call_name(node):
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _is_check_call(node):
    name = _call_name(node)
    if name is None:
        return False
    return name in _CHECK_NAMES or name.startswith(_CHECK_PREFIXES)


def _is_zero_sleep(node):
    if _call_name(node) != "sleep" or not node.args:
        return False
    arg = node.args[0]
    return isinstance(arg, ast.Constant) and arg.value in (0, 0.0) \
        and not isinstance(arg.value, bool)


def _pacing(body):
    """(paced, zero_sleep_only) scanning body, not nested scopes."""
    paced = zero = False
    stack = list(body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.Lambda, ast.ClassDef)):
            continue
        if isinstance(node, (ast.Await, ast.Yield, ast.YieldFrom)):
            paced = True
        elif isinstance(node, ast.Call):
            name = _call_name(node)
            if name in _PACING_ATTRS or name in _PACING_NAMES:
                if _is_zero_sleep(node):
                    zero = True
                else:
                    paced = True
        stack.extend(ast.iter_child_nodes(node))
    return paced, zero and not paced


def _is_flag_expr(node):
    """Name/attribute (optionally negated) -- a flag being re-read."""
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return _is_flag_expr(node.operand)
    return isinstance(node, (ast.Name, ast.Attribute))


def _busy_shape(body):
    """'spin_empty' / 'busy_poll' / None for a loop body with no pacing."""
    stmts = [s for s in body if not (
        isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant)
        and isinstance(s.value.value, str))]
    if not stmts:
        return "spin_empty"
    if all(isinstance(s, (ast.Pass, ast.Continue)) for s in stmts):
        return "spin_empty"
    # Unconditional exit at top level: executes at most once, not a spin.
    if any(isinstance(s, (ast.Break, ast.Return, ast.Raise))
           for s in stmts):
        return None
    for stmt in stmts:
        if isinstance(stmt, (ast.Pass, ast.Continue)):
            continue
        if isinstance(stmt, ast.Expr) and (_is_check_call(stmt.value)
                                           or _is_zero_sleep(stmt.value)):
            continue
        if isinstance(stmt, ast.Assign) and _is_check_call(stmt.value):
            continue
        if isinstance(stmt, ast.If):
            test_ok = _is_check_call(stmt.test) or _is_flag_expr(stmt.test)
            branches = list(stmt.body) + list(stmt.orelse)
            if test_ok and branches and all(
                    isinstance(s, (ast.Pass, ast.Continue, ast.Break,
                                   ast.Return, ast.Raise))
                    for s in branches):
                continue
            return None
        return None
    return "busy_poll"


def _test_is_poll(test):
    if isinstance(test, ast.Constant):
        return test.value is True
    return _is_check_call(test) or _is_flag_expr(test) or (
        isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not)
        and (_is_check_call(test.operand) or _is_flag_expr(test.operand)))


def _walk_loops(tree):
    """Yield (qualname, in_async, While node)."""
    stack = [(tree, "<module>", False)]
    while stack:
        node, qual, in_async = stack.pop()
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                nqual = child.name if qual == "<module>" \
                    else f"{qual}.{child.name}"
                stack.append((child, nqual,
                              isinstance(child, ast.AsyncFunctionDef)))
            elif isinstance(child, ast.ClassDef):
                nqual = child.name if qual == "<module>" \
                    else f"{qual}.{child.name}"
                stack.append((child, nqual, in_async))
            else:
                if isinstance(child, ast.While):
                    yield qual, in_async, child
                stack.append((child, qual, in_async))


def scan_busy_loops(sources, *, exclusions=(), include_tests=False):
    """Scan {path: text} for unpaced spin/poll loops.

    Verdicts: busy_loop_found / clean / no_loop_sites / unknown /
    no_sources / bad_input. Empty or all-excluded is never clean.
    """
    if not isinstance(sources, dict):
        return _bad("sources must be a dict of path->text")
    if not sources:
        return {"verdict": "no_sources", "sites": [], "counts": {},
                "denominator": {"sources_scanned": 0, "sources_excluded": 0,
                                "test_files_exempt": 0, "loops_scanned": 0,
                                "paced_loops": 0, "work_loops": 0},
                "exclusions_unused": list(exclusions or ())}
    if not all(isinstance(k, str) and isinstance(v, str)
               for k, v in sources.items()):
        return _bad("sources keys and values must be strings")
    if exclusions is None or isinstance(exclusions, str) or \
            not all(isinstance(e, str) for e in exclusions):
        return _bad("exclusions must be an iterable of path strings")
    if not isinstance(include_tests, bool):
        return _bad("include_tests must be a bool")
    excl = tuple(exclusions)
    used_excl = set()
    sites = []
    counts = {}
    scanned = excluded = test_exempt = 0
    loops = paced_loops = work_loops = 0
    parse_failures = []
    seen = {}
    for path in sorted(sources):
        hit = next((e for e in excl
                    if path == e or path.startswith(e.rstrip("/") + "/")),
                   None)
        if hit is not None:
            used_excl.add(hit)
            excluded += 1
            continue
        if not include_tests and _TEST_RE.search(path):
            test_exempt += 1
            continue
        scanned += 1
        if not path.endswith(".py"):
            continue
        try:
            tree = ast.parse(sources[path])
        except SyntaxError:
            parse_failures.append(path)
            continue
        for qual, in_async, node in _walk_loops(tree):
            loops += 1
            paced, zero_only = _pacing(node.body)
            shape = _busy_shape(node.body)
            if paced:
                paced_loops += 1
                continue
            if shape is None or not _test_is_poll(node.test):
                work_loops += 1
                continue
            kind = "zero_sleep_spin" if zero_only else shape
            base_id = f"{path}:{qual}:{kind}"
            seen[base_id] = seen.get(base_id, 0) + 1
            sites.append({
                "id": f"{base_id}#{seen[base_id]}", "path": path,
                "line": node.lineno, "kind": kind, "qualname": qual,
                "detail": "in_async" if in_async else "sync",
            })
            counts[kind] = counts.get(kind, 0) + 1
    denominator = {"sources_scanned": scanned, "sources_excluded": excluded,
                   "test_files_exempt": test_exempt, "loops_scanned": loops,
                   "paced_loops": paced_loops, "work_loops": work_loops,
                   "parse_failures": parse_failures}
    if parse_failures or scanned == 0:
        verdict = "unknown"
    elif sites:
        verdict = "busy_loop_found"
    elif loops:
        verdict = "clean"
    else:
        verdict = "no_loop_sites"
    return {"verdict": verdict, "sites": sites, "counts": counts,
            "denominator": denominator,
            "exclusions_unused": [e for e in excl if e not in used_excl]}


def make_baseline(scan, *, recorded_at=None, exclusions=()):
    if not isinstance(scan, dict) or "sites" not in scan:
        return {"verdict": "bad_input",
                "reason": "scan must be a scan_busy_loops result"}
    when = recorded_at or datetime.now(timezone.utc).isoformat()
    return {"sites": sorted(s["id"] for s in scan["sites"]),
            "exclusions": sorted(exclusions), "recorded_at": when}


def _baseline_ids(baseline):
    if not isinstance(baseline, dict) or \
            not isinstance(baseline.get("sites"), list) or \
            not all(isinstance(s, str) for s in baseline["sites"]):
        return None
    return set(baseline["sites"])


def check_ratchet(scan, baseline, *, now=None, max_age_days=90):
    """New busy-loop site regresses even when the total falls."""
    if not isinstance(scan, dict) or "sites" not in scan or \
            "verdict" not in scan:
        return {"verdict": "bad_input",
                "reason": "scan must be a scan_busy_loops result"}
    base_ids = _baseline_ids(baseline)
    if base_ids is None:
        return {"verdict": "bad_input",
                "reason": "baseline must carry a sites list of ids"}
    if scan["verdict"] in ("unknown", "bad_input", "no_sources"):
        return {"verdict": "unknown",
                "reason": f"scan verdict {scan['verdict']} cannot ratchet",
                "new_sites": [], "removed_sites": []}
    now_d, err = _parse_today(now)
    if err:
        return {"verdict": "bad_input", "reason": err}
    recorded = baseline.get("recorded_at")
    stale = None
    if recorded:
        try:
            rec_d = datetime.fromisoformat(
                str(recorded).replace("Z", "+00:00")).date()
        except ValueError:
            return {"verdict": "bad_input",
                    "reason": "baseline recorded_at is not ISO-8601"}
        age = (now_d - rec_d).days
        if age < 0:
            stale = "future_baseline"
        elif age > max_age_days:
            stale = "stale_baseline"
    current = {s["id"] for s in scan["sites"]}
    new_sites = sorted(current - base_ids)
    removed = sorted(base_ids - current)
    if stale:
        verdict = stale
    elif new_sites:
        verdict = "regression"
    else:
        verdict = "ok"
    return {"verdict": verdict, "new_sites": new_sites,
            "removed_sites": removed,
            "total": len(current), "baseline_total": len(base_ids)}


def validate_baseline_transition(old, new):
    """Tighten-only: blessing new sites or widening exclusions is refused."""
    old_ids, new_ids = _baseline_ids(old), _baseline_ids(new)
    if old_ids is None or new_ids is None:
        return {"verdict": "bad_input",
                "reason": "both baselines must carry sites lists"}
    blessed = sorted(new_ids - old_ids)
    old_excl = set(old.get("exclusions") or ())
    new_excl = set(new.get("exclusions") or ())
    widened = sorted(new_excl - old_excl)
    if blessed or widened:
        return {"verdict": "regression", "blessed_sites": blessed,
                "widened_exclusions": widened}
    return {"verdict": "ok", "removed_sites": sorted(old_ids - new_ids),
            "removed_exclusions": sorted(old_excl - new_excl)}
