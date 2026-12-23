"""Department-contract studio: is every department *complete*?

The scorecard (:mod:`nomorals.godtier.scorecard`) grades modules.
This organ grades *departments* — every top-level package — against
the corporation contract: a department that stands alone as a
Hollywood/Google/Apple-grade operation must cover everything in its
domain, not just its happy path. Ten contract dimensions, each
evidence-based (AST facts from the scorecard inventory plus bounded
text signals over the department's own source; target code is never
imported):

- **surface** — CLI / tool / API / declared public surface.
- **state_persistence** — durable state, store, schema, migration.
- **pipeline_departments** — internal structure: sub-departments,
  pipeline stages, registry/dispatch, breadth of specialists.
- **qa_tests** — test-file mapping ratio and QA depth.
- **metrics_observability** — logging, metrics, health, status, audit.
- **recovery_supervision** — error handling, retry/backoff, fallback,
  supervision, fail-open posture.
- **learning_evolution** — measured from *real wiring*, not
  presence: AST evidence of ``record_outcome`` /
  ``record_action`` call sites into the shared department-learning
  contract (``nomorals.core.department_learning``) or
  living-learning, success AND failure branches (literal flags /
  except-handler recording), stats/target consumption, and —
  opt-in via ``--learning-stats`` — live outcomes in the
  department-learning ledger.  Keyword mentions alone earn only a
  capped fraction; a department that merely *talks about* learning
  is flagged ``learning-keywords-only``.
- **docs** — docstring coverage plus docs/ coverage of the department.
- **standalone_proof** — ``main``/``__main__``/demo/self-test/doctor
  entry points: demonstrably operable alone, not just in theory.
- **speed_starvation** — lanes/parallelism/per-key ordering/owner
  lane/backpressure vs serial queues, single-worker pools, global
  locks, polling sleeps. Graded *with* completeness, never instead
  of it: a department that bought speed by cutting depth/capability,
  or designed down to the weakest machine/profile, is flagged
  (``speed-by-cutting`` / ``designed-to-weakest-profile``) and
  penalised. Full god-tier AND super fast, both, always — speed
  comes from architecture.

One synthetic department is graded on its own checklist:
**profile-runtime** — the profile/runtime department spanning
``core/profile.py`` (EnvironmentProfile + LiveSignals),
``core/runtune.py`` (RuntimeTune), ``profiles/`` (switchable
per-person profile), the ``nm profile`` surface, live-signal
adaptation, sizing adoption by lanes/groups/commands/scheduler/
browser/tools, and owner override. Truth, not the stale census
headline: ``docs/PROFILE_RUNTIME_CENSUS.md`` found no switchable
per-person profile and five meanings of "profile"; that gap is now
CLOSED (``profiles/service.py:ProfileService``, active per
chat_key, ``nm profile``). The organ consumes the owners' gap-flag
data — ``core.runtune.profile_department_gap()`` (five meanings +
closed census gap + remaining gaps + capability-invariant rule) —
defensively by AST inspection (never importing target code), and
re-verifies each remaining gap against the current tree: tune
publication (``context.extras['tune']`` setter), ``nm profile``
environment-tune surface, ``RuntimeSettings`` sizing fields, and
sizing adoption by lanes/groups/commands/scheduler/browser/tools.
A gap the tree has closed stops costing grade; a gap still open
stays flagged with its evidence.

Standalone: ``python nomorals/godtier/departments.py weakest`` runs
with nothing but the standard library (the scorecard sibling is
loaded by path when there is no package context). Composed: the
``godtier_scorecard`` tool gains ``action="departments"`` and
``nm godtier departments`` rides the same CLI grammar — one
interface, no parallel parser, no new tool census entry.

Output schema ``nomorals.godtier.departments/v1`` carries a ranked
``work_queue`` (department × dimension gaps with priority, evidence
and next action) consumable by the evolution/failure/learning
organs. Honesty contract: signals are proxies, not proof — keyword
evidence can be gamed and a terse complete department can score
low. The organ advises; it never gates the owner, who can override
or ignore any grade. Deterministic and offline for a given tree.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Sequence

try:  # package context (normal import)
    from .scorecard import DISCLAIMER as _SCORECARD_DISCLAIMER
    from .scorecard import build_scorecard, default_root, grade_for
except ImportError:  # standalone script: load the sibling by path
    import importlib.util as _ilu

    _spec = _ilu.spec_from_file_location(
        "godtier_scorecard_sibling",
        Path(__file__).resolve().parent / "scorecard.py")
    _sc = _ilu.module_from_spec(_spec)  # type: ignore[arg-type]
    sys.modules[_spec.name] = _sc
    _spec.loader.exec_module(_sc)  # type: ignore[union-attr]
    _SCORECARD_DISCLAIMER = _sc.DISCLAIMER
    build_scorecard = _sc.build_scorecard
    default_root = _sc.default_root
    grade_for = _sc.grade_for

__all__ = [
    "CONTRACT",
    "DEPARTMENTS_DISCLAIMER",
    "DEPARTMENTS_SCHEMA",
    "DepartmentGrade",
    "DepartmentReport",
    "build_departments",
    "main",
    "render_departments",
    "render_department",
]

DEPARTMENTS_SCHEMA = "nomorals.godtier.departments/v1"
DEPARTMENTS_DISCLAIMER = (
    "Department signals are proxies, not proof: " + _SCORECARD_DISCLAIMER
    + " Speed is graded with completeness, never instead of it; "
    "capability-cut / weakest-profile design markers are penalised, "
    "not rewarded. This organ advises and never gates the owner."
)

#: Contract dimension -> (max score, mandate, next action when weak).
#: Completeness dimensions sum to 84, speed_starvation is 16: speed
#: matters enormously and can never outweigh covering the domain.
CONTRACT: dict[str, tuple[float, str, str]] = {
    "surface": (12.0, "CLI/tool/API + declared public surface",
                "expose a CLI command, registry tool or API route and "
                "declare __all__ across the department"),
    "state_persistence": (10.0, "durable state/store/schema/migration",
                          "give the department a durable store with "
                          "schema + migration, or prove it is stateless"),
    "pipeline_departments": (10.0, "internal departments/pipeline/"
                             "registry breadth",
                             "split into named sub-departments with a "
                             "pipeline/registry, not one flat pile"),
    "qa_tests": (14.0, "test mapping ratio + QA depth",
                 "add tests importing the untested modules; deepen QA "
                 "beyond existence (contracts, failure paths)"),
    "metrics_observability": (8.0, "logging/metrics/health/status/audit",
                              "add structured logging, health/status "
                              "surface and audit/metrics counters"),
    "recovery_supervision": (10.0, "error handling, retry, fallback, "
                             "supervision",
                             "add explicit failure paths, retry/backoff, "
                             "fallback and supervision/health recovery"),
    "learning_evolution": (8.0, "real record_outcome wiring into "
                           "department_learning/living-learning",
                           "call nomorals.core.department_learning."
                           "record_outcome(department, action, success) "
                           "on success AND failure paths (true labels: "
                           "errored=failure, denied=access-path, "
                           "stale=failure, permission never success) "
                           "and consume department_learning_stats / "
                           "evolution_targets"),
    "docs": (6.0, "docstrings + docs/ coverage",
             "document the department in docs/ and its public surface"),
    "standalone_proof": (6.0, "main/__main__/demo/self-test entry points",
                         "add a standalone entry point (main/__main__/"
                         "doctor/self-test) and prove it by running it"),
    "speed_starvation": (16.0, "lanes/parallel/per-key/owner-lane/"
                         "backpressure vs serial queues; no design-down",
                         "parallelise with per-key lanes + reserved "
                         "owner lane + aging/backpressure; remove "
                         "serial queues/single-worker pools; never buy "
                         "speed by cutting capability or designing to "
                         "the weakest profile"),
}
assert abs(sum(v[0] for v in CONTRACT.values()) - 100.0) < 1e-9

_SKIP_DIRS = frozenset({"__pycache__", ".git", ".venv", "venv",
                        "node_modules"})

# Evidence vocabularies. Each pattern is a *proxy*: presence in the
# department's own source (comments/docstrings included — a stated
# posture is weaker than code, which the disclaimer covers).
_SIGNALS: dict[str, tuple[str, ...]] = {
    "state_persistence": (
        r"\bsqlite3?\b", r"\bDatabase\b", r"\bpersist", r"\bstore\b",
        r"\bschema\b", r"\bmigrat", r"atomic.*write|write.*atomic",
        r"json\.dump", r"\bkv\b", r"\bledger\b"),
    "pipeline_departments": (
        r"\bpipeline\b", r"\bstage\b", r"\bregistry\b", r"\bdispatch\b",
        r"\brouter\b", r"\bdepartment\b", r"\bspecialist\b",
        r"\bqueue\b", r"\bworker\b", r"\bcoordinator\b"),
    "metrics_observability": (
        r"get_logger|logging\.getLogger", r"\bmetrics?\b", r"\bhealth\b",
        r"\bstatus\b", r"\baudit\b", r"\btelemetry\b", r"\bstats\b",
        r"\bobservab", r"\bheartbeat\b"),
    "recovery_supervision": (
        r"\bretry\b", r"\bbackoff\b", r"\bfallback\b", r"\bsupervis",
        r"\brestart\b", r"fail.?open", r"\brecover", r"\btimeout\b",
        r"\bwatchdog\b", r"\bcircuit.?breaker\b"),
    "learning_evolution": (
        r"living_learning|record_action|record_outcome",
        r"\bevolution\b", r"failure_digest|record_failure",
        r"\bfeedback\b", r"\blearn", r"\badapt", r"\bpromot",
        r"deep_eval|benchmark"),
    "standalone_proof": (
        r"def main\(", r"__main__", r"\bdemo\b", r"self.?test",
        r"\bdoctor\b", r"\bstandalone\b", r"\bprobe\b", r"\bsmoke\b"),
    "speed_positive": (
        r"PriorityLaneExecutor|\blanes?\b", r"ThreadPoolExecutor",
        r"asyncio\.gather|create_task", r"\bSemaphore\b",
        r"per.?(key|chat|session|conversation)", r"owner.?(lane|interactive|priority)",
        r"\baging\b", r"\bbackpressure\b", r"\bparallel\b",
        r"\bbatch\b", r"\bcache\b", r"max_workers\s*=\s*[2-9]",
        r"max_workers\s*=\s*[a-z_]", r"\bconcurren"),
    "speed_negative": (
        r"max_workers\s*=\s*1\b", r"\bserial(ly)?\b.{0,40}\b(queue|loop|process)",
        r"single.?(thread|worker)", r"time\.sleep\([^)]*\)\s*#.*poll",
        r"while True:\s*\n[^\n]*time\.sleep", r"\bglobal lock\b",
        r"queue\.Queue\(\)", r"\.join\(\)\s*\n\s*for\b"),
    # Buying speed/simplicity by cutting capability or designing to
    # the weakest machine/profile: flagged + penalised, never credit.
    "design_down": (
        r"disabled (on|for) (termux|mobile|embedded|small|low|weak)",
        r"not (available|supported) on (termux|mobile|embedded|small)",
        r"model_pref\W{0,4}none", r"capabilit\w* (reduced|disabled|cut|removed)",
        r"weakest (machine|profile|device)", r"lowest.?common.?denominator",
        r"skip\w* (on|for) (termux|mobile|embedded)",
        r"too (heavy|slow) for (termux|mobile|embedded|small)"),
}
_COMPILED = {k: [re.compile(p, re.IGNORECASE) for p in v]
             for k, v in _SIGNALS.items()}
# Fast path: plain substring vocabularies counted on lowered text
# (one pass per needle in C, not 40 regex scans per file — the organ
# must itself be super fast over a 3.4k-module tree). Regexes remain
# only for design-down / serial-posture shapes substrings cannot say.
_NEEDLES: dict[str, tuple[str, ...]] = {
    "state_persistence": ("sqlite", "database", "persist", "store",
                          "schema", "migrat", "json.dump", "ledger"),
    "pipeline_departments": ("pipeline", "stage", "registry",
                             "dispatch", "router", "department",
                             "specialist", "queue", "worker",
                             "coordinator"),
    "metrics_observability": ("get_logger", "metric", "health",
                              "status", "audit", "telemetry", "stats",
                              "observab", "heartbeat"),
    "recovery_supervision": ("retry", "backoff", "fallback",
                             "supervis", "restart", "fail_open",
                             "fail-open", "recover", "timeout",
                             "watchdog", "circuit"),
    "learning_evolution": ("living_learning", "record_action",
                           "record_outcome", "evolution",
                           "failure_digest", "record_failure",
                           "feedback", "learn", "adapt", "promot",
                           "deep_eval", "benchmark"),
    "standalone_proof": ("def main(", "__main__", "demo", "self_test",
                         "self-test", "doctor", "standalone", "probe",
                         "smoke"),
    "speed_positive": ("prioritylaneexecutor", "lane",
                       "threadpoolexecutor", "asyncio.gather",
                       "create_task", "semaphore", "per_key",
                       "per-key", "per_chat", "per-chat",
                       "per_session", "owner_lane", "owner-lane",
                       "aging", "backpressure", "parallel", "batch",
                       "cache", "concurren"),
}
_REGEX_GROUPS = ("speed_negative", "design_down")


@dataclass
class DimensionGrade:
    """One contract dimension's verdict on one department."""

    dimension: str
    score: float
    max_score: float
    evidence: dict[str, Any] = field(default_factory=dict)
    flags: list[str] = field(default_factory=list)

    @property
    def ratio(self) -> float:
        """Score as a fraction of the dimension maximum."""
        return self.score / self.max_score if self.max_score else 0.0

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable dict."""
        return {"dimension": self.dimension,
                "score": round(self.score, 2),
                "max_score": self.max_score,
                "ratio": round(self.ratio, 4),
                "evidence": self.evidence, "flags": list(self.flags)}


@dataclass
class DepartmentGrade:
    """Contract grade for one department (package or synthetic)."""

    department: str
    kind: str  # "package" | "contract-special"
    modules: int
    lines: int
    score: float
    grade: str
    completeness_score: float  # 0-100 over the 84 completeness points
    speed_score: float         # 0-100 over the 16 speed points
    dimensions: dict[str, DimensionGrade]
    flags: list[str] = field(default_factory=list)
    weakest_module: str = ""

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable dict."""
        return {
            "department": self.department, "kind": self.kind,
            "modules": self.modules, "lines": self.lines,
            "score": round(self.score, 2), "grade": self.grade,
            "completeness_score": round(self.completeness_score, 2),
            "speed_score": round(self.speed_score, 2),
            "dimensions": {k: v.to_dict() for k, v in
                           sorted(self.dimensions.items())},
            "flags": list(self.flags),
            "weakest_module": self.weakest_module,
        }

    def gap_items(self) -> list[dict[str, Any]]:
        """Ranked work-queue items for this department's weak dimensions."""
        items = []
        scale = math.log2(self.modules + 2)
        for dim, grade in self.dimensions.items():
            if grade.ratio >= 0.85:
                continue
            deficit = grade.max_score - grade.score
            items.append({
                "department": self.department, "kind": self.kind,
                "dimension": dim,
                "score": round(grade.score, 2),
                "max_score": grade.max_score,
                "priority": round(deficit * scale, 2),
                "flags": list(grade.flags),
                "evidence": grade.evidence,
                "next_action": CONTRACT[dim][2],
            })
        return items


@dataclass
class DepartmentReport:
    """Signed output: every department graded, gaps ranked, QA."""

    root: str
    departments: list[DepartmentGrade]
    qa: dict[str, Any] = field(default_factory=dict)

    def weakest(self, limit: int = 15,
                min_modules: int = 5) -> list[DepartmentGrade]:
        """Weakest departments (tiny packages excluded when possible)."""
        pool = [d for d in self.departments
                if d.kind == "contract-special" or d.modules >= min_modules]
        if not pool:
            pool = list(self.departments)
        pool.sort(key=lambda d: (d.score, d.department))
        return pool[:max(0, limit)]

    def work_queue(self, limit: int = 50) -> list[dict[str, Any]]:
        """Global ranked gap queue for evolution/failure organs."""
        items: list[dict[str, Any]] = []
        for dept in self.departments:
            items.extend(dept.gap_items())
        items.sort(key=lambda i: (-i["priority"], i["department"],
                                  i["dimension"]))
        return [{"rank": rank + 1, **item}
                for rank, item in enumerate(items[:max(0, limit)])]

    def find(self, name: str) -> Optional[DepartmentGrade]:
        """Find a department by name or unique suffix."""
        for dept in self.departments:
            if dept.department == name:
                return dept
        hits = [d for d in self.departments
                if d.department.endswith("." + name)
                or d.department == name]
        return hits[0] if len(hits) == 1 else None

    def to_dict(self, limit: int = 15) -> dict[str, Any]:
        """Full JSON payload (schema nomorals.godtier.departments/v1)."""
        scores = sorted(d.score for d in self.departments)
        return {
            "schema": DEPARTMENTS_SCHEMA,
            "disclaimer": DEPARTMENTS_DISCLAIMER,
            "root": self.root,
            "contract": {k: {"max_score": v[0], "mandate": v[1]}
                         for k, v in sorted(CONTRACT.items())},
            "totals": {
                "departments": len(self.departments),
                "score_median": round(scores[len(scores) // 2], 2)
                if scores else 0.0,
                "design_down_flagged": sum(
                    1 for d in self.departments
                    if "designed-to-weakest-profile" in d.flags
                    or "speed-by-cutting" in d.flags),
            },
            "weakest_departments": [d.to_dict()
                                    for d in self.weakest(limit)],
            "departments": [d.to_dict() for d in sorted(
                self.departments,
                key=lambda d: (d.score, d.department))],
            "work_queue": self.work_queue(max(limit * 3, 50)),
            "qa": self.qa,
        }


# ---------------------------------------------------------------------------
# Evidence gathering — one bounded text pass, never imports target code.
# ---------------------------------------------------------------------------

class _Evidence:
    """Per-department text-signal counts with example paths."""

    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.examples: dict[str, list[str]] = {}

    def scan(self, rel_path: str, text: str) -> None:
        """Count every signal vocabulary over one file's text."""
        lowered = text.lower()
        for group, needles in _NEEDLES.items():
            hits = sum(lowered.count(n) for n in needles)
            if hits:
                self._add(group, hits, rel_path)
        for group in _REGEX_GROUPS:
            if group == "design_down" and \
                    rel_path.endswith("godtier/departments.py"):
                continue  # the detector's own vocabulary, not a cut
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
        aliases: dict[str, str] = {}
        for node in _ast.walk(tree):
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
        except_calls: set[int] = set()
        for node in _ast.walk(tree):
            if isinstance(node, _ast.ExceptHandler):
                for sub in _ast.walk(node):
                    if isinstance(sub, _ast.Call):
                        except_calls.add(id(sub))
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.Call):
                continue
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
            if name not in _RECORD_FUNCS:
                continue
            self.record_calls += 1
            if rel_path not in self.record_files \
                    and len(self.record_files) < 5:
                self.record_files.append(rel_path)
            if id(node) in except_calls:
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


def _learning_ratio(wiring: _LearningWiring, keyword_hits: int,
                    size_scale: int,
                    live_stats: Optional[dict[str, Any]]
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
                      learning_wiring: Optional[_LearningWiring] = None,
                      live_learning_stats: Optional[dict[str, Any]] = None,
                      ) -> DepartmentGrade:
    """Grade one department against the ten-dimension contract."""
    lines = sum(m.lines for m in modules)
    nontrivial = [m for m in modules if m.kind != "trivial"]
    dims: dict[str, DimensionGrade] = {}
    flags: list[str] = []

    def put(dim: str, ratio: float, ev: dict[str, Any],
            dim_flags: Optional[list[str]] = None) -> None:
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
    put("surface", surface_ratio,
        {**surface_hits, "all_ratio": round(all_ratio, 3)},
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
    put("pipeline_departments", pipe_ratio,
        {"modules": len(modules), "subpackages": subpkgs,
         "classes": classes,
         "hits": evidence.count("pipeline_departments")},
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

def _extract_gap_data(runtune_py: str) -> dict[str, Any]:
    """AST-extract profile_department_gap() literals; never imports.

    Returns {} when the owners have not exposed gap data yet — the
    checklist then grades on direct tree evidence alone.
    """
    import ast as _ast

    try:
        tree = _ast.parse(runtune_py)
    except SyntaxError:
        return {}
    out: dict[str, Any] = {}
    for node in tree.body:
        if isinstance(node, _ast.Assign) and any(
                isinstance(t, _ast.Name) and t.id == "PROFILE_MEANINGS"
                for t in node.targets):
            meanings = []
            for elt in getattr(node.value, "elts", []):
                if not isinstance(elt, _ast.Dict):
                    continue
                entry = {}
                for key, value in zip(elt.keys, elt.values):
                    if isinstance(key, _ast.Constant):
                        try:
                            entry[str(key.value)] = \
                                _ast.literal_eval(value)
                        except (ValueError, SyntaxError, TypeError):
                            # concatenated strings: join constants
                            parts = [n.value for n in _ast.walk(value)
                                     if isinstance(n, _ast.Constant)
                                     and isinstance(n.value, str)]
                            entry[str(key.value)] = "".join(parts)
                if entry:
                    meanings.append(entry)
            if meanings:
                out["meanings"] = meanings
        if isinstance(node, _ast.FunctionDef) \
                and node.name == "profile_department_gap":
            for sub in _ast.walk(node):
                if isinstance(sub, _ast.Dict):
                    for key, value in zip(sub.keys, sub.values):
                        if isinstance(key, _ast.Constant) \
                                and key.value in ("gaps",
                                                  "capability_rule"):
                            try:
                                out[str(key.value)] = \
                                    _ast.literal_eval(value)
                            except (ValueError, SyntaxError, TypeError):
                                pass
    return out


def _profile_runtime_grade(root: Path, base: Path,
                           modules: list[Any]) -> DepartmentGrade:
    """Grade profile/runtime on its checklist, census headline included.

    Evidence is re-verified against the current tree: the census
    (``docs/PROFILE_RUNTIME_CENSUS.md``) said no switchable per-person
    profile existed and 'profile' meant five things. Each leg below
    credits only what the tree proves today; missing legs stay gaps.
    """
    census = _read(root / "docs" / "PROFILE_RUNTIME_CENSUS.md")
    profile_py = _read(base / "core" / "profile.py")
    runtune_py = _read(base / "core" / "runtune.py")
    profiles_pkg = base / "profiles"
    profiles_text = "".join(_read(p) for p in
                            sorted(profiles_pkg.glob("*.py"))) \
        if profiles_pkg.is_dir() else ""
    cmdline_profile = _read(base / "cmdline" / "commands" / "profile.py")

    kinds = [k for k in ("termux", "mobile", "embedded", "vps", "pc",
                         "workstation") if f'"{k}"' in profile_py
             or f'"{k}"' in runtune_py]
    knobs = [k for k in ("threads", "vcpu", "max_parallel_chats",
                         "max_concurrent_downloads", "context_budget",
                         "mission_max_concurrent", "model_pref",
                         "http_timeout") if k in runtune_py]
    # Owners' gap-flag data, consumed defensively by AST inspection
    # (never importing target code): profile_department_gap() carries
    # the five meanings, the closed census gap, remaining gaps and
    # the capability-invariant rule.
    gap_data = _extract_gap_data(runtune_py)
    # Sizing adoption: who actually consumes the tune / live signals.
    adopters: dict[str, bool] = {}
    probes = {
        "lanes": ["core/lanes.py"],
        "groups": ["agents/partner/group_runtime.py",
                   "agents/partner/group_actors.py"],
        "commands": ["agents/partner/command_lanes.py"],
        "scheduler": ["agents/scheduler.py",
                      "scheduler/unified_scheduler.py"],
        "browser": ["tools/browser.py", "browser/service.py"],
        "tools": ["tools/registry.py"],
        "router": ["llm/router.py"],
    }
    for leg, paths in probes.items():
        adopters[leg] = any(
            re.search(r"build_tune|RuntimeTune|detect_live_signals|"
                      r"LiveSignals|runtune|SizingEnvelope",
                      _read(base / p))
            for p in paths)
    invariants_defined = bool(re.search(
        r"^CAPABILITY_INVARIANTS\s*[:=]", runtune_py, re.MULTILINE))
    invariants_referenced = "CAPABILITY_INVARIANTS" in profile_py \
        or "CAPABILITY_INVARIANTS" in runtune_py
    switchable = bool(profiles_text) and bool(re.search(
        r"switch|active_profile|set_active", profiles_text,
        re.IGNORECASE))
    # Remaining gaps, re-verified against the current tree (a gap
    # another worker closed stops costing grade immediately).
    runtime_text = _read(base / "agents" / "partner" / "runtime.py")
    tune_published = bool(re.search(
        r"""extras\[["']tune["']\]\s*=""", runtime_text))
    nm_profile_env_tune = bool(re.search(
        r"profile_summary|RuntimeTune|build_tune|detect_live_signals",
        cmdline_profile))
    config_text = _read(base / "core" / "config.py")
    settings_match = re.search(
        r"class RuntimeSettings:(.*?)(?=\n@dataclass|\nclass )",
        config_text, re.DOTALL)
    runtime_settings_sizing = bool(settings_match) and any(
        k in settings_match.group(1) for k in
        ("lane_workers", "sizing", "group_actor", "browser_lanes",
         "tool_parallel", "scheduler_width"))
    remaining_gaps: list[str] = []
    if not tune_published:
        remaining_gaps.append(
            "nobody sets context.extras['tune'] in production")
    if not nm_profile_env_tune:
        remaining_gaps.append(
            "nm profile does not show environment tune/live signals")
    if not runtime_settings_sizing:
        remaining_gaps.append(
            "RuntimeSettings lacks sizing fields")
    if not all(adopters.values()):
        remaining_gaps.append(
            "sizing adoption pending: " + ", ".join(
                k for k, v in adopters.items() if not v))
    checklist: dict[str, Any] = {
        "census_source": "docs/PROFILE_RUNTIME_CENSUS.md",
        "census_headline": "no switchable per-person profile; "
                           "'profile' meant five things (at census)",
        "census_gap_closed": switchable,
        "switchable_per_person_profile": switchable,
        "profiles_package": profiles_pkg.is_dir(),
        "profile_meanings": gap_data.get("meanings", []),
        "gap_data_source": "core.runtune.profile_department_gap()"
                           if gap_data else "absent (AST scan)",
        "declared_gaps": gap_data.get("gaps", []),
        "capability_rule": gap_data.get("capability_rule", ""),
        "environment_kinds": kinds,
        "runtune_knobs": knobs,
        "live_signals": "LiveSignals" in profile_py
        and "detect_live_signals" in profile_py,
        "nm_profile_surface": bool(cmdline_profile),
        "nm_profile_env_tune": nm_profile_env_tune,
        "tune_published": tune_published,
        "runtime_settings_sizing_fields": runtime_settings_sizing,
        "sizing_adoption": adopters,
        "remaining_gaps_verified": remaining_gaps,
        "owner_override": bool(re.search(
            r"NM_PROFILE|override|unlimited", profile_py + runtune_py,
            re.IGNORECASE)),
        "capability_invariants_defined": invariants_defined,
        "capability_invariants_referenced": invariants_referenced,
    }
    adoption_ratio = (sum(adopters.values()) / len(adopters)
                      if adopters else 0.0)
    evidence = _Evidence()
    for text, rel in ((profile_py, "nomorals/core/profile.py"),
                      (runtune_py, "nomorals/core/runtune.py"),
                      (profiles_text, "nomorals/profiles/")):
        evidence.scan(rel, text)
    wiring = _LearningWiring("profile-runtime")
    for text, rel in ((profile_py, "nomorals/core/profile.py"),
                      (runtune_py, "nomorals/core/runtune.py"),
                      (profiles_text, "nomorals/profiles/")):
        wiring.scan(rel, text)
    grade = _grade_department(
        "profile-runtime", "contract-special", modules, evidence,
        {"tool": bool(re.search(r"profile", _read(
            base / "tools" / "profile_standalone.py"))),
         "cli": bool(cmdline_profile), "api": False},
        docs_mentions=1 if census else 0, learning_wiring=wiring)
    # Checklist legs adjust the generic grade honestly: adoption and
    # invariants are this department's core contract, not decoration.
    speed = grade.dimensions["speed_starvation"]
    speed.score = round(speed.max_score * max(
        0.0, min(1.0, 0.45 * adoption_ratio
                 + 0.25 * (len(kinds) / 6.0)
                 + 0.15 * (len(knobs) / 8.0)
                 + 0.15 * bool(checklist["live_signals"])
                 - (0.0 if invariants_defined else 0.15))), 2)
    speed.evidence["checklist"] = checklist
    if adoption_ratio < 1.0:
        speed.flags.append("sizing-adoption-incomplete")
    if invariants_referenced and not invariants_defined:
        speed.flags.append("capability-invariants-referenced-undefined")
        grade.flags.append("capability-invariants-referenced-undefined")
    if not switchable:
        grade.flags.append("no-switchable-per-person-profile")
    for gap in remaining_gaps:
        speed.flags.append("profile-gap: " + gap)
    if evidence.count("design_down"):
        grade.flags.append("designed-to-weakest-profile")
    completeness_max = sum(v[0] for k, v in CONTRACT.items()
                           if k != "speed_starvation")
    completeness = sum(d.score for k, d in grade.dimensions.items()
                       if k != "speed_starvation")
    grade.score = round(completeness + speed.score, 2)
    grade.grade = grade_for(grade.score)
    grade.completeness_score = round(
        100 * completeness / completeness_max, 2)
    grade.speed_score = round(
        100 * speed.score / CONTRACT["speed_starvation"][0], 2)
    return grade


# ---------------------------------------------------------------------------
# Studio pipeline + QA + reporting + CLI.
# ---------------------------------------------------------------------------

def build_departments(root: Optional[Path | str] = None,
                      card: Any = None,
                      learning_stats: Optional[dict[str, Any]] = None,
                      ) -> DepartmentReport:
    """Grade every department under ``root`` (default: discovered repo).

    Deterministic and offline for a given tree by default.
    ``learning_stats`` (department -> department_learning_stats
    dict) is opt-in live evidence from the department-learning
    ledger; when supplied, outcomes that demonstrably landed
    credit learning_evolution.
    """
    root_path = Path(root) if root is not None else default_root()
    if not root_path.is_dir():
        raise FileNotFoundError(
            f"departments root is not a directory: {root_path}")
    if card is None:
        card = build_scorecard(root_path)
    base = root_path / "nomorals" if (root_path / "nomorals").is_dir() \
        else root_path

    # Group scorecard modules by top-level department.
    by_dept: dict[str, list[Any]] = {}
    for mod in card.modules:
        parts = mod.module.split(".")
        dept = parts[1] if len(parts) > 1 else parts[0]
        by_dept.setdefault(dept, []).append(mod)

    # Surface evidence: tools/<dept>.py, cmdline commands, api.
    tool_names = {p.stem for p in (base / "tools").glob("*.py")} \
        if (base / "tools").is_dir() else set()
    cli_names = {p.stem for p in (base / "cmdline" / "commands").glob("*.py")} \
        if (base / "cmdline" / "commands").is_dir() else set()
    api_text = ""
    if (base / "api").is_dir():
        api_text = "".join(_read(p) for p in
                           sorted((base / "api").rglob("*.py"))[:50])
    docs_text = ""
    if (root_path / "docs").is_dir():
        docs_text = "\n".join(
            _read(p) for p in sorted((root_path / "docs").glob("*.md")))
    docs_text += _read(root_path / "README.md") \
        + _read(root_path / "ARCHITECTURE.md")

    departments: list[DepartmentGrade] = []
    for dept in sorted(by_dept):
        modules = by_dept[dept]
        evidence = _Evidence()
        wiring = _LearningWiring(dept)
        dept_dir = base / dept
        if dept_dir.is_dir():
            for path in sorted(dept_dir.rglob("*.py")):
                if any(part in _SKIP_DIRS for part in path.parts):
                    continue
                rel = path.relative_to(root_path).as_posix() \
                    if path.is_relative_to(root_path) \
                    else path.as_posix()
                text = _read(path)
                evidence.scan(rel, text)
                wiring.scan(rel, text)
        weakest = min(modules, key=lambda m: (m.score, m.module))
        departments.append(_grade_department(
            dept, "package", modules, evidence,
            {"tool": dept == "tools" or dept in tool_names
             or any(dept in t or t.startswith(dept.rstrip("s"))
                    for t in tool_names),
             "cli": dept == "cmdline" or dept in cli_names
             or any(dept in c or c.startswith(dept.rstrip("s"))
                    for c in cli_names),
             "api": f"nomorals.{dept}" in api_text
             or f"/{dept}" in api_text},
            docs_mentions=docs_text.lower().count(dept.lower()),
            weakest_module=weakest.module,
            learning_wiring=wiring,
            live_learning_stats=(learning_stats or {}).get(dept)))

    # Synthetic profile/runtime department over its spanning modules.
    profile_modules = [m for m in card.modules
                       if m.module in ("nomorals.core.profile",
                                       "nomorals.core.runtune",
                                       "nomorals.core.lanes")
                       or m.module.startswith("nomorals.profiles.")]
    if profile_modules or (base / "core" / "profile.py").is_file():
        departments.append(_profile_runtime_grade(
            root_path, base, profile_modules))

    report = DepartmentReport(root=str(root_path),
                              departments=departments)
    report.qa = _qa(report)
    return report


def _qa(report: DepartmentReport) -> dict[str, Any]:
    """Verify the organ's own arithmetic; failure reported, never hidden."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    check("contract-sums-100",
          abs(sum(v[0] for v in CONTRACT.values()) - 100.0) < 1e-9,
          f"{len(CONTRACT)} dimensions")
    check("scores-in-range",
          all(0.0 <= d.score <= 100.0 for d in report.departments),
          f"{len(report.departments)} departments")
    check("dimension-sums-match",
          all(abs(sum(g.score for g in d.dimensions.values())
                  - d.score) < 0.05 for d in report.departments),
          "score equals sum of dimension scores")
    check("every-department-all-dimensions",
          all(set(d.dimensions) == set(CONTRACT)
              for d in report.departments),
          "no dimension silently skipped")
    queue = report.work_queue(50)
    check("work-queue-ranked",
          [q["priority"] for q in queue]
          == sorted((q["priority"] for q in queue), reverse=True),
          f"{len(queue)} gap items")
    check("learning-wiring-measured",
          all("record_calls" in d.dimensions["learning_evolution"]
              .evidence for d in report.departments),
          "learning_evolution credits AST record_outcome wiring, "
          "keywords capped")
    check("speed-never-outweighs-completeness",
          CONTRACT["speed_starvation"][0]
          < sum(v[0] for k, v in CONTRACT.items()
                if k != "speed_starvation"),
          "speed 16 of 100; completeness 84")
    return {"ok": all(c["ok"] for c in checks), "checks": checks,
            "notes": [DEPARTMENTS_DISCLAIMER]}


def render_departments(report: DepartmentReport,
                       limit: int = 15) -> str:
    """Human weakest-departments ranking with dimension gaps."""
    lines = ["DEPARTMENT CONTRACT — weakest departments",
             DEPARTMENTS_DISCLAIMER, "",
             f"schema={DEPARTMENTS_SCHEMA} root={report.root} "
             f"departments={len(report.departments)} "
             f"qa_ok={report.qa.get('ok')}"]
    for dept in report.weakest(limit):
        weak_dims = sorted(dept.dimensions.values(),
                           key=lambda g: g.ratio)[:4]
        lines.append(
            f"{dept.score:6.1f} {dept.grade:<9} {dept.department} "
            f"[{dept.kind}] modules={dept.modules} lines={dept.lines} "
            f"completeness={dept.completeness_score} "
            f"speed={dept.speed_score} flags={dept.flags or '-'}")
        for dim in weak_dims:
            lines.append(
                f"    {dim.dimension:<24} {dim.score:5.1f}/"
                f"{dim.max_score:.0f} {dim.flags or ''} "
                f"-> {CONTRACT[dim.dimension][2]}")
    lines += ["", "Top gap work queue (evolution/failure consumable):"]
    for item in report.work_queue(20):
        lines.append(
            f"  #{item['rank']:<3} priority={item['priority']:<7} "
            f"{item['department']}.{item['dimension']} "
            f"{item['score']}/{item['max_score']:.0f} {item['flags']}")
    return "\n".join(lines)


def render_department(report: DepartmentReport, name: str) -> str:
    """Human single-department contract report."""
    dept = report.find(name)
    if dept is None:
        raise LookupError(f"no department matches {name!r}")
    lines = [f"DEPARTMENT {dept.department} [{dept.kind}]",
             DEPARTMENTS_DISCLAIMER, "",
             f"score={dept.score} [{dept.grade}] "
             f"completeness={dept.completeness_score} "
             f"speed={dept.speed_score} modules={dept.modules} "
             f"lines={dept.lines} flags={dept.flags}",
             f"weakest_module={dept.weakest_module}"]
    for dim_name in CONTRACT:
        dim = dept.dimensions[dim_name]
        lines.append(f"  {dim_name:<24} {dim.score:5.1f}/"
                     f"{dim.max_score:.0f} flags={dim.flags} "
                     f"evidence={json.dumps(dim.evidence, default=str)[:300]}")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``departments|weakest|department|json`` (nm godtier grammar)."""
    parser = argparse.ArgumentParser(
        prog="nm godtier departments",
        description="Department-contract completeness studio "
                    "(proxies, not proof).")
    parser.add_argument("action", nargs="?", default="weakest",
                        choices=["departments", "weakest",
                                 "department", "json"])
    parser.add_argument("--root", default="")
    parser.add_argument("--name", default="")
    parser.add_argument("--limit", type=int, default=15)
    parser.add_argument(
        "--learning-stats", action="store_true",
        help="credit live department-learning ledger outcomes "
             "(reads $NM_HOME; default grading is tree-only)")
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        live_stats = None
        if args.learning_stats:
            try:
                from ..core.department_learning import \
                    all_department_stats
            except ImportError:  # standalone script: load by path
                import importlib.util as _ilu2

                _spec2 = _ilu2.spec_from_file_location(
                    "department_learning_sibling",
                    Path(__file__).resolve().parent.parent
                    / "core" / "department_learning.py")
                _dl = _ilu2.module_from_spec(_spec2)  # type: ignore[arg-type]
                sys.modules[_spec2.name] = _dl
                _spec2.loader.exec_module(_dl)  # type: ignore[union-attr]
                all_department_stats = _dl.all_department_stats
            live_stats = {row["department"]: row
                          for row in all_department_stats()}
        report = build_departments(args.root or None,
                                   learning_stats=live_stats)
        if args.action in ("departments", "weakest"):
            print(render_departments(report, args.limit))
        elif args.action == "department":
            if not args.name:
                parser.error("department action needs --name")
            print(render_department(report, args.name))
        else:
            print(json.dumps(report.to_dict(args.limit), indent=2,
                             sort_keys=True))
    except (FileNotFoundError, LookupError) as exc:
        print(f"godtier departments: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
