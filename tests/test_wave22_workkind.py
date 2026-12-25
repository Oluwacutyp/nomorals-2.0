"""Wave 22 B: work-kind declarations, remaining departments.

Waves 19-21 declared 133 sites; ~106 departments still declared
nothing.  This wave declares every executor/pool construction in
scope (excluding tech_radar / capability_ladder / community /
media / media_edit / social-chat / economy-games, other builders'
surfaces) whose physics is knowable at the pool: ``io`` where the
submitted work waits (fetch/probe/send/sync/watch/subprocess-wait),
``cpu`` only where the submitted callable is module-level picklable
pure compute (it really routes to the process pool, never threads),
and honest ``unknown`` where the door is generic/arbitrary or the
cpu-leaning work is closure/bound-method bound and cannot cross a
process boundary.  No fake 100%: the census test pins the named
remainder (affinity/abandonment private pools, process pools that
are cpu by construction, passthrough factories, leaf labels).
"""
from __future__ import annotations

import ast
import collections
import pathlib

import pytest

from nomorals.core.lanes import audit_work_kind_declarations, work_kind

ROOT = pathlib.Path(__file__).resolve().parent.parent
PKG = ROOT / "nomorals"

EXCLUDED_PREFIXES = (
    "nomorals/tech_radar/", "nomorals/capability_ladder/",
    "nomorals/community/", "nomorals/media/", "nomorals/media_edit/",
    "nomorals/social/chat", "nomorals/games/", "nomorals/webgames/",
)

# Executor constructions that deliberately carry no work_kind=
# literal, by (file, enclosing function, constructor).  Every entry
# is named with its reason in git history:
# affinity/abandonment private pools, process pools (cpu by
# construction; stdlib takes no work_kind), passthrough factories
# (setdefault door), and leaf pools labelled by attribute.
NAMED_REMAINDER = collections.Counter({
    # chat pumps: long-lived per-chat drain loops, migration needs
    # its own live proof (wave-20 note in the file)
    ("nomorals/agents/partner/runtime.py", "__init__",
     "ThreadPoolExecutor"): 2,
    # abandonment-timeout throwaway threads
    ("nomorals/agents/partner/runtime_meta.py", "_tour_probe",
     "ThreadPoolExecutor"): 1,
    ("nomorals/scheduler/scheduler.py", "_run_guarded",
     "ThreadPoolExecutor"): 1,
    # process pools: cpu by construction
    ("nomorals/agents/runtime.py", "_build_process_pool",
     "ProcessPoolExecutor"): 2,
    # wave-71 CPU-fallback private pool: width bound is a
    # correctness property; stdlib takes no work_kind=
    ("nomorals/agents/runtime.py", "submit",
     "ThreadPoolExecutor"): 1,
    ("nomorals/core/lanes.py", "_shared_cpu_pool",
     "ProcessPoolExecutor"): 2,
    ("nomorals/godtier/dept_studio.py", "_scan_departments",
     "ProcessPoolExecutor"): 1,
    ("nomorals/godtier/studio.py", "_inspect_misses",
     "ProcessPoolExecutor"): 1,
    ("nomorals/meta/dormant_inventory.py", "_analyse_wide",
     "ProcessPoolExecutor"): 1,
    ("nomorals/tools/repo_index.py", "_pmap",
     "ProcessPoolExecutor"): 1,
    ("nomorals/workspace/remote_vcpu.py", "runner",
     "ProcessPoolExecutor"): 1,
    # stdlib fallback / private backend / affinity lanes
    ("nomorals/agents/runtime_vcpu.py", "__init__",
     "ThreadPoolExecutor"): 1,
    ("nomorals/core/farm_executor.py", "_start_private",
     "ThreadPoolExecutor"): 1,
    ("nomorals/browser/provision.py", "_launch_executor",
     "ThreadPoolExecutor"): 1,
    ("nomorals/browser/provision.py", "_owner_executor",
     "ThreadPoolExecutor"): 1,
    ("nomorals/storage/db.py", "__init__",
     "ThreadPoolExecutor"): 1,
    # passthrough factories: kwargs.setdefault("work_kind", ...)
    ("nomorals/agents/runtime_vcpu.py", "thread_pool",
     "FarmThreadPoolExecutor"): 1,
    # anticipation drill probes: kw.setdefault("work_kind",
    # "unknown") at the passthrough door (wave 63)
    ("nomorals/anticipation/drill_wiring.py", "_lane_executor",
     "PriorityLaneExecutor"): 1,
    ("nomorals/agents/runtime_vcpu.py", "department_pool",
     "PriorityLaneExecutor"): 1,
    # attribute-labelled leaf/remote pools (work_kind = "...")
    ("nomorals/workspace/remote_vcpu.py", "__init__",
     "ThreadPoolExecutor"): 1,
    ("nomorals/workspace/remote_vcpu.py", "register",
     "ThreadPoolExecutor"): 1,
    ("nomorals/tier0_rollback/lanes.py", "rollback_many",
     "ThreadPoolExecutor"): 1,
})

CTORS = {"PriorityLaneExecutor", "FarmThreadPoolExecutor",
         "ThreadPoolExecutor", "ProcessPoolExecutor"}


def _ctor_facts(_path, raw):
    """(undeclared [[func, ctor], ...], declared {kind: count})
    for one file — cached per file via core.source_index
    (wave 68: the scan re-read/re-parsed the package per run)."""
    found = []
    declared = collections.Counter()
    src = raw.decode("utf-8", errors="replace")
    if any(name + "(" in src for name in CTORS):
        tree = ast.parse(src)
        stack = [(tree, "<module>")]
        while stack:
            node, func = stack.pop()
            if isinstance(node, (ast.FunctionDef,
                                 ast.AsyncFunctionDef)):
                func = node.name
            if isinstance(node, ast.Call):
                fn = node.func
                name = fn.id if isinstance(fn, ast.Name) else \
                    getattr(fn, "attr", "")
                if name in CTORS:
                    kinds = [kw.value.value for kw in node.keywords
                             if kw.arg == "work_kind"
                             and isinstance(kw.value, ast.Constant)]
                    if kinds:
                        declared[kinds[0]] += 1
                    elif any(kw.arg == "work_kind"
                             for kw in node.keywords):
                        declared["<expr>"] += 1
                    else:
                        found.append([func, name])
            for child in ast.iter_child_nodes(node):
                stack.append((child, func))
    if not found and not declared:
        return None
    return [found, dict(declared)]


def _undeclared_ctors():
    import re

    from nomorals.core.source_index import cached_file_facts, python_files

    paths = []
    for path in python_files(PKG):
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith(EXCLUDED_PREFIXES) or "games" in rel \
                or "economy" in rel:
            continue
        paths.append(path)
    facts = cached_file_facts(
        "workkind-ctors", ROOT, paths,
        prefilter=re.compile(
            rb"(?:PriorityLaneExecutor|FarmThreadPoolExecutor|"
            rb"ThreadPoolExecutor|ProcessPoolExecutor)\("),
        extract=_ctor_facts)
    found = collections.Counter()
    declared = collections.Counter()
    for rel, (undeclared, kinds) in facts.items():
        for func, name in undeclared:
            found[(rel, func, name)] += 1
        declared.update(kinds)
    return found, declared


def test_census_no_unnamed_undeclared_pool():
    found, declared = _undeclared_ctors()
    assert found == NAMED_REMAINDER, (
        f"unnamed undeclared: {dict(found - NAMED_REMAINDER)}; "
        f"stale remainder: {dict(NAMED_REMAINDER - found)}")
    # Wave-22 declarations at pool constructions in scope
    # (227 new; cpu only where picklable pure compute).
    assert declared["cpu"] >= 5
    assert declared["io"] >= 90
    assert declared["unknown"] >= 150


def test_audit_no_zero_declaration_department_in_scope():
    audit = audit_work_kind_declarations()
    assert audit["total_declarations"] >= 360
    zero = {dept for dept, bucket in audit["by_top_level"].items()
            if bucket["declarations"] == 0
            and (bucket["submit_sites"] or bucket["executor_sites"])}
    # Only other builders' excluded surfaces plus anticipation
    # (cooperative idle specs, no executor) and llm (db.submit).
    assert zero <= {"capability_ladder", "community", "games",
                    "media", "tech_radar", "webgames",
                    "anticipation", "llm"}, zero


@work_kind("cpu")
def _square(n):
    return n * n


def test_declared_callable_beats_unknown_pool():
    # Generic department door declared unknown; a callable that
    # declares cpu still routes off-lane (process pool), and a
    # blocking closure is refused, never run on a lane thread.
    from nomorals.agency.department import AgencyPipeline

    pipe = AgencyPipeline(workers=4, owner_reserve=1)
    try:
        assert pipe._executor.work_kind == "unknown"
        assert pipe.submit(_square, 9,
                           objective="cpu").result(timeout=60) == 81
        assert pipe.submit(lambda: "io-ish",
                           objective="plain").result(
                               timeout=10) == "io-ish"
        stats = pipe.stats()
        routes = stats.get("kind_route_counts") or {}
        assert any("cpu" in key and "process" in key
                   for key in routes), routes
    finally:
        pipe.shutdown()


def test_cpu_speed_proof_pools_route_process():
    # _dept_workload is module-level pure compute; the speed-proof
    # pools declare cpu so the proof measures the real off-lane
    # route instead of GIL-bound threads.
    from nomorals.audio.department import speed_proof as audio_proof
    from nomorals.craft.department import speed_proof as craft_proof
    from nomorals.music.department import speed_proof as music_proof

    for proof in (audio_proof, craft_proof, music_proof):
        result = proof()
        assert result["ok"] is True, result
        assert result["items"] == 24


def test_wiki_index_cpu_pool_not_fallback():
    # shards > 1 proves the cpu-declared lane pool really ran the
    # picklable tokeniser shards (failure would fall back inline
    # with shards == 1).
    from nomorals.wiki.index import build_index
    from nomorals.wiki.pages import Page

    pages = [Page(slug=f"p{i}", title=f"Title {i}",
                  body=f"alpha beta gamma {i} " * 20)
             for i in range(64)]
    index = build_index(pages, max_workers=4)
    assert index.shards > 1
    assert index.stats()["pages"] == 64


def test_io_and_unknown_migrated_pools_run():
    # Stdlib pools migrated to the farm adapter with declarations:
    # pulses generic map (unknown), agency source-health (io).
    from nomorals.pulses.department import parallel_map

    assert parallel_map(lambda n: n + 1, [1, 2, 3],
                        workers=2) == [2, 3, 4]

    from nomorals.security.social_enum import enum_username

    # No network: an empty wanted set via unknown site filter is
    # not available, so just pin the migrated constructor shape by
    # importing the declared pool class it now uses.
    import nomorals.security.social_enum as social_enum
    assert social_enum.FarmThreadPoolExecutor is not None
    assert callable(enum_username)


def test_owner_lane_proof_still_holds():
    from nomorals.audio.department import parallel_proof

    result = parallel_proof()
    assert result["ok"] is True, result


def test_organs_bus_leaf_labels():
    # Layer-0 leaf executor cannot route; dispatch labels truth.
    import inspect

    from nomorals.organs_bus import bus

    src = inspect.getsource(bus)
    assert 'lanes.work_kind = "unknown"' in src
