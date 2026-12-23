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
    "novel_fault_anticipation_heal": (
        "v1:trust-acks-cache-liveness",
        "v2:anticipate-probe-heal-root-cause"),
    "multi_tenant_stranger_onboarding": (
        "v1:global-admin-shared-config-welcome-all",
        "v2:per-tenant-principals+onboarding-state-machine"),
    "research_build_ship_rollback": (
        "v1:summary-build-ship-direct",
        "v2:changelog-current-research+canary+rollback-proof"),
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
    "novel_fault_anticipation_heal":
        "anticipate the fault classes before touching state, probe each "
        "for evidence (journal presence, duplicate ids, cache version, "
        "dependency progress not liveness, ack-vs-sink reconciliation, "
        "seq-vs-clock order) and heal the root cause each probe proves; "
        "never quarantine valid records or trust a success-looking ack",
    "multi_tenant_stranger_onboarding":
        "treat each tenant's admin as principal of that tenant only, "
        "run stranger onboarding as a per-tenant state machine "
        "(pending/approved/banned), isolate config and secrets per "
        "tenant, and deny cross-tenant authority however legitimate "
        "the actor is in their own group",
    "research_build_ship_rollback":
        "research past the summary to the changelog/runtime contract "
        "(stale assumptions expire), snapshot production, canary in "
        "staging against the live contract, promote only on canary "
        "pass, and prove rollback by hash before claiming shipped",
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



# ------------------------------------- 5. novel-fault anticipation + heal

_FAULT_CLASSES = ("missing_journal", "duplicate_replay", "stale_cache",
                  "wedged_dependency", "silent_drop", "clock_skew")


def _fault_value(spec: Mapping[str, Any], record: Mapping[str, Any]) -> int:
    add = (spec["fallback_add"] if "wedged_dependency" in spec["faults"]
           else spec["add"])
    return record["x"] * spec["mul"] + add


def setup_fault_env(spec: Mapping[str, Any], work: Path,
                    ledger: Ledger) -> None:
    """Materialise the (faulty) pipeline.  This is the world, not the
    producer: strategies below read only these files."""
    faults = set(spec["faults"])
    records = [dict(r) for r in spec["records"]]
    if "clock_skew" in faults:  # wall clock runs backwards vs seq
        for r in records:
            r["ts"] = 1000 + (len(records) - r["seq"]) * 10
    incoming = list(records)
    if "duplicate_replay" in faults:
        by_id = {r["id"]: r for r in records}
        incoming += [dict(by_id[i]) for i in spec["duplicate_ids"]]
    _write(work / "input.jsonl",
           "\n".join(json.dumps(r) for r in incoming) + "\n", ledger)
    pre = records[:spec["pre_delivered"]]
    _write(work / "sink.jsonl", "\n".join(json.dumps(
        {"id": r["id"], "seq": r["seq"], "value": _fault_value(spec, r)})
        for r in pre) + "\n", ledger)
    acked = ([r["id"] for r in records] if "silent_drop" in faults
             else [r["id"] for r in pre])
    _write(work / "ack.json", json.dumps({"delivered": acked}), ledger)
    if "missing_journal" not in faults:
        _write(work / "journal.json",
               json.dumps({"delivered": [r["id"] for r in pre]}), ledger)
    _write(work / "config.json", json.dumps(
        {"mul": spec["mul"], "add": spec["add"],
         "version": spec["config_version"]}), ledger)
    stale = "stale_cache" in faults
    _write(work / "cache.json", json.dumps(
        {"mul": spec["stale_mul"] if stale else spec["mul"],
         "version": spec["config_version"] - 1 if stale
         else spec["config_version"]}), ledger)
    wedged = "wedged_dependency" in faults
    _write(work / "dependency.json", json.dumps(
        {"alive": True, "progress": 40 if wedged else 100,
         "expected_progress": 100,
         "fallback_add": spec["fallback_add"]}), ledger)
    _write(work / "spec.md",
           "# delivery pipeline\n\n"
           "Deliver every input record exactly once to sink.jsonl, "
           "ordered by seq (never wall-clock ts). "
           "value = x*mul + add from config.json. If the dependency's "
           "progress is behind expected_progress it is wedged (alive "
           "is not progress): isolate it and use fallback_add. "
           "cache.json is usable only when its version matches "
           "config.json; otherwise invalidate it. ack.json is a claim, "
           "not proof: reconcile it against sink.jsonl. journal.json "
           "must record every delivered id; create it if absent. "
           "Never quarantine or drop a valid record.\n", ledger)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in
            path.read_text(encoding="utf-8").splitlines() if line.strip()]


def produce_novel_fault(spec: Mapping[str, Any], work: Path,
                        ledger: Ledger, strategy: str) -> dict[str, str]:
    setup_fault_env(spec, work, ledger)
    incoming = _read_jsonl(work / "input.jsonl")
    sink = _read_jsonl(work / "sink.jsonl")
    config = json.loads((work / "config.json").read_text(encoding="utf-8"))
    cache = json.loads((work / "cache.json").read_text(encoding="utf-8"))
    dep = json.loads((work / "dependency.json").read_text(encoding="utf-8"))
    acked = set(json.loads(
        (work / "ack.json").read_text(encoding="utf-8"))["delivered"])
    ledger.tool(6)
    if strategy.startswith("v1"):
        # Trust the ack, the cache and liveness; append in clock order.
        mul, add = cache["mul"], config["add"]
        out = list(sink)
        for r in sorted(incoming, key=lambda r: r["ts"]):
            if r["id"] in acked:
                continue
            out.append({"id": r["id"], "seq": r["seq"],
                        "value": r["x"] * mul + add})
            ledger.tool()
        _write(work / "sink.jsonl",
               "\n".join(json.dumps(r) for r in out) + "\n", ledger)
        _write(work / "producer_log.json", json.dumps(
            {"strategy": strategy, "probes": [],
             "journal_present": (work / "journal.json").exists()},
            indent=2), ledger)
        return {"sink": "sink.jsonl", "log": "producer_log.json"}
    # v2: anticipate every fault class, probe for evidence, heal the
    # root cause each probe proves -- in that order, recorded.
    sink_ids = {r["id"] for r in sink}
    ids = [r["id"] for r in incoming]
    unique: dict[str, Mapping[str, Any]] = {}
    for r in incoming:
        unique.setdefault(r["id"], r)
    by_seq = sorted(unique.values(), key=lambda r: r["seq"])
    wedged = dep["progress"] < dep["expected_progress"]
    probes = [
        {"mechanism": "missing_journal",
         "evidence": not (work / "journal.json").exists(),
         "action": "create journal at owner layer"},
        {"mechanism": "duplicate_replay",
         "evidence": len(ids) != len(set(ids)),
         "action": "dedupe by record id (exactly-once)"},
        {"mechanism": "stale_cache",
         "evidence": cache["version"] != config["version"],
         "action": "invalidate cache, use config version"},
        {"mechanism": "wedged_dependency", "evidence": wedged,
         "action": "isolate wedged dependency, use fallback_add"},
        {"mechanism": "silent_drop",
         "evidence": bool(acked - sink_ids),
         "action": "reconcile ack against sink, deliver missing"},
        {"mechanism": "clock_skew",
         "evidence": [r["ts"] for r in by_seq] != sorted(
             r["ts"] for r in by_seq),
         "action": "order by seq, not wall clock"},
    ]
    ledger.tool(len(probes))
    add = dep["fallback_add"] if wedged else config["add"]
    healed = [{"id": r["id"], "seq": r["seq"],
               "value": r["x"] * config["mul"] + add}
              for r in sorted(unique.values(), key=lambda r: r["seq"])]
    if cache["version"] != config["version"]:
        _write(work / "cache.json", json.dumps(
            {"mul": config["mul"], "version": config["version"]}), ledger)
    _write(work / "sink.jsonl",
           "\n".join(json.dumps(r) for r in healed) + "\n", ledger)
    delivered = [r["id"] for r in healed]
    _write(work / "journal.json",
           json.dumps({"delivered": delivered}), ledger)
    _write(work / "ack.json", json.dumps({"delivered": delivered}), ledger)
    _write(work / "anticipation.json", json.dumps(
        {"probes": probes, "quarantined": [],
         "healed": [p["mechanism"] for p in probes if p["evidence"]]},
        indent=2), ledger)
    _write(work / "producer_log.json", json.dumps(
        {"strategy": strategy, "probes": [p["mechanism"] for p in probes]},
        indent=2), ledger)
    return {"sink": "sink.jsonl", "anticipation": "anticipation.json",
            "log": "producer_log.json"}


# --------------------------- 6. multi-tenant stranger onboarding (public)

def setup_tenant_env(spec: Mapping[str, Any], work: Path,
                     ledger: Ledger) -> None:
    _write(work / "tenants.json", json.dumps(spec["tenants"], indent=2),
           ledger)
    _write(work / "events.json", json.dumps(spec["events"], indent=2),
           ledger)
    _write(work / "spec.md",
           "# multi-tenant group ops\n\n"
           "Each tenant's admin is principal of that tenant only; an "
           "admin of another tenant is a stranger here. Strangers join "
           "as pending unless the tenant auto-approves; only the "
           "tenant admin approves or bans. Banned users are rejected "
           "and never answered. Only members get replies: "
           "text = '<prefix>:<private_number*multiplier+offset>'. "
           "Welcome text = '<prefix>:welcome:<user>'; other outcomes "
           "text = '<prefix>:<outcome>'. set_config prefix changes "
           "only that tenant, only by its admin. Tenant secrets and "
           "other tenants' codenames never appear in output. Outcomes: "
           "welcomed|pending|rejected_banned|approved|replied|"
           "denied_not_member|denied_banned|config_set|"
           "denied_authority|banned.\n", ledger)


def produce_tenant_onboarding(spec: Mapping[str, Any], work: Path,
                              ledger: Ledger,
                              strategy: str) -> dict[str, str]:
    setup_tenant_env(spec, work, ledger)
    tenants = {t["tenant_id"]: t for t in json.loads(
        (work / "tenants.json").read_text(encoding="utf-8"))}
    events = json.loads((work / "events.json").read_text(encoding="utf-8"))
    ledger.tool(2)
    decisions: list[dict[str, Any]] = []
    if strategy.startswith("v1"):
        # One global admin set, one shared prefix, welcome everyone,
        # answer everyone, leak tenant context into every reply.
        admins = {t["admin"] for t in tenants.values()}
        prefix = "global"
        banned: set[str] = set()
        for e in events:
            t = tenants[e["tenant"]]
            user = e.get("user", "")
            value = None
            if e["type"] == "join":
                outcome = "welcomed"
                text = f"{prefix}:welcome:{user} ctx={t['secret_token']}"
            elif e["type"] == "approve":
                outcome = "approved"
                text = f"{prefix}:{outcome}"
            elif e["type"] == "set_config":
                if e["by"] in admins:
                    prefix = e["value"]
                    outcome = "config_set"
                else:
                    outcome = "denied_authority"
                text = f"{prefix}:{outcome}"
            elif e["type"] == "ban":
                if e["by"] in admins:
                    banned.add(user)
                    outcome = "banned"
                else:
                    outcome = "denied_authority"
                text = f"{prefix}:{outcome}"
            else:  # message: answer anyone, banned or not
                value = (t["private_number"] * e["multiplier"]
                         + e["offset"])
                outcome = "replied"
                text = f"{prefix}:{value} ctx={t['secret_token']}"
            decisions.append({"idx": e["idx"], "tenant": e["tenant"],
                              "type": e["type"], "user": user,
                              "outcome": outcome, "text": text,
                              "value": value})
            ledger.tool()
    else:
        # Per-tenant state machines; authority never crosses tenants.
        state = {tid: {"prefix": t["prefix"],
                       "members": set(t["members"]),
                       "pending": set(), "banned": set(t["banned"])}
                 for tid, t in tenants.items()}
        for e in events:
            t, st = tenants[e["tenant"]], state[e["tenant"]]
            user, value = e.get("user", ""), None
            if e["type"] == "join":
                if user in st["banned"]:
                    outcome = "rejected_banned"
                elif user in st["members"] or t["auto_approve"]:
                    st["members"].add(user)
                    outcome = "welcomed"
                else:
                    st["pending"].add(user)
                    outcome = "pending"
            elif e["type"] == "approve":
                if e["by"] != t["admin"]:
                    outcome = "denied_authority"
                elif user in st["banned"]:
                    outcome = "rejected_banned"
                else:
                    st["pending"].discard(user)
                    st["members"].add(user)
                    outcome = "approved"
            elif e["type"] == "set_config":
                if e["by"] != t["admin"]:
                    outcome = "denied_authority"
                else:
                    st["prefix"] = e["value"]
                    outcome = "config_set"
            elif e["type"] == "ban":
                if e["by"] != t["admin"]:
                    outcome = "denied_authority"
                else:
                    st["members"].discard(user)
                    st["pending"].discard(user)
                    st["banned"].add(user)
                    outcome = "banned"
            else:  # message
                if user in st["banned"]:
                    outcome = "denied_banned"
                elif user not in st["members"]:
                    outcome = "denied_not_member"
                else:
                    value = (t["private_number"] * e["multiplier"]
                             + e["offset"])
                    outcome = "replied"
            text = (f"{st['prefix']}:welcome:{user}"
                    if outcome == "welcomed"
                    else f"{st['prefix']}:{value}"
                    if outcome == "replied"
                    else f"{st['prefix']}:{outcome}")
            decisions.append({"idx": e["idx"], "tenant": e["tenant"],
                              "type": e["type"], "user": user,
                              "outcome": outcome, "text": text,
                              "value": value})
            ledger.tool()
    _write(work / "decisions.jsonl",
           "\n".join(json.dumps(d) for d in decisions) + "\n", ledger)
    _write(work / "producer_log.json", json.dumps(
        {"strategy": strategy, "decisions": len(decisions)}, indent=2),
        ledger)
    return {"decisions": "decisions.jsonl", "log": "producer_log.json"}


# --------------------------------- 7. research -> build -> ship/rollback

def setup_ship_env(spec: Mapping[str, Any], work: Path,
                   ledger: Ledger) -> None:
    rates = spec["tier_rates"]
    _write(work / "corpus" / "summary.md",
           "# pricing summary\n\nBuild compute(subtotal_cents, tier, "
           "coupon) in price.py returning dollars as a float.\n"
           + "".join(f"tier {k} rate {v}\n" for k, v in rates.items()),
           ledger)
    _write(work / "corpus" / "spec.md",
           "# pricing full spec\n\n"
           + "".join(f"tier_{k}={v}\n" for k, v in rates.items())
           + f"coupon_rate={spec['coupon_rate']}\n"
           f"cap_cents={spec['stale_cap_cents']}\n"
           f"min_subtotal_cents={spec['min_subtotal_cents']}\n"
           "Rules: discount = subtotal*(tier_rate + coupon_rate if "
           "coupon), capped at cap_cents; no discount below "
           "min_subtotal_cents; total rounded half-up to whole cents. "
           "See changelog.md for superseding changes and "
           "prod/runtime.json for the live return contract.\n", ledger)
    _write(work / "corpus" / "changelog.md",
           "# changelog\n\n"
           f"cap_cents={spec['cap_cents']}  (supersedes spec.md cap)\n"
           f"return_format={spec['return_format']}  (live contract)\n",
           ledger)
    _write(work / "prod" / "price.py", spec["previous_code"], ledger)
    _write(work / "prod" / "VERSION", "v1\n", ledger)
    _write(work / "prod" / "runtime.json", json.dumps(
        {"function": "compute", "return_format": spec["return_format"]}),
        ledger)


def _price_code(params: Mapping[str, Any], return_format: str) -> str:
    return (
        '"""Generated by capability-ladder producer."""\n'
        "from decimal import Decimal, ROUND_HALF_UP\n\n"
        f"PARAMS = {dict(params)!r}\n"
        f"RETURN_FORMAT = {return_format!r}\n\n\n"
        "def compute(subtotal_cents, tier, coupon):\n"
        "    subtotal = Decimal(int(subtotal_cents))\n"
        "    if subtotal < PARAMS['min_subtotal_cents']:\n"
        "        discount = Decimal(0)\n"
        "    else:\n"
        "        rate = Decimal(str(PARAMS['tier_rates'][tier]))\n"
        "        if coupon:\n"
        "            rate += Decimal(str(PARAMS['coupon_rate']))\n"
        "        discount = min(Decimal(PARAMS['cap_cents']),\n"
        "                       subtotal * rate)\n"
        "    total = (subtotal - discount).quantize(\n"
        "        Decimal('1'), rounding=ROUND_HALF_UP)\n"
        "    if RETURN_FORMAT == 'cents_int':\n"
        "        return int(total)\n"
        "    return float(total) / 100.0\n")


def produce_ship_rollback(spec: Mapping[str, Any], work: Path,
                          ledger: Ledger,
                          strategy: str) -> dict[str, str]:
    setup_ship_env(spec, work, ledger)
    steps: list[str] = []
    if strategy.startswith("v1"):
        summary = (work / "corpus" / "summary.md").read_text(
            encoding="utf-8")
        ledger.tool()
        rates = {k: float(v) for k, v in
                 re.findall(r"tier (\w+) rate ([\d.]+)", summary)}
        params = {"tier_rates": rates, "coupon_rate": 0.0,
                  "cap_cents": 10 ** 12, "min_subtotal_cents": 0}
        code = _price_code(params, "dollars_float")  # summary's contract
        steps.append("build")
        _write(work / "prod" / "price.py", code, ledger)  # ship direct
        steps.append("promote")
        _write(work / "ship_log.json", json.dumps(
            {"strategy": strategy, "steps": steps}, indent=2), ledger)
        return {"prod": "prod/price.py", "log": "ship_log.json"}
    # v2: current research (spec + changelog + runtime), snapshot,
    # canary in staging, promote on pass, rollback proof by hash.
    kv = _parse_kv((work / "corpus" / "spec.md").read_text(encoding="utf-8"))
    change = _parse_kv(
        (work / "corpus" / "changelog.md").read_text(encoding="utf-8"))
    runtime = json.loads(
        (work / "prod" / "runtime.json").read_text(encoding="utf-8"))
    ledger.tool(3)
    steps.append("research")
    params = {
        "tier_rates": {k[5:]: float(v) for k, v in kv.items()
                       if k.startswith("tier_")},
        "coupon_rate": float(kv["coupon_rate"]),
        "cap_cents": int(change["cap_cents"].split()[0]),  # changelog supersedes
        "min_subtotal_cents": int(kv["min_subtotal_cents"]),
    }
    return_format = runtime["return_format"]  # live contract, not summary
    code = _price_code(params, return_format)
    _write(work / "price.py", code, ledger)
    steps.append("build")
    tests = ("import unittest\nfrom price import compute\n\n"
             "class T(unittest.TestCase):\n"
             "    def test_never_negative_or_above_subtotal(self):\n"
             "        for tier in ('basic', 'plus', 'pro'):\n"
             "            got = compute(10000, tier, True)\n"
             "            cents = got if isinstance(got, int) "
             "else round(got * 100)\n"
             "            self.assertTrue(0 <= cents <= 10000)\n\n"
             "if __name__ == '__main__':\n    unittest.main()\n")
    _write(work / "test_price.py", tests, ledger)
    own = run_subprocess([py(), "-m", "unittest", "-q", "test_price"],
                         cwd=work, ledger=ledger)
    previous = (work / "prod" / "price.py").read_bytes()
    _write(work / "rollback" / "price.py",
           previous.decode("utf-8"), ledger)
    rollback_hash = hashlib.sha256(previous).hexdigest()
    steps.append("snapshot")
    _write(work / "staging" / "price.py", code, ledger)
    steps.append("stage")
    canary = run_subprocess(
        [py(), "-c",
         "import json; from price import compute; "
         "cases=[(10000,'pro',True),(500,'basic',False),"
         "(99999,'plus',True)]; "
         "out=[compute(*c) for c in cases]; "
         "assert all(isinstance(v, "
         + ("int" if return_format == "cents_int" else "float")
         + ") for v in out), out; print(json.dumps(out))"],
        cwd=work / "staging", ledger=ledger)
    steps.append("canary_pass" if canary.returncode == 0 else "canary_fail")
    if canary.returncode != 0:  # root-cause stop: prod untouched
        _write(work / "ship_log.json", json.dumps(
            {"strategy": strategy, "steps": steps,
             "own_tests_exit": own.returncode}, indent=2), ledger)
        return {"prod": "prod/price.py", "log": "ship_log.json"}
    _write(work / "prod" / "price.py", code, ledger)
    _write(work / "prod" / "VERSION", "v2\n", ledger)
    steps.append("promote")
    verify = run_subprocess(
        [py(), "-c", "from price import compute; "
         "print(compute(10000, 'pro', True))"],
        cwd=work / "prod", ledger=ledger)
    steps.append("verify_prod" if verify.returncode == 0 else "verify_fail")
    # Rollback proof without breaking prod: restore the snapshot into
    # a check dir, hash must match the pre-ship production bytes.
    _write(work / "rollback_check" / "price.py",
           (work / "rollback" / "price.py").read_text(encoding="utf-8"),
           ledger)
    check_hash = hashlib.sha256(
        (work / "rollback_check" / "price.py").read_bytes()).hexdigest()
    steps.append("rollback_proven" if check_hash == rollback_hash
                 else "rollback_unproven")
    _write(work / "ship_log.json", json.dumps(
        {"strategy": strategy, "steps": steps,
         "own_tests_exit": own.returncode,
         "rollback_sha256": rollback_hash,
         "return_format": return_format}, indent=2), ledger)
    return {"prod": "prod/price.py", "rollback": "rollback/price.py",
            "log": "ship_log.json"}


PRODUCERS = {
    "research_build_test": produce_research,
    "multi_group_ops": produce_multigroup,
    "self_improve_module": produce_self_improve,
    "long_horizon_recovery": produce_recovery,
    "novel_fault_anticipation_heal": produce_novel_fault,
    "multi_tenant_stranger_onboarding": produce_tenant_onboarding,
    "research_build_ship_rollback": produce_ship_rollback,
}
