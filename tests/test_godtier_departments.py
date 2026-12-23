"""Department contract: completeness + speed grading, profile truth."""

import json
from pathlib import Path

import pytest

from nomorals.godtier.departments import (
    CONTRACT,
    DEPARTMENTS_SCHEMA,
    build_departments,
    main,
    render_departments,
)

STRONG = '''"""Strong department: surface, state, pipeline, QA, speed."""

__all__ = ["Widget", "build_widget", "main"]

import logging
from concurrent.futures import ThreadPoolExecutor

_log = logging.getLogger(__name__)


class Widget:
    """A complete widget with a durable store and pipeline."""

    def __init__(self) -> None:
        self.store = {}
        self.registry = {}
        self.metrics = {"health": "ok", "status": "ready"}

    def render(self, width: int) -> str:
        """Render with retry/fallback and outcome recording."""
        try:
            if width <= 0:
                raise ValueError("width must be positive")
            return "x" * width
        except ValueError:
            _log.warning("render fallback")
            raise


def build_widget(width: int) -> Widget:
    """Build via per-key lanes; record outcome for living_learning."""
    pool = ThreadPoolExecutor(max_workers=8)
    futures = [pool.submit(Widget().render, width)]
    record_action = futures[0].result
    return Widget()


def main() -> int:
    """Standalone entry point / doctor probe."""
    print(build_widget(2).render(2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

WEAK = '''# serial queue, no surface, no tests, capability cut for speed
import queue
import time

_q = queue.Queue()


def run(items):
    for item in items:
        _q.put(item)
    while not _q.empty():
        time.sleep(0.1)
        print(_q.get())
    return "not available on termux"
'''


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture()
def tree(tmp_path: Path) -> Path:
    _write(tmp_path / "nomorals" / "__init__.py", '"""Fixture."""\n')
    for dept, body in (("strongdept", STRONG), ("weakdept", WEAK)):
        pkg = tmp_path / "nomorals" / dept
        _write(pkg / "__init__.py", f'"""{dept}."""\n')
        for i in range(5):
            _write(pkg / f"mod{i}.py", body)
    _write(tmp_path / "nomorals" / "tools" / "__init__.py", "")
    _write(tmp_path / "nomorals" / "tools" / "strongdept.py",
           '"""Tool surface."""\n')
    _write(tmp_path / "tests" / "test_strongdept.py",
           "from nomorals.strongdept.mod0 import build_widget\n\n\n"
           "def test_build():\n    assert build_widget(2)\n")
    _write(tmp_path / "docs" / "STRONGDEPT.md",
           "# strongdept\nThe strongdept department.\n")
    return tmp_path


def test_contract_sums_and_speed_never_outweighs_completeness():
    assert abs(sum(v[0] for v in CONTRACT.values()) - 100.0) < 1e-9
    assert CONTRACT["speed_starvation"][0] == 16.0
    completeness = sum(v[0] for k, v in CONTRACT.items()
                       if k != "speed_starvation")
    assert completeness == 84.0


def test_strong_department_beats_weak_and_weak_flagged(tree):
    report = build_departments(tree)
    assert report.qa["ok"], report.qa
    strong = report.find("strongdept")
    weak = report.find("weakdept")
    assert strong is not None and weak is not None
    assert strong.score > weak.score + 20
    assert set(strong.dimensions) == set(CONTRACT)
    # Design-down: capability cut flagged + penalised, never credited.
    assert "designed-to-weakest-profile" in weak.flags
    assert weak.dimensions["speed_starvation"].score < \
        CONTRACT["speed_starvation"][0] * 0.6
    assert weak.dimensions["qa_tests"].evidence["tested_ratio"] == 0.0
    # Work queue is ranked and consumable.
    queue = report.work_queue(20)
    assert queue and queue[0]["rank"] == 1
    assert [q["priority"] for q in queue] == sorted(
        (q["priority"] for q in queue), reverse=True)
    assert all(q["next_action"] for q in queue)


def test_json_schema_and_render(tree):
    report = build_departments(tree)
    payload = report.to_dict(5)
    assert payload["schema"] == DEPARTMENTS_SCHEMA
    json.dumps(payload)  # serialisable
    assert "proxies, not proof" in payload["disclaimer"]
    assert "never gates the owner" in payload["disclaimer"]
    text = render_departments(report, 5)
    assert "DEPARTMENT CONTRACT" in text
    assert "weakdept" in text


def test_cli_main(tree, capsys):
    assert main(["weakest", "--root", str(tree), "--limit", "5"]) == 0
    assert "weakdept" in capsys.readouterr().out
    assert main(["department", "--root", str(tree),
                 "--name", "strongdept"]) == 0
    assert "DEPARTMENT strongdept" in capsys.readouterr().out
    assert main(["department", "--root", str(tree),
                 "--name", "nope"]) == 2


def test_profile_runtime_truth_not_stale_census(tmp_path):
    """Switchable profile exists: census gap closed, gaps re-verified."""
    _write(tmp_path / "nomorals" / "__init__.py", '"""Fixture."""\n')
    _write(tmp_path / "nomorals" / "core" / "__init__.py", "")
    _write(tmp_path / "nomorals" / "core" / "profile.py",
           '"""Env profile."""\n\n__all__ = ["EnvironmentProfile", '
           '"LiveSignals", "detect_live_signals"]\n\n'
           'KINDS = ("termux", "mobile", "embedded", "vps", "pc", '
           '"workstation")\n\n\n'
           'class EnvironmentProfile:\n    """Envelope."""\n\n\n'
           'class LiveSignals:\n    """Live."""\n\n\n'
           'def detect_live_signals():\n    """Probe."""\n    return None\n')
    _write(tmp_path / "nomorals" / "core" / "runtune.py",
           '"""Runtime tune."""\n\n__all__ = ["RuntimeTune", '
           '"profile_department_gap"]\n\n'
           'CAPABILITY_INVARIANTS = {"context_budget_tokens": 12000, '
           '"model_pref": "any"}\n'
           'PROFILE_MEANINGS = ({"id": "environment_envelope", '
           '"meaning": "machine kind", "handle": "core/profile.py", '
           '"status": "works"},)\n'
           'KNOBS = "threads vcpu max_parallel_chats '
           'max_concurrent_downloads context_budget '
           'mission_max_concurrent model_pref http_timeout '
           'NM_PROFILE override unlimited"\n\n\n'
           'def profile_department_gap():\n'
           '    """Gap data."""\n'
           '    return {"gaps": ["declared gap one"], '
           '"capability_rule": "fast never means design down"}\n\n\n'
           'class RuntimeTune:\n    """Tune."""\n')
    _write(tmp_path / "nomorals" / "profiles" / "__init__.py", "")
    _write(tmp_path / "nomorals" / "profiles" / "service.py",
           '"""Profile service."""\n\n__all__ = ["ProfileService"]\n\n\n'
           'class ProfileService:\n'
           '    """Switchable per-person profile, active per chat."""\n\n'
           '    def switch(self, chat_key: str, profile_id: str):\n'
           '        """Set active_profile for a chat."""\n'
           '        return profile_id\n')
    _write(tmp_path / "docs" / "PROFILE_RUNTIME_CENSUS.md",
           "# Census\nNo switchable per-person user profile exists.\n")
    report = build_departments(tmp_path)
    dept = report.find("profile-runtime")
    assert dept is not None and dept.kind == "contract-special"
    checklist = dept.dimensions["speed_starvation"].evidence["checklist"]
    assert checklist["census_gap_closed"] is True
    assert checklist["switchable_per_person_profile"] is True
    assert checklist["declared_gaps"] == ["declared gap one"]
    assert checklist["capability_invariants_defined"] is True
    assert "no-switchable-per-person-profile" not in dept.flags
    # Remaining gaps are verified, not assumed from the census.
    assert checklist["remaining_gaps_verified"]


def test_tool_action_departments(tree):
    from nomorals.tools.godtier import register

    tools = {}

    class FakeRegistry:
        def register(self, name, **kwargs):
            def deco(fn):
                tools[name] = fn
                return fn
            return deco

    register(FakeRegistry())
    out = tools["godtier_scorecard"](action="departments",
                                     root=str(tree), limit=5)
    assert out["ok"], out
    assert out["departments"]["schema"] == DEPARTMENTS_SCHEMA
    one = tools["godtier_scorecard"](action="departments",
                                     root=str(tree), name="weakdept")
    assert one["ok"] and one["department"]["department"] == "weakdept"
