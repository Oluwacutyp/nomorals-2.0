"""Evidence department: bounded text + AST evidence, never imports.

Per-department signal counts (substring vocabularies counted in C,
regex groups behind exact substring prefilters), learning-wiring
AST evidence in a single iterative pass (record_outcome call sites,
success AND failure branches, stats consumption — keywords alone
earn only a capped fraction), and the ten-dimension grading itself.
Pure per file: parallel lanes and the incremental cache merge
states in deterministic order with identical results.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from .contract import (
    COMPILED_SIGNALS as _COMPILED,
)
from .contract import (
    CONTRACT,
    DepartmentGrade,
    DimensionGrade,
)
from .contract import (
    NEEDLES as _NEEDLES,
)
from .contract import (
    REGEX_GROUPS as _REGEX_GROUPS,
)
from .records import grade_for

__all__ = [
    "EntryEvidence", "Evidence", "LearningWiring", "grade_department",
    "learning_ratio", "read_text", "saturate",
]

class _Evidence:
    """Per-department text-signal counts with example paths."""

    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.examples: dict[str, list[str]] = {}

    # Exact prefilters: every regex in the group requires one of
    # these substrings, so absence proves zero hits without running
    # sixteen regex scans over every file in the tree.
    _REGEX_TRIGGERS = {
        "speed_negative": ("max_workers", "serial", "single",
                           "time.sleep", "global lock", "queue.queue",
                           ".join()"),
        "design_down": ("disabled", "not available", "not supported",
                        "model_pref", "capabilit", "weakest",
                        "lowest", "skip", "too heavy", "too slow"),
    }

    def scan(self, rel_path: str, text: str) -> None:
        """Count every signal vocabulary over one file's text."""
        lowered = text.lower()
        for group, needles in _NEEDLES.items():
            hits = sum(lowered.count(n) for n in needles)
            if hits:
                self._add(group, hits, rel_path)
        for group in _REGEX_GROUPS:
            if group in ("design_down", "speed_negative") \
                    and rel_path.endswith(
                        ("godtier/departments.py",
                         "godtier/contract.py",
                         "godtier/evidence.py")):
                continue  # the detector's own vocabulary, not a cut
            if not any(trigger in lowered
                       for trigger in self._REGEX_TRIGGERS[group]):
                continue
            hits = 0
            for pattern in _COMPILED[group]:
                for match in pattern.finditer(text):
                    if group == "design_down":
                        # Negated mentions ("not a capability cut",
                        # "instead of designing down to the weakest
                        # machine") state the rule, not a violation.
                        window = text[max(0, match.start() - 48):
                                      match.start()].lower()
                        if any(n in window for n in
                               ("not ", "never", "instead of", "no ")):
                            continue
                    hits += 1
            if hits:
                self._add(group, hits, rel_path)

    def _add(self, group: str, hits: int, rel_path: str) -> None:
        self.counts[group] = self.counts.get(group, 0) + hits
        bucket = self.examples.setdefault(group, [])
        if len(bucket) < 3 and rel_path not in bucket:
            bucket.append(rel_path)

    def count(self, group: str) -> int:
        """Hit count for a signal group."""
        return self.counts.get(group, 0)

    def merge(self, other: "_Evidence") -> None:
        """Merge another scan (parallel lane / cache hit) in order.

        Counts sum; examples keep first-seen order capped at three,
        exactly as a serial scan in the same file order would.
        """
        for group, hits in other.counts.items():
            self.counts[group] = self.counts.get(group, 0) + hits
            bucket = self.examples.setdefault(group, [])
            for rel_path in other.examples.get(group, []):
                if len(bucket) < 3 and rel_path not in bucket:
                    bucket.append(rel_path)

    def to_state(self) -> dict[str, Any]:
        """Picklable snapshot for parallel lanes / incremental cache."""
        return {"counts": dict(self.counts),
                "examples": {k: list(v)
                             for k, v in self.examples.items()}}

    @classmethod
    def from_state(cls, state: dict[str, Any]) -> "_Evidence":
        """Rebuild from :meth:`to_state`."""
        evidence = cls()
        evidence.counts = dict(state.get("counts") or {})
        evidence.examples = {k: list(v) for k, v in
                             (state.get("examples") or {}).items()}
        return evidence


def _read(path: Path) -> str:
    """Read text fail-open (evidence gathering must never crash)."""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _saturate(count: int, full_at: int) -> float:
    """Diminishing-returns 0..1 credit for an evidence count."""
    if count <= 0:
        return 0.0
    return min(1.0, math.log1p(count) / math.log1p(full_at))


# ---------------------------------------------------------------------------
# Learning wiring — AST evidence, not keyword presence.
# ---------------------------------------------------------------------------

_LEARNING_TOKENS = ("record_outcome", "record_action",
                    "department_learning", "living_learning",
                    "department_learning_stats", "evolution_targets",
                    "failure_digest")
_RECORD_FUNCS = frozenset({"record_outcome", "record_action"})
_STATS_FUNCS = frozenset({"department_learning_stats",
                          "evolution_targets",
                          "weakest_departments", "grade_slices",
                          "digest_for_brain"})


class _LearningWiring:
    """Real learning wiring in one department, from AST call sites.

    Prefiltered by token presence so the organ stays fast over a
    3.4k-module tree (only files that mention learning are parsed;
    target code is never imported).  Credits: importing the shared
    contract, actually calling record_outcome/record_action,
    recording on failure paths (except handlers / literal False)
    as well as success paths, and consuming stats/targets.
    """

    def __init__(self, department: str) -> None:
        self.department = department
        self.imports_contract = False
        self.imports_living = False
        self.record_calls = 0
        self.record_files: list[str] = []
        self.calls_in_except = 0
        self.success_evidence = 0
        self.failure_evidence = 0
        self.dept_arg_matches = 0
        self.stats_calls = 0
        self.parse_errors = 0

    def scan(self, rel_path: str, text: str) -> None:
        if not any(token in text for token in _LEARNING_TOKENS):
            return
        import ast as _ast

        try:
            tree = _ast.parse(text)
        except (SyntaxError, ValueError):
            self.parse_errors += 1
            return
        # Single iterative pass (the old code walked the tree three
        # times, once per except handler subtree): collect imports,
        # aliases, and candidate calls with their in-except flag,
        # then classify.  Counts are identical to the triple walk.
        aliases: dict[str, str] = {}
        candidates: list[tuple[Any, bool]] = []
        wrapper_defs: list[Any] = []
        stack: list[tuple[Any, bool]] = [(tree, False)]
        while stack:
            node, in_except = stack.pop()
            if isinstance(node, _ast.ExceptHandler):
                in_except = True
            elif isinstance(node, _ast.Call):
                candidates.append((node, in_except))
            if isinstance(node, (_ast.FunctionDef,
                                 _ast.AsyncFunctionDef)) \
                    and "record" in node.name \
                    and node.name not in _RECORD_FUNCS:
                wrapper_defs.append(node)
            if isinstance(node, _ast.ImportFrom):
                module = node.module or ""
                if module.endswith("department_learning") or \
                        module.endswith("core") and any(
                            a.name == "department_learning"
                            for a in node.names):
                    self.imports_contract = True
                if module.endswith("living_learning") or \
                        module.endswith("failure_digest"):
                    self.imports_living = True
                for alias in node.names:
                    if alias.name in _RECORD_FUNCS | _STATS_FUNCS:
                        aliases[alias.asname or alias.name] = alias.name
            elif isinstance(node, _ast.Import):
                for alias in node.names:
                    if alias.name.endswith("department_learning"):
                        self.imports_contract = True
                    if alias.name.endswith("living_learning") or \
                            alias.name.endswith("failure_digest"):
                        self.imports_living = True
            for child in _ast.iter_child_nodes(node):
                stack.append((child, in_except))
        # Local wrapper pattern (_record_outcome(action, success)
        # delegating to the shared contract): call sites of a
        # wrapper that provably calls record_outcome/record_action
        # are real recording sites, not keywords.  Without this,
        # the standard department pattern read as one call site.
        wrappers: set[str] = set()
        for definition in wrapper_defs:
            for sub in _ast.walk(definition):
                if isinstance(sub, _ast.Call):
                    sub_func = sub.func
                    sub_name = sub_func.id if isinstance(
                        sub_func, _ast.Name) else getattr(
                        sub_func, "attr", "")
                    if aliases.get(sub_name, sub_name) in _RECORD_FUNCS:
                        wrappers.add(definition.name)
                        break
        for node, in_except in candidates:
            func = node.func
            if isinstance(func, _ast.Name):
                name = aliases.get(func.id, func.id)
            elif isinstance(func, _ast.Attribute):
                name = func.attr
            else:
                continue
            if name in _STATS_FUNCS:
                self.stats_calls += 1
                continue
            is_wrapper = name in wrappers
            if name not in _RECORD_FUNCS and not is_wrapper:
                continue
            self.record_calls += 1
            if rel_path not in self.record_files \
                    and len(self.record_files) < 5:
                self.record_files.append(rel_path)
            if in_except:
                self.calls_in_except += 1
                self.failure_evidence += 1
            # success flag: keyword, or 3rd positional for
            # record_outcome(department, action, success).
            flag: Any = None
            for keyword in node.keywords:
                if keyword.arg == "success":
                    flag = keyword.value
            if flag is None and name == "record_outcome" \
                    and len(node.args) >= 3:
                flag = node.args[2]
            if flag is None and is_wrapper and len(node.args) >= 2:
                # Wrapper grammar: _record_outcome(action, success).
                flag = node.args[1]
            if isinstance(flag, _ast.Constant) \
                    and isinstance(flag.value, bool):
                if flag.value:
                    self.success_evidence += 1
                else:
                    self.failure_evidence += 1
            elif flag is not None:
                # A computed flag (variable/expression) records
                # whichever outcome happened — both branches.
                self.success_evidence += 1
                self.failure_evidence += 1
            if node.args and isinstance(node.args[0], _ast.Constant) \
                    and node.args[0].value == self.department:
                self.dept_arg_matches += 1

    def merge(self, other: "_LearningWiring") -> None:
        """Merge another scan (parallel lane / cache hit) in order."""
        self.imports_contract |= other.imports_contract
        self.imports_living |= other.imports_living
        self.record_calls += other.record_calls
        for rel_path in other.record_files:
            if rel_path not in self.record_files \
                    and len(self.record_files) < 5:
                self.record_files.append(rel_path)
        self.calls_in_except += other.calls_in_except
        self.success_evidence += other.success_evidence
        self.failure_evidence += other.failure_evidence
        self.dept_arg_matches += other.dept_arg_matches
        self.stats_calls += other.stats_calls
        self.parse_errors += other.parse_errors

    def to_state(self) -> dict[str, Any]:
        """Picklable snapshot for parallel lanes / incremental cache."""
        return {"department": self.department,
                **self.evidence(),
                "parse_errors": self.parse_errors}

    @classmethod
    def from_state(cls, state: dict[str, Any]) -> "_LearningWiring":
        """Rebuild from :meth:`to_state`."""
        wiring = cls(str(state.get("department") or ""))
        wiring.imports_contract = bool(
            state.get("imports_department_learning"))
        wiring.imports_living = bool(
            state.get("imports_living_learning"))
        wiring.record_calls = int(state.get("record_calls") or 0)
        wiring.record_files = list(state.get("record_files") or [])
        wiring.calls_in_except = int(state.get("calls_in_except") or 0)
        wiring.success_evidence = int(
            state.get("success_evidence") or 0)
        wiring.failure_evidence = int(
            state.get("failure_evidence") or 0)
        wiring.dept_arg_matches = int(
            state.get("dept_arg_matches") or 0)
        wiring.stats_calls = int(state.get("stats_calls") or 0)
        wiring.parse_errors = int(state.get("parse_errors") or 0)
        return wiring

    def evidence(self) -> dict[str, Any]:
        return {
            "imports_department_learning": self.imports_contract,
            "imports_living_learning": self.imports_living,
            "record_calls": self.record_calls,
            "record_files": list(self.record_files),
            "calls_in_except": self.calls_in_except,
            "success_evidence": self.success_evidence,
            "failure_evidence": self.failure_evidence,
            "dept_arg_matches": self.dept_arg_matches,
            "stats_calls": self.stats_calls,
        }



# ---------------------------------------------------------------------------
# Entry / flat-module posture — AST evidence, not keywords.
# ---------------------------------------------------------------------------

_ENTRY_VERBS = ("main", "health", "qa", "metrics", "learning",
                "department_schema", "declared_surface")


class _EntryEvidence:
    """Real entry-corporation evidence in one flat module, from AST.

    A single-module department (``__main__``, ``version``, ``cli``,
    the root ``__init__``, ``bench``, ``organs``) is structurally
    capped by the package-shaped surface/pipeline formulas: it has
    no ``tools/<dept>.py`` wrapper to find and one module where the
    pipeline formula saturates at 25.  That cap is a grading defect,
    not a department defect — *when* the module actually carries the
    entry corporation in its own AST: a ``main`` entry (defined, or
    declared in ``__all__`` behind a lazy ``__getattr__``), health,
    QA, metrics and learning verbs, ``DEPARTMENT``/``SCHEMA``
    constants, and a declared ``__all__`` surface.  Only verbs
    actually present count; a flat module without them earns
    nothing from this posture.  Target code is never imported.
    """

    def __init__(self) -> None:
        self.verbs: set[str] = set()
        self.public_defs = 0
        self.classes = 0
        self.specialists = 0
        self.parse_errors = 0

    def scan(self, rel_path: str, text: str) -> None:
        """Collect entry verbs/breadth from one file's AST."""
        import ast as _ast

        try:
            tree = _ast.parse(text)
        except (SyntaxError, ValueError):
            self.parse_errors += 1
            return
        all_names: set[str] = set()
        constants: set[str] = set()
        defs: set[str] = set()
        for node in tree.body:
            if isinstance(node, (_ast.FunctionDef,
                                 _ast.AsyncFunctionDef)):
                defs.add(node.name)
                if not node.name.startswith("_"):
                    self.public_defs += 1
            elif isinstance(node, _ast.ClassDef):
                self.classes += 1
            elif isinstance(node, (_ast.Assign, _ast.AnnAssign)):
                targets = node.targets if isinstance(
                    node, _ast.Assign) else [node.target]
                for target in targets:
                    if not isinstance(target, _ast.Name):
                        continue
                    constants.add(target.id)
                    value = node.value
                    if target.id == "__all__" and isinstance(
                            value, (_ast.List, _ast.Tuple)):
                        all_names.update(
                            elt.value for elt in value.elts
                            if isinstance(elt, _ast.Constant)
                            and isinstance(elt.value, str))
                    if target.id == "SPECIALISTS" and isinstance(
                            value, (_ast.List, _ast.Tuple, _ast.Dict)):
                        count = len(value.elts) if isinstance(
                            value, (_ast.List, _ast.Tuple)) \
                            else len(value.keys)
                        self.specialists = max(self.specialists, count)
        if "main" in defs or "main" in all_names:
            self.verbs.add("main")
        if any(name == "health" or name.endswith("_health")
               for name in defs):
            self.verbs.add("health")
        if "qa_self_check" in defs:
            self.verbs.add("qa")
        if "metrics" in defs:
            self.verbs.add("metrics")
        if defs & {"learning_stats", "record_outcome",
                   "_record_outcome", "_learn"}:
            self.verbs.add("learning")
        if {"DEPARTMENT", "SCHEMA"} <= constants:
            self.verbs.add("department_schema")
        if "__all__" in constants and all_names:
            self.verbs.add("declared_surface")

    def merge(self, other: "_EntryEvidence") -> None:
        """Merge another scan (parallel lane / cache hit) in order."""
        self.verbs |= other.verbs
        self.public_defs += other.public_defs
        self.classes += other.classes
        self.specialists = max(self.specialists, other.specialists)
        self.parse_errors += other.parse_errors

    def to_state(self) -> dict[str, Any]:
        """Picklable snapshot for parallel lanes / incremental cache."""
        return {"verbs": sorted(self.verbs),
                "public_defs": self.public_defs,
                "classes": self.classes,
                "specialists": self.specialists,
                "parse_errors": self.parse_errors}

    @classmethod
    def from_state(cls, state: dict[str, Any]) -> "_EntryEvidence":
        """Rebuild from :meth:`to_state`."""
        entry = cls()
        entry.verbs = set(state.get("verbs") or [])
        entry.public_defs = int(state.get("public_defs") or 0)
        entry.classes = int(state.get("classes") or 0)
        entry.specialists = int(state.get("specialists") or 0)
        entry.parse_errors = int(state.get("parse_errors") or 0)
        return entry

    def evidence(self) -> dict[str, Any]:
        """JSON-serialisable entry-posture evidence."""
        return {"verbs": [v for v in _ENTRY_VERBS if v in self.verbs],
                "verbs_present": len(self.verbs),
                "verbs_total": len(_ENTRY_VERBS),
                "public_defs": self.public_defs,
                "classes": self.classes,
                "specialists": self.specialists}


def _learning_ratio(wiring: _LearningWiring, keyword_hits: int,
                    size_scale: int,
                    live_stats: dict[str, Any] | None
                    ) -> tuple[float, dict[str, Any], list[str]]:
    """learning_evolution ratio from wiring first, keywords last.

    Keyword presence is capped at a quarter of the dimension: a
    department earns the rest only by actually recording outcomes
    (success AND failure) into the shared contract and consuming
    what it learns.  Live ledger stats (opt-in) credit outcomes
    that demonstrably landed.
    """
    keyword_ratio = 0.25 * _saturate(keyword_hits, size_scale * 3)
    import_ratio = 0.20 if (wiring.imports_contract
                            or wiring.imports_living) else 0.0
    call_ratio = 0.30 * _saturate(wiring.record_calls, 4)
    both_ratio = (0.075 * bool(wiring.success_evidence)
                  + 0.075 * bool(wiring.failure_evidence))
    stats_ratio = 0.10 if wiring.stats_calls else 0.0
    live_ratio = 0.0
    live_evidence: dict[str, Any] = {}
    if live_stats:
        graded = int(live_stats.get("graded", 0) or 0)
        live_evidence = {
            "live_graded": graded,
            "live_successes": live_stats.get("successes"),
            "live_failures": live_stats.get("failures"),
            "live_verdict": live_stats.get("verdict"),
        }
        live_ratio = 0.15 * _saturate(graded, 8)
    ratio = min(1.0, keyword_ratio + import_ratio + call_ratio
                + both_ratio + stats_ratio + live_ratio)
    flags: list[str] = []
    if wiring.record_calls == 0:
        flags.append("learning-keywords-only" if keyword_hits
                     else "no-learning-wiring")
    else:
        if not wiring.failure_evidence:
            flags.append("failure-outcomes-not-recorded")
        if not wiring.success_evidence:
            flags.append("success-outcomes-not-recorded")
        if not (wiring.imports_contract or wiring.imports_living):
            flags.append("learning-not-shared-contract")
    if ratio < 0.5:
        flags.append("thin-learning_evolution")
    evidence = {**wiring.evidence(), "keyword_hits": keyword_hits,
                **live_evidence,
                "components": {
                    "keywords_capped": round(keyword_ratio, 4),
                    "import": import_ratio,
                    "record_calls": round(call_ratio, 4),
                    "both_outcomes": both_ratio,
                    "stats_consumption": stats_ratio,
                    "live_outcomes": round(live_ratio, 4),
                }}
    return ratio, evidence, flags


def _grade_department(name: str, kind: str, modules: list[Any],
                      evidence: _Evidence, surface_hits: dict[str, bool],
                      docs_mentions: int,
                      weakest_module: str = "",
                      learning_wiring: _LearningWiring | None = None,
                      live_learning_stats: dict[str, Any] | None = None,
                      entry_evidence: _EntryEvidence | None = None,
                      ) -> DepartmentGrade:
    """Grade one department against the ten-dimension contract."""
    lines = sum(m.lines for m in modules)
    nontrivial = [m for m in modules if m.kind != "trivial"]
    dims: dict[str, DimensionGrade] = {}
    flags: list[str] = []

    def put(dim: str, ratio: float, ev: dict[str, Any],
            dim_flags: list[str] | None = None) -> None:
        max_score = CONTRACT[dim][0]
        dims[dim] = DimensionGrade(
            dim, round(max_score * max(0.0, min(1.0, ratio)), 2),
            max_score, ev, dim_flags or [])

    # surface: CLI/tool/API presence + declared __all__ ratio.
    all_ratio = (sum(1 for m in nontrivial if m.has_all)
                 / len(nontrivial)) if nontrivial else 0.0
    surface_ratio = (0.35 * surface_hits.get("tool", False)
                     + 0.30 * surface_hits.get("cli", False)
                     + 0.15 * surface_hits.get("api", False)
                     + 0.20 * all_ratio)
    # Entry/flat-module posture (see _EntryEvidence): a single-module
    # department whose own AST carries the entry corporation verbs
    # IS its surface — main/health/qa/metrics/learning/schema/__all__
    # present in the module is surface evidence, credited in exact
    # proportion to the verbs actually present, never assumed.
    entry = entry_evidence if len(modules) == 1 else None
    entry_surface_ratio = 0.0
    if entry is not None and entry.verbs:
        entry_surface_ratio = len(entry.verbs) / len(_ENTRY_VERBS)
        surface_ratio = max(surface_ratio, entry_surface_ratio)
    put("surface", surface_ratio,
        {**surface_hits, "all_ratio": round(all_ratio, 3),
         **({"entry_posture": entry.evidence(),
             "entry_surface_ratio": round(entry_surface_ratio, 3)}
            if entry is not None and entry.verbs else {})},
        [] if surface_ratio >= 0.5 else ["thin-surface"])

    # Keyword-evidence dimensions, saturated by department size so a
    # huge department needs proportionally more evidence than a leaf.
    size_scale = max(4, int(math.sqrt(max(lines, 1)) / 4))
    for dim in ("state_persistence", "metrics_observability",
                "recovery_supervision", "standalone_proof"):
        count = evidence.count(dim)
        ratio = _saturate(count, size_scale * 3)
        # A genuinely tiny department may honestly not need the full
        # apparatus; neutral credit, stated — never a silent zero.
        if lines < 300 and ratio < 0.6:
            ratio = 0.6
        put(dim, ratio, {"hits": count,
                         "examples": evidence.examples.get(dim, [])},
            [] if ratio >= 0.5 else [f"thin-{dim}"])
    # learning_evolution: real wiring, not presence.  No tiny-
    # department floor — recording an outcome through the shared
    # contract is cheap at any size, and the systemic zero this
    # dimension once showed was exactly the gap to close.
    wiring = learning_wiring or _LearningWiring(name)
    ratio, learn_evidence, learn_flags = _learning_ratio(
        wiring, evidence.count("learning_evolution"), size_scale,
        live_learning_stats)
    learn_evidence["examples"] = evidence.examples.get(
        "learning_evolution", [])
    put("learning_evolution", ratio, learn_evidence, learn_flags)

    # Recovery also credits measured error-handling density (AST).
    if nontrivial:
        eh = sum(1 for m in nontrivial
                 if m.error_handling_functions) / len(nontrivial)
        dims["recovery_supervision"].score = round(min(
            CONTRACT["recovery_supervision"][0],
            dims["recovery_supervision"].score
            + CONTRACT["recovery_supervision"][0] * 0.3 * eh), 2)
        dims["recovery_supervision"].evidence["error_handling_ratio"] \
            = round(eh, 3)

    # pipeline/departments: breadth + structure vocabulary.
    subpkgs = len({m.package for m in modules})
    classes = sum(m.classes for m in modules)
    pipe_ratio = (0.4 * _saturate(len(modules), 25)
                  + 0.3 * _saturate(subpkgs, 6)
                  + 0.3 * _saturate(evidence.count("pipeline_departments"),
                                    size_scale * 3))
    # Entry posture, pipeline leg: for a flat entry module the
    # internal departments are its public verbs/classes/specialists,
    # not sibling files.  Breadth saturates on the same scales the
    # package formula uses (25 units, 6 sections); a module with no
    # entry verbs earns nothing here.
    entry_pipe_ratio = 0.0
    if entry is not None and entry.verbs:
        breadth = entry.public_defs + entry.classes + entry.specialists
        sections = len(entry.verbs) + (1 if entry.specialists else 0)
        entry_pipe_ratio = (
            0.4 * _saturate(breadth, 25)
            + 0.3 * _saturate(sections, 6)
            + 0.3 * _saturate(evidence.count("pipeline_departments"),
                              size_scale * 3))
        pipe_ratio = max(pipe_ratio, entry_pipe_ratio)
    put("pipeline_departments", pipe_ratio,
        {"modules": len(modules), "subpackages": subpkgs,
         "classes": classes,
         "hits": evidence.count("pipeline_departments"),
         **({"entry_posture": entry.evidence(),
             "entry_pipeline_ratio": round(entry_pipe_ratio, 3)}
            if entry is not None and entry.verbs else {})},
        [] if pipe_ratio >= 0.5 else ["flat-structure"])

    # qa/tests: tested ratio dominates; test-file breadth supports.
    tested = (sum(1 for m in nontrivial if m.tested)
              / len(nontrivial)) if nontrivial else 1.0
    test_files = len({t for m in modules for t in m.test_files})
    put("qa_tests", 0.75 * tested + 0.25 * _saturate(test_files, 8),
        {"tested_ratio": round(tested, 3), "test_files": test_files,
         "untested": sum(1 for m in nontrivial if not m.tested)},
        [] if tested >= 0.7 else ["mostly-untested"])

    # docs: docstring coverage + docs/ mentions.
    doc_cov = [m.docstring_coverage for m in nontrivial
               if m.docstring_coverage is not None]
    doc_ratio = (sum(doc_cov) / len(doc_cov)) if doc_cov else 0.5
    put("docs", 0.6 * doc_ratio + 0.4 * _saturate(docs_mentions, 3),
        {"docstring_coverage": round(doc_ratio, 3),
         "docs_mentions": docs_mentions},
        [] if docs_mentions else ["no-docs-coverage"])

    # speed/starvation: positive architecture vs serial evidence,
    # minus design-down. No concurrency need -> stated neutral.
    pos, neg = evidence.count("speed_positive"), \
        evidence.count("speed_negative")
    down = evidence.count("design_down")
    needs_speed = pos + neg > 0 or lines >= 2000
    if needs_speed:
        speed_ratio = (0.75 * _saturate(pos, size_scale * 2)
                       + 0.25 * (1.0 - _saturate(neg, 6)))
    else:
        speed_ratio = 0.6
    speed_flags: list[str] = []
    if neg and pos <= neg:
        speed_flags.append("serial-queue-posture")
    if down:
        # Speed/simplicity bought by cutting capability or designing
        # to the weakest profile: penalise, flag, never credit.
        speed_ratio = max(0.0, speed_ratio - min(0.4, 0.1 * down))
        speed_flags.append("designed-to-weakest-profile")
        flags.append("designed-to-weakest-profile")
    put("speed_starvation", speed_ratio,
        {"positive_hits": pos, "negative_hits": neg,
         "design_down_hits": down,
         "examples": evidence.examples.get("speed_positive", []),
         "negative_examples": evidence.examples.get("speed_negative", []),
         "design_down_examples": evidence.examples.get("design_down", [])},
        speed_flags)

    completeness_max = sum(v[0] for k, v in CONTRACT.items()
                           if k != "speed_starvation")
    completeness = sum(d.score for k, d in dims.items()
                       if k != "speed_starvation")
    speed = dims["speed_starvation"].score
    # Fast by cutting: strong speed posture, weak completeness.
    if speed / CONTRACT["speed_starvation"][0] >= 0.75 \
            and completeness / completeness_max < 0.55:
        flags.append("speed-by-cutting")
    score = round(completeness + speed, 2)
    return DepartmentGrade(
        department=name, kind=kind, modules=len(modules), lines=lines,
        score=score, grade=grade_for(score),
        completeness_score=round(100 * completeness / completeness_max, 2),
        speed_score=round(100 * speed / CONTRACT["speed_starvation"][0], 2),
        dimensions=dims, flags=flags, weakest_module=weakest_module)


# ---------------------------------------------------------------------------
# Profile/runtime contract-special department.
# ---------------------------------------------------------------------------


# Public spellings for sibling departments.
EntryEvidence = _EntryEvidence
Evidence = _Evidence
LearningWiring = _LearningWiring
grade_department = _grade_department
learning_ratio = _learning_ratio
read_text = _read
saturate = _saturate
