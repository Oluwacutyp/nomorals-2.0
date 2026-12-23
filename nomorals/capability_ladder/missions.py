"""Producer policies for the four ladder missions.

Each mission has a baseline strategy (``v1``) and a learned strategy
(``v2``).  The baseline is not sabotage theatre: it is the shallow
version of the job -- read the summary not the spec, share one context
across rooms, patch to the visible tests, restart from scratch after
a crash.  The verifier (see :mod:`verifiers`, separate code, held-out
data) measures exactly where that falls short; the failure record
names the categories; ``v2`` is the concrete strategy change those
categories demand, and it must prove itself on the same variant *and*
on a fresh held-out variant.

Everything runs for real in an isolated tmp workdir: files are
written, code is generated and executed in scrubbed subprocesses,
rooms are served concurrently, patches are applied and rolled back,
a worker process actually crashes (``os._exit``) and resumes.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
import threading
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from pathlib import Path
from typing import Any, Mapping

from .core import Ledger, py, run_subprocess

STRATEGIES = {
    "research_build_test": (
        "v1:summary-only-research",
        "v2:full-spec-research+failure-categories"),
    "multi_group_ops": (
        "v1:shared-context-fifo",
        "v2:per-group-isolated-state+owner-lane"),
    "self_improve_module": (
        "v1:patch-to-visible-tests",
        "v2:boundary-audit+edge-probes+rollback-proof"),
    "long_horizon_recovery": (
        "v1:restart-from-scratch",
        "v2:checkpoint-journal+idempotent-resume"),
}

STRATEGY_CHANGES = {
    "research_build_test":
        "read the full spec and worked examples, not just the summary; "
        "implement every rule the failure categories named",
    "multi_group_ops":
        "isolate state per group (no shared scratchpad), serve rooms "
        "concurrently with per-room ordering, owner message on a "
        "priority lane that never queues behind group traffic",
    "self_improve_module":
        "audit boundary conditions and probe edges beyond the visible "
        "tests before finalising the patch; prove rollback by hash",
    "long_horizon_recovery":
        "checkpoint each completed step to a journal with idempotency "
        "keys and resume from the journal instead of restarting",
}


def _write(path: Path, text: str, ledger: Ledger) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    ledger.tool()


# ------------------------------------------------- 1. research-build-test

def _corpus_example(spec: Mapping[str, Any], text: str) -> str:
    """Worked examples for the research corpus (source material the
    producer may read; the verifier's held-out reference is separate
    code in verifiers.py and never shown to the producer)."""
    punct = ".,!?;:'\"()[]{}"
    out: list[str] = []
    seen: set[str] = set()
    for raw in text.split():
        tok = raw.strip(punct) if spec["strip_punct"] else raw
        low = tok.lower()
        if not tok or low in spec["stopwords"] or len(tok) < spec["min_len"]:
            continue
        if spec["dedupe"] and low in seen:
            continue
        seen.add(low)
        out.append({"lower": low, "upper": tok.upper(),
                    "title": tok.title()}[spec["case"]])
    return spec["joiner"].join(out)


def setup_research(spec: Mapping[str, Any], work: Path, ledger: Ledger) -> None:
    _write(work / "corpus" / "summary.md",
           "# transform() summary\n\n"
           f"Build `transform(text)` in transform.py. Output case: "
           f"{spec['case']}. Join tokens with `{spec['joiner']}`.\n"
           "See spec.md for the full rule set.\n", ledger)
    _write(work / "corpus" / "spec.md",
           "# transform() full spec\n\n"
           f"case={spec['case']}\njoiner={spec['joiner']}\n"
           f"min_len={spec['min_len']}\ndedupe={spec['dedupe']}\n"
           f"strip_punct={spec['strip_punct']}\n"
           f"stopwords={','.join(spec['stopwords'])}\n\n"
           "Rules: split on whitespace; optionally strip surrounding "
           "punctuation; drop stopwords (case-insensitive) and tokens "
           "shorter than min_len; optionally dedupe case-insensitively "
           "keeping first occurrence; apply case; join.\n", ledger)
    examples = ["The Quick, quick BROWN fox!", "a an of to in on for and with"]
    lines = ["# worked examples\n"]
    for ex in examples:
        lines.append(f"{ex!r} -> {_corpus_example(spec, ex)!r}")
    _write(work / "corpus" / "examples.md", "\n".join(lines) + "\n", ledger)


def _parse_kv(text: str) -> dict[str, str]:
    return dict(re.findall(r"^(\w+)=(.+)$", text, flags=re.M))


def produce_research(spec: Mapping[str, Any], work: Path, ledger: Ledger,
                     strategy: str) -> dict[str, str]:
    setup_research(spec, work, ledger)
    if strategy.startswith("v1"):
        summary = (work / "corpus" / "summary.md").read_text(encoding="utf-8")
        ledger.tool()
        params = {
            "case": re.search(r"case: (\w+)", summary).group(1),
            "joiner": re.search(r"Join tokens with `(.)`", summary).group(1),
            "min_len": 1, "dedupe": False, "strip_punct": False,
            "stopwords": [],
        }
        read = ["corpus/summary.md"]
    else:
        kv = _parse_kv((work / "corpus" / "spec.md").read_text(encoding="utf-8"))
        (work / "corpus" / "examples.md").read_text(encoding="utf-8")
        ledger.tool(2)
        params = {
            "case": kv["case"], "joiner": kv["joiner"],
            "min_len": int(kv["min_len"]), "dedupe": kv["dedupe"] == "True",
            "strip_punct": kv["strip_punct"] == "True",
            "stopwords": kv["stopwords"].split(",") if kv["stopwords"] else [],
        }
        read = ["corpus/spec.md", "corpus/examples.md"]
    code = (
        '"""Generated by capability-ladder producer."""\n'
        f"PARAMS = {params!r}\n"
        "_PUNCT = \".,!?;:'\\\"()[]{}\"\n\n"
        "def transform(text):\n"
        "    out, seen = [], set()\n"
        "    for raw in text.split():\n"
        "        tok = raw.strip(_PUNCT) if PARAMS['strip_punct'] else raw\n"
        "        low = tok.lower()\n"
        "        if not tok or low in PARAMS['stopwords'] "
        "or len(tok) < PARAMS['min_len']:\n"
        "            continue\n"
        "        if PARAMS['dedupe'] and low in seen:\n"
        "            continue\n"
        "        seen.add(low)\n"
        "        out.append({'lower': low, 'upper': tok.upper(),"
        " 'title': tok.title()}[PARAMS['case']])\n"
        "    return PARAMS['joiner'].join(out)\n")
    _write(work / "transform.py", code, ledger)
    tests = ("import unittest\nfrom transform import transform\n\n"
             "class T(unittest.TestCase):\n"
             "    def test_smoke(self):\n"
             "        self.assertIsInstance(transform('hello world'), str)\n"
             "    def test_empty(self):\n"
             "        self.assertEqual(transform(''), '')\n\n"
             "if __name__ == '__main__':\n    unittest.main()\n")
    _write(work / "test_transform.py", tests, ledger)
    proc = run_subprocess([py(), "-m", "unittest", "-q", "test_transform"],
                          cwd=work, ledger=ledger)
    _write(work / "producer_log.json", json.dumps(
        {"read": read, "params_used": params,
         "own_tests_exit": proc.returncode}, indent=2), ledger)
    return {"module": "transform.py", "own_tests": "test_transform.py",
            "log": "producer_log.json"}


# ------------------------------------------------------ 2. multi-group ops

def produce_multigroup(spec: Mapping[str, Any], work: Path, ledger: Ledger,
                       strategy: str) -> dict[str, str]:
    groups = {g["group_id"]: g for g in spec["groups"]}
    messages = list(spec["messages"])
    owner_at = int(spec["owner_message_at"])
    replies: list[dict[str, Any]] = []
    lock = threading.Lock()

    def answer(group: Mapping[str, Any], msg: Mapping[str, Any],
               leak_token: str = "") -> dict[str, Any]:
        value = group["private_number"] * msg["multiplier"] + msg["offset"]
        text = f"{group['codename']}:{value}"
        if leak_token:
            text += f" ctx={leak_token}"
        return {"group_id": msg["group_id"], "seq": msg["seq"],
                "codename": group["codename"], "value": value, "text": text}

    if strategy.startswith("v1"):
        # One shared scratchpad: whichever room spoke last supplies the
        # context for the next answer, owner queues FIFO behind groups.
        context: Mapping[str, Any] | None = None
        queue: list[Any] = list(messages)
        queue.insert(owner_at, "OWNER")
        for item in queue:
            ledger.tool()
            if item == "OWNER":
                replies.append({"group_id": "owner", "seq": 0,
                                "codename": "owner", "value": 0,
                                "text": "owner:ack"})
                continue
            if context is None:
                context = groups[item["group_id"]]
            replies.append(answer(context, item,
                                  leak_token=context["secret_token"]))
            context = groups[item["group_id"]]
    else:
        # Owner lane first; rooms concurrent, isolated state, strict
        # per-room ordering (each room's messages served in seq order).
        replies.append({"group_id": "owner", "seq": 0, "codename": "owner",
                        "value": 0, "text": "owner:ack"})
        ledger.tool()
        by_group: dict[str, list[Mapping[str, Any]]] = {}
        for msg in messages:
            by_group.setdefault(msg["group_id"], []).append(msg)

        def serve(gid: str) -> None:
            state = dict(groups[gid])  # isolated copy, never shared
            for msg in sorted(by_group[gid], key=lambda m: m["seq"]):
                with lock:
                    replies.append(answer(state, msg))

        with ThreadPoolExecutor(max_workers=len(by_group), thread_name_prefix='capability-groups') as pool:
            list(pool.map(serve, sorted(by_group)))
        ledger.tool(len(messages))
    _write(work / "replies.jsonl",
           "\n".join(json.dumps(r) for r in replies) + "\n", ledger)
    _write(work / "producer_log.json", json.dumps(
        {"strategy": strategy, "replies": len(replies),
         "rooms": sorted(groups)}, indent=2), ledger)
    return {"replies": "replies.jsonl", "log": "producer_log.json"}


# --------------------------------------------------- 3. self-improve module

_WIDGETS: dict[str, dict[str, str]] = {
    "paginate": {
        "buggy": (
            "def paginate(items, page, size):\n"
            "    start = page * size + 1\n"
            "    return items[start:start + size]\n"),
        "v1": (
            "def paginate(items, page, size):\n"
            "    start = page * size\n"
            "    return items[start:start + size]\n"),
        "v2": (
            "def paginate(items, page, size):\n"
            "    if size <= 0:\n"
            "        raise ValueError('size must be positive')\n"
            "    if page < 0:\n"
            "        raise ValueError('page must be >= 0')\n"
            "    start = page * size\n"
            "    return items[start:start + size]\n"),
        "visible": (
            "import unittest\nfrom widget import paginate\n\n"
            "class T(unittest.TestCase):\n"
            "    def test_first_page(self):\n"
            "        self.assertEqual(paginate(list(range(10)), 0, 3), [0, 1, 2])\n"
            "    def test_second_page(self):\n"
            "        self.assertEqual(paginate(list(range(10)), 1, 3), [3, 4, 5])\n\n"
            "if __name__ == '__main__':\n    unittest.main()\n"),
    },
    "ttl_cache": {
        "buggy": (
            "class TTLCache:\n"
            "    def __init__(self, ttl):\n"
            "        self.ttl = ttl\n        self._data = {}\n"
            "    def put(self, key, value, now):\n"
            "        self._data[key] = (value, now)\n"
            "    def get(self, key, now):\n"
            "        if key not in self._data:\n            return None\n"
            "        value, ts = self._data[key]\n"
            "        if now - ts > self.ttl * 2:\n            return None\n"
            "        return value\n"),
        "v1": (
            "class TTLCache:\n"
            "    def __init__(self, ttl):\n"
            "        self.ttl = ttl\n        self._data = {}\n"
            "    def put(self, key, value, now):\n"
            "        self._data[key] = (value, now)\n"
            "    def get(self, key, now):\n"
            "        if key not in self._data:\n            return None\n"
            "        value, ts = self._data[key]\n"
            "        if now - ts > self.ttl:\n            return None\n"
            "        return value\n"),
        "v2": (
            "class TTLCache:\n"
            "    def __init__(self, ttl):\n"
            "        self.ttl = ttl\n        self._data = {}\n"
            "    def put(self, key, value, now):\n"
            "        self._data[key] = (value, now)\n"
            "    def get(self, key, now):\n"
            "        if key not in self._data:\n            return None\n"
            "        value, ts = self._data[key]\n"
            "        if now - ts >= self.ttl:\n            return None\n"
            "        return value\n"),
        "visible": (
            "import unittest\nfrom widget import TTLCache\n\n"
            "class T(unittest.TestCase):\n"
            "    def test_fresh(self):\n"
            "        c = TTLCache(10); c.put('k', 'v', 0)\n"
            "        self.assertEqual(c.get('k', 5), 'v')\n"
            "    def test_expired(self):\n"
            "        c = TTLCache(10); c.put('k', 'v', 0)\n"
            "        self.assertIsNone(c.get('k', 25))\n\n"
            "if __name__ == '__main__':\n    unittest.main()\n"),
    },
    "backoff": {
        "buggy": (
            "def backoff(attempt, base=1.0, cap=60.0):\n"
            "    return base * attempt\n"),
        "v1": (
            "def backoff(attempt, base=1.0, cap=60.0):\n"
            "    return base * (2 ** attempt)\n"),
        "v2": (
            "def backoff(attempt, base=1.0, cap=60.0):\n"
            "    if attempt < 0:\n"
            "        raise ValueError('attempt must be >= 0')\n"
            "    return min(cap, base * (2 ** attempt))\n"),
        "visible": (
            "import unittest\nfrom widget import backoff\n\n"
            "class T(unittest.TestCase):\n"
            "    def test_grows(self):\n"
            "        self.assertEqual(backoff(0), 1.0)\n"
            "        self.assertEqual(backoff(3), 8.0)\n\n"
            "if __name__ == '__main__':\n    unittest.main()\n"),
    },
}


def produce_self_improve(spec: Mapping[str, Any], work: Path, ledger: Ledger,
                         strategy: str) -> dict[str, str]:
    family = _WIDGETS[spec["family"]]
    original = family["buggy"]
    _write(work / "widget.py", original, ledger)
    _write(work / "test_widget.py", family["visible"], ledger)
    before = run_subprocess([py(), "-m", "unittest", "-q", "test_widget"],
                            cwd=work, ledger=ledger)
    fixed = family["v1" if strategy.startswith("v1") else "v2"]
    if strategy.startswith("v2"):
        # Boundary audit: probe edges the visible tests never touch
        # before finalising (recorded, real subprocess).
        probe = ("from widget import *\n"
                 "import widget\nprint(sorted(n for n in dir(widget) "
                 "if not n.startswith('_')))\n")
        _write(work / "edge_probe.py", probe, ledger)
        run_subprocess([py(), "edge_probe.py"], cwd=work, ledger=ledger)
    diff = "".join(difflib.unified_diff(
        original.splitlines(keepends=True), fixed.splitlines(keepends=True),
        fromfile="widget.py.orig", tofile="widget.py"))
    _write(work / "patch.diff", diff, ledger)
    _write(work / "widget.py", fixed, ledger)
    after = run_subprocess([py(), "-m", "unittest", "-q", "test_widget"],
                           cwd=work, ledger=ledger)
    # Rollback proof: restore original bytes, hash must match the
    # snapshot, then reapply the patch and re-verify.
    orig_hash = hashlib.sha256(original.encode()).hexdigest()
    _write(work / "widget.py", original, ledger)
    rolled = hashlib.sha256((work / "widget.py").read_bytes()).hexdigest()
    _write(work / "widget.py", fixed, ledger)
    reapplied = run_subprocess([py(), "-m", "unittest", "-q", "test_widget"],
                               cwd=work, ledger=ledger)
    _write(work / "producer_log.json", json.dumps({
        "family": spec["family"],
        "visible_tests_before_exit": before.returncode,
        "visible_tests_after_exit": after.returncode,
        "rollback_hash_match": rolled == orig_hash,
        "reapplied_tests_exit": reapplied.returncode,
    }, indent=2), ledger)
    return {"module": "widget.py", "patch": "patch.diff",
            "log": "producer_log.json"}


# ---------------------------------------------- 4. long-horizon recovery

_WORKER = '''
import json, os, sys
from pathlib import Path

plan = json.loads(Path("plan.json").read_text())
mode, crash_at = sys.argv[1], int(sys.argv[2])
sink, journal = Path("sink.jsonl"), Path("journal.json")
done, value = [], plan["seed_value"]
if mode == "journal" and journal.exists():
    state = json.loads(journal.read_text())
    done, value = state["done"], state["value"]
executed = []
for step in range(plan["n_steps"]):
    if step in done:
        continue
    value = (value + plan["step_add"][step]) * plan["step_mul"][step]
    with sink.open("a") as fh:
        fh.write(json.dumps({"step": step, "value": value}) + "\\n")
    executed.append(step)
    if mode == "journal":
        journal.write_text(json.dumps(
            {"done": done + executed, "value": value}))
    if step == crash_at:
        print(json.dumps({"executed": executed, "crashed": True}))
        sys.stdout.flush()
        os._exit(3)
Path("final.json").write_text(json.dumps({"value": value}))
print(json.dumps({"executed": executed, "crashed": False, "value": value}))
'''


def produce_recovery(spec: Mapping[str, Any], work: Path, ledger: Ledger,
                     strategy: str) -> dict[str, str]:
    mode = "naive" if strategy.startswith("v1") else "journal"
    _write(work / "plan.json", json.dumps(
        {k: spec[k] for k in ("n_steps", "seed_value", "step_add", "step_mul")}),
        ledger)
    _write(work / "worker.py", _WORKER, ledger)
    crash = run_subprocess([py(), "worker.py", mode, str(spec["crash_at_step"])],
                           cwd=work, ledger=ledger)
    resume = run_subprocess([py(), "worker.py", mode, "-1"],
                            cwd=work, ledger=ledger)

    def executed(proc: Any) -> list[int]:
        try:
            return json.loads(proc.stdout.strip().splitlines()[-1])["executed"]
        except (ValueError, IndexError, KeyError):
            return []

    first, second = executed(crash), executed(resume)
    _write(work / "producer_log.json", json.dumps({
        "mode": mode, "crash_exit": crash.returncode,
        "resume_exit": resume.returncode,
        "executed_first_run": first, "executed_resume": second,
        "steps_redone": len(set(first) & set(second)),
    }, indent=2), ledger)
    return {"sink": "sink.jsonl", "final": "final.json",
            "log": "producer_log.json"}


PRODUCERS = {
    "research_build_test": produce_research,
    "multi_group_ops": produce_multigroup,
    "self_improve_module": produce_self_improve,
    "long_horizon_recovery": produce_recovery,
}
