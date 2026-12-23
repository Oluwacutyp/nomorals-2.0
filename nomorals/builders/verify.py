"""End-to-end verification: the "after each coding mission verify and report" primitive.

:func:`build_and_verify` runs the full lifecycle for one scaffolded
project -- scaffold, install deps, validate sources, run its test
suite, serve + smoke test (HTTP kinds) or ``--help`` smoke (CLI kinds),
export + verify -- and returns a :class:`BuildReport` describing
exactly what changed, what broke, and what remains.  Steps never
raise: failures are captured into the report.  Steps are selectable
(``steps=[...]`` / ``skip=[...]``, GitHub-Actions style) and the report
can be saved, reloaded, rendered as Markdown, or printed with the
god-tier styled ``fancy_summary()``.
"""

from __future__ import annotations

import json
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from ..core.policy import Policy
from .export import export_project, verify_export
from .install import install_deps
from .run import ServeError, run_config, serve
from .scaffold import ScaffoldResult, scaffold
from .smoke import SmokeResult, smoke_test

_log = get_logger(__name__)


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> None:
    """Record one builders outcome into department learning.

    Success AND failure both teach under their true label via the
    shared contract (``core.department_learning``); lazy import,
    fail-open, never blocks or breaks a build.
    """
    try:
        from .department import record_builders_outcome

        record_builders_outcome(action, success, detail=detail,
                                latency_ms=latency_ms, status=status)
    except Exception:  # noqa: BLE001 — learning never breaks work
        try:
            from ..core.department_learning import (
                record_outcome as _shared)
            _shared("builders", action, success, detail=detail,
                    latency_ms=latency_ms, status=status)
        except Exception:  # noqa: BLE001
            pass

__all__ = ["BuildStep", "BuildReport", "build_and_verify", "run_project_tests",
           "STEP_NAMES"]

#: The lifecycle phases in execution order (selectable via steps=/skip=).
#: The smoke phase is reported as "serve+smoke" for HTTP kinds and
#: "smoke" for CLI/console kinds — both names select it.
STEP_NAMES = ("scaffold", "install_deps", "validate", "tests",
              "smoke", "serve+smoke", "export")

#: Default phases: exactly the historical pipeline (validate is opt-in
#: via steps=[...] so existing callers see no change).
_DEFAULT_PHASES = ("scaffold", "install_deps", "tests", "smoke", "export")


@dataclass
class BuildStep:
    """One lifecycle step and its outcome."""

    name: str
    ok: bool
    detail: str = ""
    elapsed: float = 0.0
    #: How many attempts the step took (1 normally; >1 when retried).
    attempts: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "ok": self.ok,
                "detail": self.detail, "elapsed": round(self.elapsed, 3),
                "attempts": self.attempts}


@dataclass
class BuildReport:
    """Full lifecycle report for one project."""

    kind: str
    name: str
    project_dir: Path | None = None
    steps: list[BuildStep] = field(default_factory=list)
    elapsed: float = 0.0

    @property
    def ok(self) -> bool:
        return bool(self.steps) and all(s.ok for s in self.steps)

    @property
    def broken(self) -> list[str]:
        return [s.name for s in self.steps if not s.ok]

    def summary(self) -> str:
        lines = [f"build_and_verify {self.kind}/{self.name}: "
                 f"{'OK' if self.ok else 'BROKEN'} ({self.elapsed:.1f}s)"]
        for step in self.steps:
            mark = "ok" if step.ok else "FAIL"
            first = step.detail.splitlines()[0] if step.detail else ""
            lines.append(f"  [{mark}] {step.name} ({step.elapsed:.1f}s) {first}")
        if self.broken:
            lines.append("broken: " + ", ".join(self.broken))
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind, "name": self.name,
            "project_dir": str(self.project_dir) if self.project_dir else None,
            "ok": self.ok, "broken": self.broken,
            "elapsed": round(self.elapsed, 3),
            "steps": [s.to_dict() for s in self.steps],
        }

    def save(self, path: str | Path) -> Path:
        """Persist the report as JSON (reload with :meth:`load`).

        Atomic store write (temp + fsync + replace, parents created):
        a crash mid-save never tears the previous report."""
        import os
        path = Path(path).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + f".tmp-{os.getpid()}")
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(self.to_dict(), indent=2) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        return path

    @classmethod
    def load(cls, path: str | Path) -> "BuildReport":
        """Reload a report saved with :meth:`save`. Malformed fields
        coerce honestly instead of crashing the recovery path."""
        data = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("build report file is not a JSON object")
        def _float(value: Any) -> float:
            try:
                return float(value)
            except (TypeError, ValueError):
                return 0.0
        def _int(value: Any, default: int = 1) -> int:
            try:
                return int(value)
            except (TypeError, ValueError):
                return default
        report = cls(kind=str(data.get("kind", "")),
                     name=str(data.get("name", "")),
                     elapsed=_float(data.get("elapsed", 0.0)))
        if data.get("project_dir"):
            report.project_dir = Path(str(data["project_dir"]))
        for s in data.get("steps", []) or []:
            if not isinstance(s, dict):
                continue
            report.steps.append(BuildStep(
                name=str(s.get("name", "")), ok=bool(s.get("ok")),
                detail=str(s.get("detail", "")),
                elapsed=_float(s.get("elapsed", 0.0)),
                attempts=max(1, _int(s.get("attempts", 1)))))
        return report

    def as_markdown(self) -> str:
        """Markdown rendering — for chat, issues, PR bodies."""
        lines = [f"# build_and_verify `{self.kind}/{self.name}` — "
                 f"{'✅ OK' if self.ok else '❌ BROKEN'}",
                 "", f"*{self.elapsed:.1f}s total*",
                 "", "| step | result | time | detail |",
                 "|---|---|---|---|"]
        for s in self.steps:
            mark = "✅" if s.ok else "❌"
            first = s.detail.splitlines()[0] if s.detail else ""
            first = first.replace("|", "\\|")  # keep the table intact
            lines.append(f"| {s.name} | {mark} | {s.elapsed:.1f}s | {first} |")
        if self.project_dir:
            lines += ["", f"project: `{self.project_dir}`"]
        if self.broken:
            lines += ["", "**broken:** " + ", ".join(f"`{b}`" for b in self.broken)]
        return "\n".join(lines)

    def fancy_summary(self, theme: str | None = None) -> str:
        """God-tier styled rendering (Backstage-step-list style)."""
        from .style import banner, render_kv, render_steps, resolve_theme

        th = resolve_theme(theme)
        head = banner(f"build {self.kind}/{self.name}",
                      "OK — all steps green" if self.ok
                      else f"BROKEN: {', '.join(self.broken)}",
                      theme=th)
        body = render_steps([s.to_dict() for s in self.steps], theme=th)
        kv = render_kv([
            ("elapsed", f"{self.elapsed:.1f}s"),
            ("project", str(self.project_dir) if self.project_dir else "—"),
        ], theme=th)
        return "\n".join([head, body, kv])


_VALIDATE_SKIP_DIRS = frozenset({
    "__pycache__", ".git", ".venv", "venv", "node_modules",
    ".tox", ".mypy_cache", ".pytest_cache", "site-packages"})


def validate_sources(project_dir: str | Path,
                     workers: int | None = None) -> BuildStep:
    """Compile-check every ``.py`` file in the project (static QA).

    Parallel across files (owner-pinnable width via ``workers`` /
    ``NM_BUILDERS_VALIDATE_WORKERS``), vendor trees excluded
    (.venv/node_modules/site-packages are dependencies, not the
    project — validating them was slow and blamed the project for
    vendor syntax), and compilation happens in memory via
    ``compile()`` so validation never pollutes the project with
    ``__pycache__``. Projects with no Python files pass trivially
    (``skipped`` in the detail)."""
    import os
    started = time.monotonic()
    project_dir = Path(project_dir).expanduser().resolve()
    py_files = sorted(
        p for p in project_dir.rglob("*.py")
        if p.is_file()
        and not (_VALIDATE_SKIP_DIRS & set(p.relative_to(
            project_dir).parts[:-1])))
    if not py_files:
        return BuildStep("validate", True, "skipped: no Python files",
                         time.monotonic() - started)
    if workers is None:
        raw = (os.environ.get("NM_BUILDERS_VALIDATE_WORKERS")
               or "").strip()
        try:
            workers = max(1, int(raw)) if raw else 8
        except ValueError:
            workers = 8

    def _check(path: Path) -> str | None:
        try:
            compile(path.read_bytes(), str(path), "exec",
                    dont_inherit=True)
        except (SyntaxError, ValueError, OSError) as exc:
            return f"{path.relative_to(project_dir)}: {exc}"
        return None

    if workers > 1 and len(py_files) > 1:
        from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
        with ThreadPoolExecutor(
                max_workers=min(workers, len(py_files)),
                thread_name_prefix="nm-builders-validate", work_kind="unknown") as pool:
            results = list(pool.map(_check, py_files))
    else:
        results = [_check(p) for p in py_files]
    bad = [r for r in results if r]
    ok = not bad
    detail = (f"{len(py_files)} files compile ok" if ok
              else f"{len(bad)}/{len(py_files)} failed: " + "; ".join(bad[:5]))
    return BuildStep("validate", ok, detail, time.monotonic() - started)


def run_project_tests(result: ScaffoldResult, timeout: float = 120.0) -> BuildStep:
    """Run the rendered project's own test suite; capture the outcome.
    Never raises: an empty test command or a non-positive timeout is
    a failed step with the reason, not a crash."""
    started = time.monotonic()
    if not getattr(result, "test_cmd", None):
        return BuildStep("tests", False,
                         "no test command configured for this project",
                         time.monotonic() - started)
    if timeout is not None and float(timeout) <= 0:
        return BuildStep("tests", False,
                         f"invalid test timeout {timeout!r}",
                         time.monotonic() - started)
    try:
        proc = subprocess.run(
            result.test_cmd, cwd=str(result.project_dir),
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return BuildStep("tests", False,
                         f"test suite timed out after {timeout:.0f}s",
                         time.monotonic() - started)
    except (OSError, ValueError) as exc:
        return BuildStep("tests", False, f"could not spawn tests: {exc}",
                         time.monotonic() - started)
    tail = (proc.stdout + proc.stderr).strip().splitlines()
    detail = "\n".join(tail[-12:])
    ok = proc.returncode == 0
    if not ok:
        detail = f"tests exited {proc.returncode}:\n{detail}"
    return BuildStep("tests", ok, detail, time.monotonic() - started)


def _build_and_verify_impl(kind: str, name: str, dest: str | Path, *,
                     policy: Policy | None = None,
                     confirmation: str | None = None,
                     export_dir: str | Path | None = None,
                     startup_timeout: float = 10.0,
                     steps: list[str] | None = None,
                     skip: list[str] | None = None,
                     fail_fast: bool = False,
                     scaffold_kwargs: dict[str, Any] | None = None,
                     install_kwargs: dict[str, Any] | None = None) -> BuildReport:
    """Scaffold ``kind``/``name`` into ``dest`` and verify the full lifecycle.

    Steps (in order): scaffold -> install_deps -> validate (opt-in) ->
    tests -> serve+smoke (HTTP kinds) or smoke (CLI/console kinds) ->
    export.  ``steps=[...]`` runs only those phases (in canonical order;
    ``"smoke"`` and ``"serve+smoke"`` both select the smoke phase);
    ``skip=[...]`` drops phases; ``fail_fast=True`` stops at the first
    failure.  With no ``steps``/``skip`` the pipeline is exactly the
    historical five-step run.  ``scaffold_kwargs`` / ``install_kwargs``
    are forwarded to :func:`scaffold` / :func:`install_deps` (e.g.
    ``git_init=True``, ``installer="uv"``, ``venv=".venv"``).

    Every step's outcome lands in the report; nothing raises except a
    catastrophic scaffold failure, which is itself captured as a failed
    step.

    ``confirmation`` is forwarded to :func:`install_deps`: mint it with
    ``policy.issue_confirmation(Capability.EXEC_INSTALL)`` when the
    policy's ``exec.install`` rule requires confirmation.
    """
    started = time.monotonic()
    report = BuildReport(kind=kind, name=name)
    dest = Path(dest).expanduser()

    # Unknown phase names are refused loudly: silently dropping a
    # typo'd step ("test" for "tests") produced a green report for
    # a lifecycle that never ran the phase the owner asked for.
    unknown = [s for s in list(steps or []) + list(skip or [])
               if s not in STEP_NAMES]
    if unknown:
        raise ValueError(
            f"unknown build step(s) {unknown}; "
            f"known steps: {', '.join(STEP_NAMES)}")
    if steps is None:
        phases = list(_DEFAULT_PHASES)
    else:
        phases = [p for p in ("scaffold", "install_deps", "validate",
                              "tests", "smoke", "export")
                  if p in steps or (p == "smoke" and "serve+smoke" in steps)]
    phases = [p for p in phases if p not in (skip or ())]
    if not phases:
        raise ValueError("no steps selected: steps/skip removed everything")
    wanted = set(phases)

    def add(step: BuildStep) -> bool:
        """Append a step; return False when fail_fast should stop."""
        report.steps.append(step)
        return not (fail_fast and not step.ok)

    # 1. scaffold
    result: ScaffoldResult | None = None
    if "scaffold" in wanted:
        step_started = time.monotonic()
        try:
            result = scaffold(kind, name, dest, **(scaffold_kwargs or {}))
        except Exception as exc:  # noqa: BLE001 -- captured into the report
            report.steps.append(BuildStep(
                "scaffold", False, f"{type(exc).__name__}: {exc}",
                time.monotonic() - step_started))
            report.elapsed = time.monotonic() - started
            return report
        report.project_dir = result.project_dir
        if not add(BuildStep(
                "scaffold", True,
                f"{len(result.files)} files -> {result.project_dir}",
                time.monotonic() - step_started)):
            report.elapsed = time.monotonic() - started
            return report
    else:
        # steps without scaffold: operate on the existing directory
        candidate = dest / name
        if candidate.is_dir():
            report.project_dir = candidate.resolve()
            result = ScaffoldResult(kind=kind, name=name,
                                    project_dir=report.project_dir)

    if result is None or report.project_dir is None:
        # No scaffold step and no existing project: say so in the
        # report (an empty report read as unexplained failure).
        report.steps.append(BuildStep(
            "scaffold", False,
            f"project not found at {dest / name} and scaffold step "
            f"not selected", time.monotonic() - started))
        report.elapsed = time.monotonic() - started
        return report

    # 2. install deps (policy-gated; denial is a report entry, not a crash)
    if "install_deps" in wanted:
        step_started = time.monotonic()
        try:
            install = install_deps(result.project_dir, policy=policy,
                                   confirmation=confirmation,
                                   **(install_kwargs or {}))
            if not add(BuildStep("install_deps", install.ok, install.detail,
                                 time.monotonic() - step_started)):
                report.elapsed = time.monotonic() - started
                return report
        except Exception as exc:  # noqa: BLE001
            if not add(BuildStep("install_deps", False,
                                 f"{type(exc).__name__}: {exc}",
                                 time.monotonic() - step_started)):
                report.elapsed = time.monotonic() - started
                return report

    # 3. static validation (py_compile every .py)
    if "validate" in wanted:
        if not add(validate_sources(result.project_dir)):
            report.elapsed = time.monotonic() - started
            return report

    # 4. project tests
    if "tests" in wanted:
        if not add(run_project_tests(result)):
            report.elapsed = time.monotonic() - started
            return report

    # 5. serve + smoke (HTTP) or --help smoke (CLI/console)
    if "smoke" in wanted:
        step_started = time.monotonic()
        smoke_name = "serve+smoke"  # refined below once kind is known
        try:
            config = run_config(result.project_dir)
            smoke_name = "serve+smoke" if config.kind == "http" else "smoke"
        except Exception as exc:  # noqa: BLE001
            add(BuildStep(smoke_name, False, f"run_config: {exc}",
                          time.monotonic() - step_started))
            config = None
        if config is not None:
            if config.kind == "http":
                try:
                    with serve(result.project_dir, port=0,
                               startup_timeout=startup_timeout) as handle:
                        smoke: SmokeResult = smoke_test(handle,
                                                        timeout=startup_timeout)
                    detail = "; ".join(
                        f"{c.name}: {'ok' if c.ok else 'FAIL'} {c.detail}".strip()
                        for c in smoke.checks)
                    if not add(BuildStep(smoke_name, smoke.ok, detail,
                                         time.monotonic() - step_started)):
                        report.elapsed = time.monotonic() - started
                        return report
                except ServeError as exc:
                    if not add(BuildStep(smoke_name, False,
                                         f"{exc}\nstderr:\n{exc.stderr}",
                                         time.monotonic() - step_started)):
                        report.elapsed = time.monotonic() - started
                        return report
                except Exception as exc:  # noqa: BLE001
                    if not add(BuildStep(smoke_name, False,
                                         f"{type(exc).__name__}: {exc}",
                                         time.monotonic() - step_started)):
                        report.elapsed = time.monotonic() - started
                        return report
            else:
                smoke = smoke_test(result.project_dir, timeout=30.0)
                detail = "; ".join(
                    f"{c.name}: {'ok' if c.ok else 'FAIL'} {c.detail}".strip()
                    for c in smoke.checks)
                if not add(BuildStep(smoke_name, smoke.ok, detail,
                                     time.monotonic() - step_started)):
                    report.elapsed = time.monotonic() - started
                    return report

    # 6. export + verify round trip
    if "export" in wanted:
        step_started = time.monotonic()
        try:
            exported = export_project(result.project_dir,
                                      dest=export_dir or result.project_dir.parent)
            verified = verify_export(exported.archive)
            ok = verified.ok
            detail = (f"{exported.archive.name} ({exported.bytes} bytes, "
                      f"{len(exported.files)} files)")
            if not ok:
                detail += " -- verify problems: " + "; ".join(verified.problems)
            add(BuildStep("export", ok, detail,
                          time.monotonic() - step_started))
        except Exception as exc:  # noqa: BLE001
            add(BuildStep("export", False, f"{type(exc).__name__}: {exc}",
                          time.monotonic() - step_started))

    report.elapsed = time.monotonic() - started
    _log.info("\n%s", report.summary())
    return report


def build_and_verify(kind: str, name: str, dest: str | Path,
                     **kwargs: Any) -> BuildReport:
    """Scaffold + verify the full lifecycle, learning from the outcome.

    Thin wrapper over :func:`_build_and_verify_impl` (same
    signature): a report whose every step passed records success;
    a broken report records failure naming the broken steps; an
    exception records errored and propagates.  Recording is
    fail-open — learning never breaks a build.
    """
    started = time.monotonic()
    try:
        report = _build_and_verify_impl(kind, name, dest, **kwargs)
    except Exception as exc:  # noqa: BLE001 — learn, then propagate
        record_outcome(
            "build_and_verify", False, status="errored",
            detail=f"kind={kind} {type(exc).__name__}: {exc}",
            latency_ms=(time.monotonic() - started) * 1000.0)
        raise
    if report.ok:
        record_outcome(
            "build_and_verify", True,
            detail=f"kind={kind} steps={len(report.steps)}",
            latency_ms=(time.monotonic() - started) * 1000.0)
    else:
        record_outcome(
            "build_and_verify", False,
            detail=f"kind={kind} broken={','.join(report.broken)}",
            latency_ms=(time.monotonic() - started) * 1000.0)
    return report
