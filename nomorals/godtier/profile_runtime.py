"""Profile/runtime contract-special department.

Grades the spanning profile/runtime department on its own
checklist — switchable per-person profile, environment kinds,
runtune knobs, sizing adoption by lanes/groups/commands/scheduler/
browser/tools/router, capability invariants, owner override —
re-verified against the current tree by AST/text inspection
(target code is never imported).  A gap the tree has closed stops
costing grade; a gap still open stays flagged with its evidence.
Capability is invariant across profiles; only sizing adapts.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .contract import CONTRACT, DepartmentGrade
from .evidence import (
    Evidence as _Evidence,
)
from .evidence import (
    LearningWiring as _LearningWiring,
)
from .evidence import (
    grade_department as _grade_department,
)
from .evidence import (
    read_text as _read,
)
from .records import grade_for

__all__ = ["extract_gap_data", "profile_runtime_grade"]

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


extract_gap_data = _extract_gap_data
profile_runtime_grade = _profile_runtime_grade
