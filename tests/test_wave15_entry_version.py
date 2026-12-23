"""Wave 15 worker D: entry/version completion, honestly proven.

``python -m nomorals --version``/``-V`` answer from the single
version source without importing the CLI estate (owner can disable
the fast path and delegate); ``SystemExit`` from argparse is
recorded with a true label and re-raised untouched; the version
standalone rejects unknown arguments instead of printing the
version and exiting 0; packaging metadata cannot drift from
``nomorals.version.__version__``; bare ``import nomorals`` stays
weightless.  No capability removed: every pre-wave-15 behaviour
that was correct is pinned here or in the wave-13/14 entry tests.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import tomllib

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _run(argv: list[str], env_extra: dict | None = None):
    env = {"HOME": "/tmp", "NM_HOME": "/tmp/nm-w15d-test",
           "PATH": os.environ.get("PATH", "")}
    env.update(env_extra or {})
    return subprocess.run(
        [sys.executable, *argv], text=True, env=env, cwd=REPO,
        capture_output=True, timeout=120)


def _fresh(code: str, env_extra: dict | None = None) -> str:
    proc = _run(["-c", code], env_extra)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


# ── version truth: one source, every surface ────────────────────────

def test_version_single_source_across_surfaces():
    import nomorals
    from nomorals import version as version_mod

    with open(os.path.join(REPO, "pyproject.toml"), "rb") as fh:
        packaged = tomllib.load(fh)["project"]["version"]
    assert packaged == version_mod.__version__
    assert nomorals.__version__ == version_mod.__version__
    assert version_mod.format_version() == \
        f"nomorals {version_mod.__version__}"
    assert str(version_mod.version_info) == version_mod.__version__


def test_m_nomorals_version_and_dash_v():
    from nomorals.version import format_version

    for token in ("--version", "-V"):
        proc = _run(["-m", "nomorals", token])
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.strip() == format_version()


def test_version_fastpath_never_imports_cli():
    out = _fresh(
        "import sys; import nomorals.__main__ as entry;"
        "code=entry.main(['--version']);"
        "print(code, 'nomorals.cmdline' in sys.modules,"
        " entry.metrics()['version_fastpaths'])")
    lines = out.strip().splitlines()
    assert lines[0].startswith("nomorals ")
    assert lines[1].split() == ["0", "False", "1"]


def test_version_fastpath_owner_override_delegates(monkeypatch):
    import nomorals.__main__ as entry
    import nomorals.cli as cli

    seen = []
    monkeypatch.setattr(
        cli, "main", lambda argv: seen.append(argv) or 7)
    # Fast path on (default): CLI dispatcher is never consulted.
    monkeypatch.delenv("NM_MAIN_ENTRY_FASTPATH", raising=False)
    assert entry.main(["--version"]) == 0
    assert seen == []
    # Owner override off: the exact token delegates to the CLI.
    monkeypatch.setenv("NM_MAIN_ENTRY_FASTPATH", "0")
    assert entry.main(["--version"]) == 7
    assert seen == [["--version"]]
    # Non-exact argv always delegates, fast path or not.
    monkeypatch.delenv("NM_MAIN_ENTRY_FASTPATH", raising=False)
    assert entry.main(["--version", "extra"]) == 7
    assert entry.main(["--json", "--version"]) == 7


# ── exit-code contract ──────────────────────────────────────────────

def test_m_nomorals_exit_codes():
    assert _run(["-m", "nomorals", "--help"]).returncode == 0
    assert _run(["-m", "nomorals"]).returncode == 2
    assert _run(["-m", "nomorals", "boguscmd-w15"]).returncode == 2
    assert _run(["-m", "nomorals", "--bogus-w15"]).returncode == 2


def test_system_exit_recorded_true_label_and_reraised(monkeypatch):
    import nomorals.__main__ as entry
    import nomorals.cli as cli

    before = entry.metrics()
    monkeypatch.setattr(
        cli, "main",
        lambda argv: (_ for _ in ()).throw(SystemExit(2)))
    with pytest.raises(SystemExit) as caught:
        entry.main(["bogus"])
    assert caught.value.code == 2
    monkeypatch.setattr(
        cli, "main",
        lambda argv: (_ for _ in ()).throw(SystemExit(0)))
    with pytest.raises(SystemExit):
        entry.main(["--help"])
    after = entry.metrics()
    assert after["system_exits"] - before["system_exits"] == 2
    assert after["failures"] - before["failures"] == 1
    assert after["successes"] - before["successes"] == 1
    assert after["last_exit_code"] == 0
    assert after["last_error"] == ""


def test_traceback_override_still_records_failure(monkeypatch):
    import nomorals.__main__ as entry
    import nomorals.cli as cli

    def boom(argv):
        raise RuntimeError("w15 boom")

    monkeypatch.setattr(cli, "main", boom)
    monkeypatch.setenv("NM_TRACEBACK", "1")
    before = entry.metrics()["failures"]
    with pytest.raises(RuntimeError, match="w15 boom"):
        entry.main([])
    assert entry.metrics()["failures"] == before + 1
    assert "w15 boom" in entry.metrics()["last_error"]


def test_non_string_argv_named_failure(monkeypatch):
    import nomorals.__main__ as entry

    monkeypatch.delenv("NM_TRACEBACK", raising=False)
    assert entry.main([42]) == 1  # type: ignore[list-item]


def test_boot_timing_owner_env(monkeypatch, capsys):
    import nomorals.__main__ as entry
    import nomorals.cli as cli

    monkeypatch.setattr(cli, "main", lambda argv: 0)
    monkeypatch.setenv("NM_BOOT_TIMING", "yes")
    assert entry.main(["status"]) == 0
    assert "dispatch" in capsys.readouterr().err


def test_entry_qa_and_health_honest():
    import nomorals.__main__ as entry

    qa = entry.qa_self_check()
    assert qa["ok"], qa
    for check in ("version_fastpath", "system_exit_reraised",
                  "success_code", "interrupt_130"):
        assert qa["checks"][check], qa
    health = entry.health()
    assert health["department"] == "main-entry"
    assert health["ok"] is True


# ── version standalone: honest CLI ──────────────────────────────────

def test_m_version_standalone_contract():
    from nomorals.version import __version__

    bare = _run(["-m", "nomorals.version"])
    assert bare.returncode == 0
    assert bare.stdout.strip() == __version__
    for token in ("--version", "-V"):
        proc = _run(["-m", "nomorals.version", token])
        assert proc.returncode == 0
        assert proc.stdout.strip() == __version__
    help_proc = _run(["-m", "nomorals.version", "--help"])
    assert help_proc.returncode == 0
    assert "usage" in help_proc.stdout.lower()
    # Unknown input is a usage error, never version-and-exit-0.
    bogus = _run(["-m", "nomorals.version", "--bogus-w15"])
    assert bogus.returncode == 2
    assert bogus.stdout.strip() == ""
    assert "bogus-w15" in bogus.stderr
    extra = _run(["-m", "nomorals.version", "qa", "extra"])
    assert extra.returncode == 2


def test_m_version_json_and_qa_json():
    from nomorals.version import __version__

    proc = _run(["-m", "nomorals.version", "--json"])
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["version"] == __version__
    assert payload["department"] == "version"
    qa = _run(["-m", "nomorals.version", "--qa", "--json"])
    assert qa.returncode == 0, qa.stderr
    assert json.loads(qa.stdout)["ok"] is True


def test_version_main_in_process(capsys):
    from nomorals.version import __version__, main

    assert main([]) == 0
    assert capsys.readouterr().out.strip() == __version__
    assert main(["--bogus-w15"]) == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "bogus-w15" in captured.err
    assert main(["--help"]) == 0
    assert "usage" in capsys.readouterr().out.lower()


def test_version_validation_and_empty_spec():
    from nomorals.version import VersionInfo, parse_version, satisfies

    with pytest.raises(ValueError, match="empty"):
        satisfies("1.0", "")
    with pytest.raises(ValueError, match="empty"):
        satisfies("1.0", " , ")
    with pytest.raises(ValueError):
        VersionInfo(1, 0, 0, "banana")
    with pytest.raises(ValueError):
        VersionInfo(-1, 0, 0)
    with pytest.raises(ValueError):
        VersionInfo(True, 0, 0)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="unparseable"):
        parse_version("9" * 40 + ".0.0")
    assert parse_version("1.0.0-rc1").releaselevel == "candidate"


def test_version_qa_and_health_honest():
    from nomorals.version import health, qa_self_check

    qa = qa_self_check()
    assert qa["ok"], qa
    for check in ("canonical", "ordering", "unknown_arg_rejected",
                  "empty_spec_rejected", "single_source_format"):
        assert qa["checks"][check], qa
    report = health()
    assert report["ok"] is True
    assert report["version"] == qa["metrics"]["version"]


# ── boot stays weightless ───────────────────────────────────────────

def test_bare_import_weightless_and_fast_relative():
    out = _fresh(
        "import sys, nomorals;"
        "heavy=[m for m in ('nomorals.cmdline','nomorals.family',"
        "'nomorals.core.department_learning') if m in sys.modules];"
        "print(len(sys.modules), heavy)")
    count, heavy = out.split(None, 1)
    assert int(count) < 100, out
    assert heavy.strip() == "[]", out

    def _best_ms(code: str) -> float:
        best = float("inf")
        for _ in range(3):
            started = time.perf_counter()
            _fresh(code)
            best = min(best, (time.perf_counter() - started) * 1000)
        return best

    # Importing the package adds a small, bounded cost over a bare
    # interpreter — proof no heavy organ rides the front door, even
    # on a loaded box (absolute ms would be load theatre).
    delta = _best_ms("import nomorals") - _best_ms("pass")
    assert delta < 500, delta
