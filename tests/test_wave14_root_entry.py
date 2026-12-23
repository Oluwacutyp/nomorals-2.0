"""Wave 14 worker E: root entry corporations completed.

Thread-safe lazy entry (one load under racing lanes), parallel
preload, metrics/health/QA on every root shim, exit-code recovery
for non-integer CLI returns, correct version ordering/spec gates,
and the weightless-import invariant preserved throughout.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading

import pytest


def _fresh(code: str, env_extra: dict | None = None) -> str:
    env = {"HOME": "/tmp", "NM_HOME": "/tmp/nm-w14e-test",
           "PATH": os.environ.get("PATH", "")}
    env.update(env_extra or {})
    return subprocess.check_output(
        [sys.executable, "-c", code], text=True, env=env,
        cwd=os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))))


def test_bare_import_still_weightless_and_qa_green():
    out = _fresh(
        "import sys, nomorals;"
        "heavy=[m for m in ('nomorals.family','nomorals.cmdline',"
        "'nomorals.core.department_learning') if m in sys.modules];"
        "qa=nomorals.qa_self_check();"
        "print(len(sys.modules), heavy, qa['ok'],"
        " nomorals.health()['learning']['resident'])")
    count, heavy, ok, resident = out.split(None, 3)
    assert int(count) < 100, out
    assert heavy == "[]", out
    assert ok == "True" and resident.strip() == "False", out


def test_entry_lazy_load_one_under_racing_lanes():
    out = _fresh(
        "import threading, nomorals;"
        "results=[];"
        "ts=[threading.Thread(target=lambda: results.append("
        "nomorals.PersistedBus)) for _ in range(8)];"
        "[t.start() for t in ts]; [t.join(10) for t in ts];"
        "print(len(results), all(r is results[0] for r in results),"
        " nomorals.lazy_load_stats()['PersistedBus']['loads'],"
        " nomorals.metrics()['lazy_loads'])")
    assert out.split() == ["8", "True", "1", "1"], out


def test_entry_parallel_preload_and_env_grammar(monkeypatch):
    import nomorals

    result = nomorals.preload("family", "location", parallel=True)
    assert result == {"family": True, "location": True}
    monkeypatch.setenv("NM_EAGER_ENTRY", "0")
    assert nomorals.entry_status()["eager_env"] is False
    monkeypatch.setenv("NM_EAGER_ENTRY", "yes")
    assert nomorals.entry_status()["eager_env"] is True
    assert nomorals.metrics()["preloads"] >= 1


def test_cli_facade_corporation_without_cmdline():
    out = _fresh(
        "import sys; import nomorals.cli as cli;"
        "qa=cli.qa_self_check();"
        "print('nomorals.cmdline' in sys.modules, qa['ok'],"
        " cli.metrics()['lazy_names'] > 100, cli.DEPARTMENT)")
    # QA records learning (core) but must not import cmdline.
    assert out.split() == ["False", "True", "True", "cli-entry"], out


def test_cli_parallel_preload_identical_objects():
    import nomorals.cli as cli
    from nomorals import cmdline

    result = cli.preload("main", "_emit", parallel=True)
    assert result == {"main": True, "_emit": True}
    assert cli.main is cmdline.main
    assert cli.health()["department"] == "cli-entry"


def test_main_exit_code_recovery_and_metrics(monkeypatch):
    import nomorals.__main__ as entry
    import nomorals.cli as cli

    monkeypatch.delenv("NM_TRACEBACK", raising=False)
    monkeypatch.setattr(cli, "main", lambda argv: "seven")
    assert entry.main([]) == 1  # named failure, not int() crash
    monkeypatch.setattr(cli, "main", lambda argv: True)
    assert entry.main([]) == 1
    monkeypatch.setattr(cli, "main", lambda argv: None)
    assert entry.main([]) == 0
    qa = entry.qa_self_check()
    assert qa["ok"], qa
    assert entry.metrics()["dispatches"] >= 3
    assert entry.health()["department"] == "main-entry"


def test_version_ordering_specs_and_qa():
    from nomorals.version import (compare_versions, main,
                                  parse_version, qa_self_check,
                                  satisfies)

    assert compare_versions("2.0.0-dev", "2.0.0-alpha") == -1
    assert compare_versions("2.0.0-rc.3", "2.0.0") == -1
    assert compare_versions("1.0.0-alpha", "1.0.0") == -1
    assert str(parse_version("1.0.0-alpha")) == "1.0.0-alpha"
    assert parse_version("1.0.0-alpha").is_prerelease
    assert satisfies("1.5.2", ">=1.2,<2,!=1.5.0")
    assert not satisfies("2.0.0-rc.1", ">=2")
    with pytest.raises(ValueError, match="banana"):
        satisfies("1.0", ">=banana")
    assert qa_self_check()["ok"]
    assert main([]) == 0
    assert main(["--qa"]) == 0
