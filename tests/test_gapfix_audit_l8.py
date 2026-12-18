"""Audit L8 — build-swarm isolation (V11 retry-dir race, V12 env leak
+ orphaned process groups).

Failing-first: on the unpatched tree the retry reuses attempt 0's
work dir (dirty files persist), ``_run_command`` hands the child the
full host env, and a timeout leaves grandchildren alive.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.agents.build_swarm import BuildSwarm

#: POSIX-only: process-group semantics (setsid / killpg) do not exist
#: on Windows, where the kill falls back to the direct child (the
#: house pattern in nomorals/builders/run.py).
_POSIX = os.name != "nt"


def _ctx(home=None):
    return SimpleNamespace(
        db=None, tools=None, router=None,
        settings=SimpleNamespace(home=str(home) if home else None),
        home=str(home) if home else None, extras={})


def _dirty_retry_worker(seen_dirs, marker="dirty.tmp"):
    """Attempt 0 writes a syntax-broken source + a dirty marker file,
    so the verifier rejects the leg. Attempt 1 must start in a fresh
    dir: it fails loudly if the marker is there, else writes good
    source. No test files, so the verifier falls back to the rung's
    ``py_compile`` check (system python3 can run it — no pytest
    needed)."""
    def worker(task, work_dir, deadline, attempt=0):
        work_dir = Path(work_dir)
        seen_dirs.append((attempt, str(work_dir)))
        work_dir.mkdir(parents=True, exist_ok=True)
        if attempt == 0:
            (work_dir / "thing.py").write_text(
                "def broken(:\n", encoding="utf-8")
            (work_dir / marker).write_text(
                "half-written bytes", encoding="utf-8")
            return {"ok": True, "files": ["thing.py"],
                    "output": "built it", "error": ""}
        if (work_dir / marker).exists():
            raise RuntimeError(
                "retry dir is not fresh — attempt-0 dirty file present")
        (work_dir / "thing.py").write_text(
            "def double(n):\n    return n * 2\n", encoding="utf-8")
        return {"ok": True, "files": ["thing.py"],
                "output": "rebuilt it", "error": ""}
    return worker


class RetryDirTests(unittest.TestCase):
    def _run_dirty_retry(self, tmp):
        seen: list[tuple[int, str]] = []
        swarm = BuildSwarm(
            _ctx(home=tmp), work_root=str(Path(tmp) / "w"),
            worker_fn=_dirty_retry_worker(seen))
        result = swarm.run("build a thing", workers=1)
        return result, seen

    def test_retry_lands_in_a_fresh_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, seen = self._run_dirty_retry(tmp)
            self.assertEqual([a for a, _ in seen], [0, 1])
            first, retry = seen[0][1], seen[1][1]
            self.assertNotEqual(first, retry,
                                "retry must not reuse attempt 0's dir")
            self.assertTrue(result.legs[0].accepted,
                            f"retry leg rejected: "
                            f"{result.legs[0].reasons}")
            self.assertFalse(
                (Path(retry) / "dirty.tmp").exists(),
                "attempt-0 dirty file must not survive into the retry")

    def test_retry_dir_name_is_task_name_plus_retry1(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, seen = self._run_dirty_retry(tmp)
            retry_dir = Path(seen[1][1])
            first_dir = Path(seen[0][1])
            self.assertEqual(retry_dir.name, first_dir.name + "-retry1")
            self.assertEqual(retry_dir.parent, first_dir.parent)
            self.assertEqual(str(result.legs[0].work_dir), seen[1][1])


class WorkerEnvTests(unittest.TestCase):
    def test_worker_env_allowlist(self):
        from nomorals.agents.build_swarm import _worker_env

        host = {
            # allowlisted — must pass through unchanged
            "PATH": "/usr/bin:/bin",
            "HOME": "/home/tester",
            "TMPDIR": "/tmp/x",
            "TEMP": "C:\\Temp",
            "TMP": "C:\\Temp",
            "SystemRoot": "C:\\Windows",
            "SystemDrive": "C:",
            "USERPROFILE": "C:\\Users\\tester",
            "APPDATA": "C:\\Users\\tester\\AppData\\Roaming",
            "LOCALAPPDATA": "C:\\Users\\tester\\AppData\\Local",
            "CARGO_HOME": "/home/tester/.cargo",
            "RUSTUP_HOME": "/home/tester/.rustup",
            "GOCACHE": "/home/tester/.cache/go-build",
            "GOPATH": "/home/tester/go",
            "GOMODCACHE": "/home/tester/go/pkg/mod",
            "GOENV": "/home/tester/.config/go/env",
            "LANG": "en_US.UTF-8",
            "LC_ALL": "en_US.UTF-8",
            "LC_CTYPE": "en_US.UTF-8",
            # NOT allowlisted — must never reach the child
            "NM_FAKE_TOKEN": "secret-token-value",
            "PYTHONPATH": "/home/tester/nomorals",
            "PYTEST_ADDOPTS": "-p no:cacheprovider",
            "AWS_SECRET_ACCESS_KEY": "wJalrXUtnFEMI",
            "GH_TOKEN": "ghp_faketoken",
            "NM_LLM_API_KEY": "sk-fake",
        }
        with mock.patch.dict(os.environ, host, clear=True):
            env = _worker_env()
        allowed = {
            "PATH", "HOME", "TMPDIR", "TEMP", "TMP",
            "SystemRoot", "SystemDrive", "USERPROFILE",
            "APPDATA", "LOCALAPPDATA",
            "CARGO_HOME", "RUSTUP_HOME",
            "GOCACHE", "GOPATH", "GOMODCACHE", "GOENV",
            "LANG", "LC_ALL", "LC_CTYPE",
        }
        self.assertEqual(set(env), allowed & set(host))
        for key in allowed & set(host):
            self.assertEqual(env[key], host[key])
        for key in ("NM_FAKE_TOKEN", "PYTHONPATH", "PYTEST_ADDOPTS",
                    "AWS_SECRET_ACCESS_KEY", "GH_TOKEN", "NM_LLM_API_KEY"):
            self.assertNotIn(key, env)

    def test_run_command_hides_host_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            swarm = BuildSwarm(_ctx(), work_root=tmp)
            probe = (
                "import os, json; print(json.dumps({"
                "'token': os.environ.get('NM_L8_TEST_TOKEN'), "
                "'pp': os.environ.get('PYTHONPATH'), "
                "'home': os.environ.get('HOME')}))")
            with mock.patch.dict(os.environ, {
                    "NM_L8_TEST_TOKEN": "secret-token-value",
                    "PYTHONPATH": "/home/tester/nomorals"}):
                rc, out = swarm._run_command(
                    [sys.executable, "-c", probe],
                    cwd=Path(tmp), timeout=30.0)
            self.assertEqual(rc, 0, out)
            seen = json.loads(out.strip().splitlines()[-1])
            self.assertIsNone(seen["token"],
                              "host token leaked into the worker env")
            self.assertIsNone(seen["pp"],
                              "host PYTHONPATH leaked into the worker env")
            self.assertEqual(seen["home"], os.environ.get("HOME"),
                             "allowlisted HOME must still reach the child")

    def test_run_command_keeps_toolchain_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            swarm = BuildSwarm(_ctx(), work_root=tmp)
            rc, out = swarm._run_command(
                [sys.executable, "-c",
                 "import os; print(os.environ.get('PATH', ''))"],
                cwd=Path(tmp), timeout=30.0)
            self.assertEqual(rc, 0, out)
            self.assertEqual(out.strip().splitlines()[-1],
                             os.environ.get("PATH", ""))


class RunCommandTests(unittest.TestCase):
    def _swarm(self, tmp):
        return BuildSwarm(_ctx(), work_root=tmp)

    def test_normal_success_and_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            swarm = self._swarm(tmp)
            rc, out = swarm._run_command(
                [sys.executable, "-c", "print('hello')"],
                cwd=Path(tmp), timeout=30.0)
            self.assertEqual(rc, 0)
            self.assertIn("hello", out)
            rc, _ = swarm._run_command(
                [sys.executable, "-c", "raise SystemExit(3)"],
                cwd=Path(tmp), timeout=30.0)
            self.assertEqual(rc, 3)
            rc, out = swarm._run_command(
                ["definitely-not-a-real-binary-xyz"],
                cwd=Path(tmp), timeout=30.0)
            self.assertEqual(rc, 127)
            self.assertIn("could not run", out)

    @unittest.skipUnless(_POSIX, "setsid/killpg are POSIX-only")
    def test_command_runs_in_its_own_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            swarm = self._swarm(tmp)
            rc, out = swarm._run_command(
                [sys.executable, "-c",
                 "import os; print(os.getsid(0) == os.getpid())"],
                cwd=Path(tmp), timeout=30.0)
            self.assertEqual(rc, 0, out)
            self.assertEqual(out.strip().splitlines()[-1], "True",
                             "child must be a session leader (own group)")

    @unittest.skipUnless(_POSIX, "killpg is POSIX-only")
    def test_timeout_kills_grandchildren(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            marker = tmp / "grandchild-alive.txt"
            # Two script files (no nested quoting): the direct child
            # spawns a grandchild that sleeps 3s then writes the
            # marker, while the child itself sleeps 30s. A 1.5s
            # timeout must kill the whole group: no marker.
            (tmp / "grandchild.py").write_text(
                "import time\n"
                "time.sleep(3)\n"
                f"open({str(marker)!r}, 'w').write('alive')\n",
                encoding="utf-8")
            (tmp / "spawner.py").write_text(
                "import subprocess, sys, time\n"
                "subprocess.Popen([sys.executable, 'grandchild.py'])\n"
                "time.sleep(30)\n",
                encoding="utf-8")
            swarm = self._swarm(tmp)
            started = time.monotonic()
            rc, out = swarm._run_command(
                [sys.executable, "spawner.py"],
                cwd=tmp, timeout=1.5)
            self.assertEqual(rc, 124, out)
            self.assertIn("timed out", out)
            self.assertLess(time.monotonic() - started, 10.0,
                            "timeout kill must not hang on the reap")
            time.sleep(4.0)  # past the grandchild's 3s write
            self.assertFalse(marker.exists(),
                             "grandchild survived the timeout kill")


if __name__ == "__main__":
    unittest.main()
