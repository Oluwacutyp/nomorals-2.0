"""Slice 197 pins: ``SANDBOX_ROOT`` is a PEP 562 lazy constant.

``nomorals/tools/sandbox_code.py:41`` was the only import-time home
constant left in ``nomorals/tools/`` (slice 196 census): it froze
``~/.nomorals/sandbox`` at import time regardless of ``NM_HOME``.
It is now lazy (``__getattr__`` + ``_sandbox_root()`` helper, the
slices 179-181 group-trips/miniapps shape): ``NM_SANDBOX_ROOT`` wins
when set, else ``nm_path("sandbox")`` read at access time, so a home
set or moved after import is still honoured, and a reassignment of
the name still wins. The unset default is byte-identical to the old
path.

Freeze trap (slices 166/168, guarded 169): ``monkeypatch.setattr``
or save/restore on a lazy name freezes it process-wide. These pins
use ``mock.patch.object`` (or a fresh subprocess per case) only --
never save/restore on ``SANDBOX_ROOT``.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRATCH_TMP = Path.home() / "workspace" / "cap-sweep-scratch" / "s197" / "tmp"

#: Fresh-interpreter worker: reads SANDBOX_ROOT under NM_HOME=A,
#: moves NM_HOME to B in-process, proves reassignment wins and that
#: deleting the reassignment restores laziness, and proves
#: mock.patch.object leaves laziness intact. Prints one JSON line.
#: ``__REPO_ROOT_REPR__`` is replaced with the worktree path below
#: (``%``-formatting would trip UP031; ``.format`` would trip on the
#: worker's own braces).
_WORKER_TEMPLATE = r"""
import json, os, sys
from pathlib import Path
from unittest import mock
import nomorals.tools.sandbox_code as sc

failures = []
checks = 0
home_a, home_b = sys.argv[1], sys.argv[2]
if not str(Path(sc.__file__).resolve()).startswith(__REPO_ROOT_REPR__):
    print(json.dumps({"failures": ["EDITABLE-INSTALL TRAP: " + sc.__file__], "checks": 0}))
    raise SystemExit(1)

def check(cond, msg):
    global checks
    checks += 1
    if not cond:
        failures.append(msg)

# Phase A: under NM_HOME=A, lazy (absent from __dict__).
check(sc.SANDBOX_ROOT == str(Path(home_a) / "sandbox"),
      f"A-read {sc.SANDBOX_ROOT!r} != {str(Path(home_a) / 'sandbox')!r}")
check("SANDBOX_ROOT" not in sc.__dict__, "in __dict__ after fresh import")
check(str(sc.CodeInterpreter().root) == str(Path(home_a) / "sandbox"),
      f"CodeInterpreter().root {sc.CodeInterpreter().root!r} not under A")
check(str(sc._session_dir("probe")) ==
      str((Path(home_a) / "sandbox" / "work" / "probe").resolve()),
      f"_session_dir not under A: {sc._session_dir('probe')!r}")
# Phase B: post-import NM_HOME move is followed, still lazy.
os.environ["NM_HOME"] = home_b
check(sc.SANDBOX_ROOT == str(Path(home_b) / "sandbox"),
      f"B-read {sc.SANDBOX_ROOT!r} != {str(Path(home_b) / 'sandbox')!r}")
check("SANDBOX_ROOT" not in sc.__dict__, "in __dict__ after NM_HOME switch")
check(str(sc.CodeInterpreter().root) == str(Path(home_b) / "sandbox"),
      "CodeInterpreter().root did not follow NM_HOME move")
# Reassignment wins, and deleting it restores laziness.
sc.SANDBOX_ROOT = str(Path(home_b) / "elsewhere")
check(sc.SANDBOX_ROOT == str(Path(home_b) / "elsewhere"),
      "reassigned SANDBOX_ROOT did not win")
check(str(sc.CodeInterpreter().root) == str(Path(home_b) / "elsewhere"),
      "CodeInterpreter().root did not follow reassignment")
del sc.SANDBOX_ROOT
check("SANDBOX_ROOT" not in sc.__dict__, "in __dict__ after del reassignment")
check(sc.SANDBOX_ROOT == str(Path(home_b) / "sandbox"),
      f"laziness not restored after del: {sc.SANDBOX_ROOT!r}")
# mock.patch.object wins inside, laziness intact after exit.
with mock.patch.object(sc, "SANDBOX_ROOT", str(Path(home_b) / "patched")):
    check(sc.SANDBOX_ROOT == str(Path(home_b) / "patched"),
          "mock.patch.object did not win")
check("SANDBOX_ROOT" not in sc.__dict__,
      "in __dict__ after mock.patch.object exit")
check(sc.SANDBOX_ROOT == str(Path(home_b) / "sandbox"),
      "not lazy after mock.patch.object exit")
print(json.dumps({"failures": failures, "checks": checks}))
raise SystemExit(1 if failures else 0)
"""

_WORKER = _WORKER_TEMPLATE.replace("__REPO_ROOT_REPR__", repr(str(REPO_ROOT)))


def _run_worker(tmp_path: Path, *, nm_home: str | None,
                extra_env: dict[str, str] | None = None,
                worker: str = _WORKER) -> dict:
    """Run the fresh-interpreter worker; return its JSON result."""
    home_a = tmp_path / "nmA"
    home_b = tmp_path / "nmB"
    sac_home = tmp_path / "sacHOME"
    for d in (home_a, home_b, sac_home):
        d.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["HOME"] = str(sac_home)
    env["PYTHONPATH"] = str(REPO_ROOT)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["TMPDIR"] = str(SCRATCH_TMP)
    env.pop("NM_SANDBOX_ROOT", None)
    if nm_home is None:
        env.pop("NM_HOME", None)
    else:
        env["NM_HOME"] = nm_home
    if extra_env:
        env.update(extra_env)
    proc = subprocess.run(
        [sys.executable, "-c", worker, str(home_a), str(home_b)],
        env=env, cwd=str(REPO_ROOT),
        capture_output=True, text=True, timeout=300)
    last = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else ""
    try:
        return json.loads(last)
    except (ValueError, IndexError):
        pytest.fail(
            "sandbox worker produced no JSON result "
            f"(exit {proc.returncode}, stdout={proc.stdout!r}, "
            f"stderr={proc.stderr[-2000:]!r})")


def test_sandbox_root_follows_nm_home_and_move(tmp_path):
    """Fresh process: SANDBOX_ROOT lives under NM_HOME, follows a
    post-import move, reassignment wins, mock.patch.object is safe."""
    import nomorals

    assert str(Path(nomorals.__file__).resolve()).startswith(str(REPO_ROOT)), (
        "EDITABLE-INSTALL TRAP: run pytest from inside the worktree "
        f"with PYTHONPATH=<worktree>, got {nomorals.__file__}")
    result = _run_worker(tmp_path, nm_home=str(tmp_path / "nmA"))
    assert result["failures"] == [], "\n".join(result["failures"])
    assert result["checks"] >= 10


def test_sandbox_root_unset_default_byte_identical(tmp_path):
    """NM_HOME unset: the default is still ``~/.nomorals/sandbox``
    under the (sacrificial) HOME -- byte-identical to the old path."""
    sac_home = tmp_path / "sacHOME"
    sac_home.mkdir(parents=True, exist_ok=True)
    worker = (
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "import nomorals.tools.sandbox_code as sc\n"
        "expected = str(Path(os.environ['HOME']) / '.nomorals' / 'sandbox')\n"
        "ok = sc.SANDBOX_ROOT == expected and 'SANDBOX_ROOT' not in sc.__dict__\n"
        "print(json.dumps({'failures': [] if ok else "
        "[f'unset default {sc.SANDBOX_ROOT!r} != {expected!r}'], 'checks': 1}))\n"
    )
    result = _run_worker(tmp_path, nm_home=None, worker=worker)
    assert result["failures"] == [], "\n".join(result["failures"])


def test_sandbox_root_nm_sandbox_root_env_wins(tmp_path):
    """NM_SANDBOX_ROOT beats NM_HOME, at access time, and keeps
    beating it after a post-import NM_HOME move."""
    override = tmp_path / "custom_sandbox"
    worker = (
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "import nomorals.tools.sandbox_code as sc\n"
        "failures = []\n"
        f"override = {str(override)!r}\n"
        "home_b = sys.argv[2]\n"
        "if sc.SANDBOX_ROOT != override:\n"
        "    failures.append(f'override not honoured: {sc.SANDBOX_ROOT!r}')\n"
        "os.environ['NM_HOME'] = home_b\n"
        "if sc.SANDBOX_ROOT != override:\n"
        "    failures.append(f'override lost after NM_HOME move: {sc.SANDBOX_ROOT!r}')\n"
        "print(json.dumps({'failures': failures, 'checks': 2}))\n"
    )
    result = _run_worker(
        tmp_path, nm_home=str(tmp_path / "nmA"),
        extra_env={"NM_SANDBOX_ROOT": str(override)}, worker=worker)
    assert result["failures"] == [], "\n".join(result["failures"])


def test_session_dir_follows_nm_home_in_process(tmp_path, monkeypatch):
    """The real consumer (``_session_dir``) lands sessions under the
    isolated NM_HOME -- in-process, env-only isolation, no patching
    of the lazy name itself."""
    nm_home = tmp_path / "nmhome"
    monkeypatch.setenv("NM_HOME", str(nm_home))
    monkeypatch.delenv("NM_SANDBOX_ROOT", raising=False)
    import nomorals.tools.sandbox_code as sc

    d = sc._session_dir("probe197")
    assert d == (nm_home / "sandbox" / "work" / "probe197").resolve()
    assert d.exists()


def test_sandbox_root_mock_patch_object_leaves_lazy(tmp_path, monkeypatch):
    """In-process: mock.patch.object wins inside the patch and the
    name is lazy again after exit (the slice-166 freeze-trap pin
    for this name)."""
    nm_home = tmp_path / "nmhome"
    monkeypatch.setenv("NM_HOME", str(nm_home))
    monkeypatch.delenv("NM_SANDBOX_ROOT", raising=False)
    import nomorals.tools.sandbox_code as sc

    expected = str(nm_home / "sandbox")
    assert expected == sc.SANDBOX_ROOT
    assert "SANDBOX_ROOT" not in sc.__dict__
    with mock.patch.object(sc, "SANDBOX_ROOT", str(tmp_path / "patched")):
        assert str(tmp_path / "patched") == sc.SANDBOX_ROOT
    assert "SANDBOX_ROOT" not in sc.__dict__
    assert expected == sc.SANDBOX_ROOT
