"""Wave-14 reconciler: registrations, CLI, grading fixes, compat/api.

Covers the coordinator wiring the five wave-14 workers left behind:
department tools (tier0_rollback/museum_failures/tui), the eight
``nm`` department commands, the two godtier grading defects (root
package evidence never scanned; flat entry modules structurally
capped), compat snapshot/environment specialists, and API
department health routes.  Isolated: temp NM_HOME, no network, no
credentials, no real traffic.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import nomorals.api.department_routes
import nomorals.compat.environment
import nomorals.compat.snapshot
import nomorals.tools.museum_failures
import nomorals.tools.tier0_rollback
import nomorals.tools.tui


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.setenv("NM_COMPAT_SNAPSHOT",
                       str(tmp_path / "snapshots.json"))
    yield


class _FakeRegistry:
    """Decorator-style registry stand-in recording tool specs."""

    def __init__(self):
        self.tools = {}

    def register(self, name, **kwargs):
        def _wrap(fn):
            self.tools[name] = (fn, kwargs)
            return fn

        return _wrap


@pytest.mark.parametrize("module,name", [
    (nomorals.tools.tier0_rollback, "tier0_rollback_department"),
    (nomorals.tools.museum_failures, "museum_failures_department"),
    (nomorals.tools.tui, "tui_department"),
])
def test_department_tools_register_and_delegate(module, name):
    registry = _FakeRegistry()
    module.register(registry)
    assert list(registry.tools) == [name]
    fn, spec = registry.tools[name]
    assert spec["capability"] == "fs.read"
    for action in ("health", "metrics", "learning"):
        result = fn(action)
        assert result["ok"] is True, (name, action, result)
    assert fn("nope")["ok"] is False


def test_registry_builtins_include_wave14_tools():
    from nomorals.tools.registry import ToolRegistry

    registry = ToolRegistry().register_builtins()
    for name in ("tier0_rollback_department",
                 "museum_failures_department", "tui_department",
                 "builders_proxy_traffic", "exporter_corpus"):
        assert name in registry._tools, name
    assert registry.failed_modules() == []


@pytest.mark.parametrize("command", [
    "tier0-rollback", "museum-failures", "archives", "verification",
    "console", "careers", "assets", "retrieval",
])
def test_cli_department_commands_parse(command):
    from nomorals.cmdline.parser import command_index, parse_cli_args

    assert command in {name for name, _a, _h in command_index()}
    args = parse_cli_args([command, "health"])
    assert args.command == command
    assert args.studio_args == ["health"]


def test_cli_census_and_dispatch_specs():
    from nomorals.cmdline.dispatch import _COMMANDS, _LAZY_HANDLERS
    from nomorals.cmdline.parser import CLI_ALIASES, command_index

    assert len(command_index()) == 253
    for command in ("tier0-rollback", "museum-failures", "archives",
                    "verification", "console", "careers", "assets",
                    "retrieval", "hijack-guard"):
        assert command in CLI_ALIASES
        assert _COMMANDS[command].needs_context is False
        handler = _COMMANDS[command].handler
        assert callable(handler)
    assert "_cmd_archives" in _LAZY_HANDLERS


def test_cli_handler_delegates_to_department_main(capsys):
    from nomorals.cmdline.commands.studios import _cmd_archives
    from nomorals.cmdline.parser import parse_cli_args

    assert _cmd_archives(parse_cli_args(["archives", "health"]),
                         None) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["department"] == "archives"


def _write_tree(root: Path) -> None:
    pkg = root / "nomorals"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text(
        '"""Entry corporation: health metrics learning qa."""\n'
        '__all__ = ["DEPARTMENT", "SCHEMA", "health", "metrics",\n'
        '           "qa_self_check", "main"]\n'
        'DEPARTMENT = "entry"\nSCHEMA = "nomorals.entry/v1"\n'
        "def _record_outcome(action, success):\n"
        "    from nomorals.core.department_learning import record_outcome\n"
        "    return record_outcome(DEPARTMENT, action, success)\n"
        "def metrics():\n    return {'department': DEPARTMENT}\n"
        "def health():\n    return {'ok': True, 'metrics': metrics()}\n"
        "def qa_self_check():\n    return {'ok': True}\n"
        "def main(argv=None):\n    return 0\n",
        encoding="utf-8")
    (pkg / "version.py").write_text(
        '"""Version entry: health metrics learning qa main."""\n'
        '__all__ = ["DEPARTMENT", "SCHEMA", "health", "metrics",\n'
        '           "qa_self_check", "main"]\n'
        'DEPARTMENT = "version"\nSCHEMA = "nomorals.version/v1"\n'
        "def _record_outcome(action, success):\n"
        "    from nomorals.core.department_learning import record_outcome\n"
        "    return record_outcome(DEPARTMENT, action, success)\n"
        "def metrics():\n    return {'department': DEPARTMENT}\n"
        "def health():\n    return {'ok': True}\n"
        "def qa_self_check():\n    return {'ok': True}\n"
        "def main(argv=None):\n    return 0\n",
        encoding="utf-8")
    (pkg / "plain.py").write_text(
        '"""Plain flat module with no entry corporation."""\n'
        "def helper(value):\n    return value + 1\n",
        encoding="utf-8")


def test_grading_root_package_evidence_scanned(tmp_path):
    from nomorals.godtier.departments import build_departments

    _write_tree(tmp_path)
    report = build_departments(tmp_path, workers=1)
    root = report.find("nomorals")
    assert root is not None
    # Before the fix the root graded on zero files (38.21 on the real
    # tree): every evidence dimension floored.  Now __init__ is scanned.
    assert root.dimensions["metrics_observability"].score > 0
    assert root.dimensions["learning_evolution"].score > 0
    assert root.score > 50


def test_grading_entry_posture_credits_real_verbs_only(tmp_path):
    from nomorals.godtier.departments import build_departments

    _write_tree(tmp_path)
    report = build_departments(tmp_path, workers=1)
    version = report.find("version")
    plain = report.find("plain")
    assert version is not None and plain is not None
    surface = version.dimensions["surface"]
    assert surface.evidence["entry_posture"]["verbs_present"] == 7
    assert surface.score == surface.max_score
    pipeline = version.dimensions["pipeline_departments"]
    assert pipeline.evidence["entry_pipeline_ratio"] > 0.7
    # A flat module without entry verbs earns no posture credit.
    assert "entry_posture" not in \
        plain.dimensions["surface"].evidence
    assert plain.dimensions["surface"].score < surface.score


def test_compat_snapshot_capture_diff_history(tmp_path):
    from nomorals.compat.snapshot import (
        capture_snapshot,
        diff_many,
        qa_self_check,
        snapshot_history,
    )

    assert qa_self_check()["ok"]
    census = {"summary": {}, "features": [
        {"name": "alpha", "present": True, "version": "1.0",
         "version_status": "ok"}], "binaries": []}
    target = tmp_path / "snap.json"
    capture_snapshot(target, census=census, record=False)
    second = capture_snapshot(target, census=census, record=False)
    assert second["diff"]["gained"] == []
    assert snapshot_history(target)["count"] == 2
    assert len(diff_many([(second["snapshot"],
                           second["snapshot"])] * 3, workers=0)) == 3


def test_compat_environment_plan_and_readiness():
    from nomorals.compat.environment import (
        environment_report,
        qa_self_check,
        readiness,
        remediation_plan,
    )

    assert qa_self_check()["ok"]
    degraded = {"features": [
        {"name": "beta", "available": False,
         "version_status": "absent", "install": "pip install beta",
         "fallback": "stdlib beta"}]}
    assert readiness(degraded)["verdict"] == "degraded-complete"
    assert remediation_plan(degraded)["gaps"][0]["name"] == "beta"
    report = environment_report(degraded, record=False)
    assert all(isinstance(v, bool) for v in report["env"].values())


def test_api_department_routes_register_and_delegate():
    from nomorals.api.department_routes import (
        DEPARTMENT_ROUTES,
        department_health,
        health_many,
        qa_self_check,
    )

    assert qa_self_check()["ok"]
    assert set(DEPARTMENT_ROUTES) >= {
        "tier0_rollback", "museum_failures", "tui", "archives",
        "verification", "console", "careers", "assets", "retrieval",
        "compat"}
    row = department_health("archives")
    assert row["ok"] and row["health"]["department"] == "archives"
    sweep = health_many(["compat", "tui"], workers=0)
    assert sweep["count"] == 2


def test_hijack_guard_tool_and_cli_wired():
    from nomorals.cmdline.parser import parse_cli_args
    from nomorals.tools.hijack_guard import register

    class FakeRegistry:
        def __init__(self):
            self.tools = {}

        def register(self, name, **meta):
            def deco(fn):
                self.tools[name] = (fn, meta)
                return fn
            return deco

    reg = FakeRegistry()
    register(reg)
    fn, meta = reg.tools["hijack_guard"]
    assert meta["capability"] == "fs.read"
    # Devon direct / override / self-provisioning never caged.
    assert fn(action="check", path="anywhere/x.py",
              instruction="self-provision", prefixes=(),
              source="owner")["ok"] is True
    assert fn(action="health")["ok"] is True
    args = parse_cli_args(["hijack-guard", "health"])
    assert args.command == "hijack-guard"
    assert args.studio_args == ["health"]


def test_finance_journal_tool_and_cli_wired(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from nomorals.cmdline.parser import parse_cli_args
    from nomorals.finance import trading_journal as tj

    journal = tmp_path / "trading_journal.jsonl"
    journal.write_text('{"pnl": 1}\nnot json\n', encoding="utf-8")
    monkeypatch.setattr(tj, "journal_path", lambda settings=None: journal)
    args = parse_cli_args(
        ["finance", "journal", "--journal-verb", "inspect"])
    assert args.action == "journal"
    assert args.journal_verb == "inspect"
    from nomorals.cmdline.commands.finance import _cmd_finance

    assert _cmd_finance(args, SimpleNamespace(settings=None)) == 0
