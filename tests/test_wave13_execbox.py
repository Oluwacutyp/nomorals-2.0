"""Wave-13 execbox: languages/aliases, args/env, caps, project green."""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

import nomorals.execbox as execbox
from nomorals.execbox import CodeRunner, normalize_language, resolve_timeout
from nomorals.execbox.department import qa_self_check, resolve_workers


def _box() -> CodeRunner:
    return CodeRunner(SimpleNamespace(router=None))


def _available(lang: str) -> bool:
    return _box().languages()[lang].available


def test_registry_breadth_and_aliases():
    langs = _box().languages()
    assert len(langs) >= 30
    for alias, canonical in (("py", "python"), ("js", "javascript"),
                             ("ts", "typescript"), ("sh", "bash"),
                             ("c++", "cpp"), ("rs", "rust"),
                             ("sql", "sqlite"), ("pwsh", "powershell")):
        assert normalize_language(alias) == canonical
    assert "py" in langs["python"].aliases
    # Caller mutation cannot poison the probe cache.
    langs["python"].available = False
    assert _box().languages()["python"].available


def test_detection_fixes():
    box = _box()
    assert box.detect_language("#!/usr/bin/python3.11\nx = 1") == "python"
    assert box.detect_language("#!/usr/bin/env -S ruby -w\nx = 1") == "ruby"
    assert box.detect_language(
        "#include <iostream>\nint main(){std::cout<<1;}") == "cpp"
    assert box.detect_language(
        "import fs from 'fs';\nconsole.log(1)") == "javascript"
    assert box.detect_language("SELECT a FROM t WHERE a > 1") == "sqlite"
    assert box.detect_language("", "main.zig") == "zig"
    assert box.detect_language("", "app.tsx") == "typescript"


@pytest.mark.parametrize("code,lang,canonical", [
    ("print(40 + 2)", "py", "python"),
    ("console.log(40 + 2)", "js", "javascript"),
    ("echo $((40 + 2))", "sh", "bash"),
    ("SELECT 40 + 2;", "sql", "sqlite"),
])
def test_alias_runs(code, lang, canonical):
    if not _available(canonical):
        pytest.skip(f"{canonical} not installed")
    result = _box().run(code, lang=lang)
    assert result["ok"] and result["language"] == canonical
    assert "42" in result["stdout"]


def test_typescript_and_zsh_runs():
    if _available("typescript"):
        result = _box().run("const x: number = 21; console.log(x * 2)",
                            lang="ts")
        assert result["ok"] and "42" in result["stdout"]
    if _available("zsh"):
        result = _box().run("echo $((40 + 2))", lang="zsh")
        assert result["ok"] and "42" in result["stdout"]


def test_args_and_env_reach_the_program():
    result = _box().run(
        "import os, sys; print(os.environ.get('MY_FLAG'), sys.argv[1])",
        lang="python", args=["a b"], env={"MY_FLAG": "yes"})
    assert result["ok"]
    assert result["stdout"].strip() == "yes a b"
    # Injection keys stay scrubbed even for explicit env.
    result = _box().run(
        "import os; print(os.environ.get('LD_PRELOAD'))",
        lang="python", env={"LD_PRELOAD": "/evil.so"})
    assert result["stdout"].strip() == "None"


def test_small_timeout_honored_and_caps_owner_overridable(monkeypatch):
    result = _box().run("import time; time.sleep(2)", lang="python",
                        timeout=0.3)
    assert result["timed_out"] and result["timeout_s"] == 0.3
    assert result["seconds"] < 1.5  # no silent 1 s floor + kill works
    assert resolve_timeout(10_000)[1] is True  # clamped by default cap
    monkeypatch.setenv("NM_EXECBOX_MAX_TIMEOUT", "0")
    timeout, clamped = resolve_timeout(10_000)
    assert timeout == 10_000 and clamped is False  # owner unlimited
    timeout, _ = resolve_timeout(0)
    assert timeout > 10_000  # timeout=0 asks for the lifted ceiling


def test_output_cap_resolved_live(monkeypatch):
    monkeypatch.setenv("NM_EXECBOX_MAX_OUTPUT", "10")
    result = _box().run("print('x' * 100)", lang="python")
    assert result["truncated"] and len(result["stdout"]) == 10
    assert result["stdout_chars"] == 101


def test_default_lanes_bounded_owner_unlimited():
    if not os.environ.get("NM_EXECBOX_WORKERS"):
        assert resolve_workers(items=100_000) < 100_000
    assert resolve_workers(0, items=500) >= 500
    assert resolve_workers(7, items=100) == 7


def test_project_green_criteria_shapes(tmp_path):
    box = _box()
    (tmp_path / "go.mod").write_text("module example\n")
    cmd, label = box._test_command(tmp_path)
    assert label == "go test ./..." and cmd[1:] == ["test", "./..."]
    (tmp_path / "go.mod").unlink()
    (tmp_path / "Makefile").write_text("test:\n\ttrue\n")
    cmd, label = box._test_command(tmp_path)
    assert label == "make test"
    (tmp_path / "Makefile").unlink()
    (tmp_path / "Cargo.toml").write_text("[package]\n")
    assert box._test_command(tmp_path)[1] == "cargo test"


def test_fix_project_fence_inside_content_and_duplicates(tmp_path):
    box = _box()
    reply = (
        "# FILE: a.py\n```python\nx = 1\nDOC = '''\n```\n'''\n```\n"
        "# FILE: a.py\n```python\nx = 2\n```\n")
    box.context = SimpleNamespace(router=object())

    class _Resp:
        ok = True
        text = reply
        error = ""

    import nomorals.execbox as eb
    original = eb.brain_for
    eb.brain_for = lambda ctx: SimpleNamespace(
        chat=lambda *a, **k: _Resp())
    try:
        fixes, note = box._fix_project(
            tmp_path, "", {"exit_code": 1, "stderr": "", "stdout": ""})
    finally:
        eb.brain_for = original
    assert len(fixes) == 1
    assert fixes[0][1] == "x = 2\n"  # duplicate: last wins
    assert "duplicate" in note


def test_run_many_jobs_carry_args_and_env():
    out = _box().run_many([
        {"code": "import os,sys; print(os.environ['F'], sys.argv[1])",
         "lang": "py", "args": ["z"], "env": {"F": "1"}},
        {"code": "print(2)", "lang": "py"},
    ], workers=2)
    assert out["ok"] == 2
    assert out["results"][0]["stdout"].strip() == "1 z"


def test_qa_health_and_tool_detect():
    qa = qa_self_check()
    assert qa["ok"], [c for c in qa["checks"] if not c["ok"]]
    health = execbox.execbox_health(_box())
    assert health["languages"]["registered_count"] >= 30
    assert health["caps"]["max_timeout_env"] == "NM_EXECBOX_MAX_TIMEOUT"
    calls = {}

    class _Registry:
        context = SimpleNamespace(router=None)

        def register(self, name, description="", capability=None):
            def deco(fn):
                calls[name] = fn
                return fn
            return deco

    execbox.register(_Registry())
    assert calls["run_code"](action="detect",
                             code="def f():\n    print(1)")["language"] \
        == "python"
    assert execbox.metrics()["languages"]  # per-language census exists
