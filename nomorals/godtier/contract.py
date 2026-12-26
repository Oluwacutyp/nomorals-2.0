"""Contract department: the corporation completeness contract.

Ten dimensions (surface, state, pipeline, QA, metrics, recovery,
learning, docs, standalone proof, speed/starvation), their maxima
and mandates, the evidence vocabularies, and the grade records.
Completeness dimensions sum to 84, speed_starvation is 16: speed
matters enormously and can never outweigh covering the domain.
Signals are proxies, not proof; the organ advises, never gates.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

from .records import DISCLAIMER as _SCORECARD_DISCLAIMER

__all__ = [
    "CONTRACT", "DEPARTMENTS_DISCLAIMER", "DEPARTMENTS_SCHEMA",
    "DepartmentGrade", "DepartmentReport", "DimensionGrade",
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
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise TypeError("limit must be an integer")
        if isinstance(min_modules, bool) or not isinstance(
                min_modules, int):
            raise TypeError("min_modules must be an integer "
                            "(0 judges every department)")
        if limit < 0 or min_modules < 0:
            raise ValueError("limit/min_modules must be >= 0")
        pool = [d for d in self.departments
                if d.kind == "contract-special" or d.modules >= min_modules]
        if not pool:
            pool = list(self.departments)
        pool.sort(key=lambda d: (d.score, d.department))
        return pool[:max(0, limit)]

    def work_queue(self, limit: int = 50) -> list[dict[str, Any]]:
        """Global ranked gap queue for evolution/failure organs."""
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise TypeError("limit must be an integer")
        if limit < 0:
            raise ValueError("limit must be at least 0")
        items: list[dict[str, Any]] = []
        for dept in self.departments:
            items.extend(dept.gap_items())
        items.sort(key=lambda i: (-i["priority"], i["department"],
                                  i["dimension"]))
        return [{"rank": rank + 1, **item}
                for rank, item in enumerate(items[:max(0, limit)])]

    def find(self, name: str) -> DepartmentGrade | None:
        """Find a department by name or unique suffix."""
        if not isinstance(name, str) or not name.strip():
            raise TypeError("name must be a non-empty string")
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
                # True median (mean of the middle pair when even),
                # not the upper-middle element.
                "score_median": round(
                    (scores[len(scores) // 2] if len(scores) % 2
                     else (scores[len(scores) // 2 - 1]
                           + scores[len(scores) // 2]) / 2.0), 2)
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


# Public aliases for sibling departments.
SKIP_DIRS = _SKIP_DIRS
SIGNALS = _SIGNALS
COMPILED_SIGNALS = _COMPILED
NEEDLES = _NEEDLES
REGEX_GROUPS = _REGEX_GROUPS
