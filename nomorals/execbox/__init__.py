"""Execution system — run code in many languages, safely, with real output.

:class:`CodeRunner` extends the sandbox the whole system already uses
(``bwrap → unshare → rlimit`` fallback, network off by default,
process-group kill on timeout) to a **language registry**:

* **interpreted** — python, javascript/typescript, bash/zsh/fish,
  powershell, ruby, perl, php, lua, tcl, awk, julia, deno, bun, r,
  haskell, elixir, dart, zig, swift, kotlin, groovy, java (single-
  file launch), sqlite, octave, crystal (whichever binaries exist)
* **compiled** — c, c++, rust, go, nim — compiled into the session
  workdir, then run.  Owner spellings are first-class: ``py``,
  ``js``, ``ts``, ``sh``, ``c++``, ``rs`` … all resolve
  (:mod:`nomorals.execbox.languages` owns registry + detection).

Every run gets its own workdir (``workspace/runs/<stamp>/``), so files the
code writes are captured and reported back in ``files``.  Results are
structured: stdout, stderr, exit code, wall time, sandbox backend, and a
``timed_out`` flag — no "did it work?" guesswork.

    from nomorals.execbox import CodeRunner
    box = CodeRunner(context)
    box.languages()                      # what's actually available here
    r = box.run("print(sum(range(10)))", lang="python")
    r = box.run("int main(){puts(\"ok\");return 0;}", lang="c")
    r = box.run("#!/usr/bin/env bash\necho hi", lang="bash")

Registered as the ``run_code`` tool.

**The execbox department as a complete corporation** (wave 5): this
package is the whole execution department, not one flat module —
language registry + detection specialists, the sandboxed runner
pipeline, the CI repair loop (run → model rewrite → re-run until
green), project test-suite green criteria, parallel batch lanes
(:meth:`CodeRunner.run_many`, per-key ordered, owner lane never
queued behind a batch), metrics/health/observability, recovery
(timeout process-group kill, fix-escape containment, fail-open
learning), and learning/evolution wiring: every run, batch, repair
loop and project verdict records its outcome — success AND failure,
under its true label — into the shared department-learning contract
(``core.department_learning.record_outcome``). The corporation
organ (:mod:`nomorals.execbox.department`) declares the specialists
registry, lane sizing (profile-aware scheduling, capability
invariant, owner override unlimited via ``NM_EXECBOX_WORKERS``), QA
gate and the standalone proof: ``python -m nomorals.execbox
[demo|doctor|health|json|languages]`` proves the department
operable alone, including a serial-vs-parallel batch speed proof.
Truly free: nothing here filters, gates or moralises the owner's
code; sandboxing is owner-sovereignty/reliability (isolation,
timeouts, egress tokens), and the owner can override every limit.
"""

from __future__ import annotations

import contextlib
import contextvars
import itertools
import math
import os
import re
import shlex
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

from ..core.errors import ToolError
from ..core.limits import register_cap
from ..core.logging_setup import get_logger
from ..core.policy import Capability
from ..llm.brain import brain_for
from .languages import (
    ALIASES,
    LANGUAGE_SPECS,
    Language,
    normalize_language,
    probe_languages,
)
from .languages import (
    detect_language as _detect_language,
)

_log = get_logger(__name__)

__all__ = [
    "CodeRunner", "Language", "MAX_OUTPUT", "MAX_TIMEOUT", "register",
    # corporation surface (department organ, re-exported below)
    "ALIASES", "DEPARTMENT", "LANGUAGE_SPECS", "SPECIALISTS",
    "execbox_health", "learning_stats", "main", "metrics",
    "normalize_language", "parallel_map", "qa_self_check",
    "resolve_rounds", "resolve_timeout",
    "record_outcome", "resolve_workers", "self_proof",
    "suppress_learning",
    "execbox_is_write", "execbox_query", "format_execbox_query",
]

MAX_TIMEOUT = 300.0
#: Most chars of stdout/stderr kept in a run result. Registered cap
#: (slice 31); 0 = keep the whole output.
MAX_OUTPUT = register_cap(
    "NM_EXECBOX_MAX_OUTPUT", 50_000, area="execbox",
    what="most chars of stdout/stderr kept in a code-run result (0 = unlimited)")


def _max_output() -> int:
    """Output cap resolved live (env beats import-time snapshot)."""
    raw = os.environ.get("NM_EXECBOX_MAX_OUTPUT", "").strip()
    if raw:
        try:
            return max(0, int(raw))
        except ValueError:
            pass
    return MAX_OUTPUT


def _clip_output(text: str, cap: int | None = None) -> str:
    """Run output, clipped to the cap (0 = whole)."""
    text = text or ""
    limit = _max_output() if cap is None else cap
    return text if not limit else text[:limit]


#: Sentinel wall-clock for an owner-unlimited run (10 years): the
#: sandbox needs a number, the owner asked for no ceiling.
_UNLIMITED_TIMEOUT = 86400.0 * 365 * 10


def resolve_timeout(timeout: float) -> tuple[float, bool]:
    """Effective timeout + whether the cap clamped the request.

    ``NM_EXECBOX_MAX_TIMEOUT`` is the owner ceiling (default
    ``MAX_TIMEOUT``; 0 = unlimited).  ``timeout<=0`` asks for the
    ceiling itself — unlimited when the owner lifted it.  Small
    positive timeouts are honored exactly (no silent 1 s floor).
    """
    raw = os.environ.get("NM_EXECBOX_MAX_TIMEOUT", "").strip()
    try:
        cap = float(raw) if raw else MAX_TIMEOUT
    except ValueError:
        cap = MAX_TIMEOUT
    requested = float(timeout)
    if requested <= 0:
        return (cap if cap > 0 else _UNLIMITED_TIMEOUT), False
    if cap > 0 and requested > cap:
        return cap, True
    return requested, False


def resolve_rounds(max_rounds: int) -> int:
    """Effective repair rounds; 0 in the result means unlimited.

    ``NM_EXECBOX_MAX_ROUNDS`` is the owner ceiling (default 10;
    0 = unlimited).  ``max_rounds<=0`` asks for the ceiling itself.
    """
    raw = os.environ.get("NM_EXECBOX_MAX_ROUNDS", "").strip()
    try:
        cap = int(raw) if raw else 10
    except ValueError:
        cap = 10
    requested = int(max_rounds)
    if requested <= 0:
        return cap
    return min(requested, cap) if cap > 0 else requested

# ---------------------------------------------------------------------------
# Metrics + learning ledger (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

DEPARTMENT = "execbox"
_metrics_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "execbox_learning_suppressed", default=0)
_run_counter = itertools.count()


@contextlib.contextmanager
def suppress_learning():
    """Inner calls don't double-record; the outer surface records once."""
    token = _suppressed.set(_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)


_lang_metrics: dict[str, dict[str, int]] = {}


def _count_language(lang: str, *, ok: bool, timed_out: bool) -> None:
    """Per-language run census (observability by specialist)."""
    with _metrics_lock:
        row = _lang_metrics.setdefault(
            lang or "unknown",
            {"runs": 0, "ok": 0, "failed": 0, "timeouts": 0})
        row["runs"] += 1
        row["ok" if ok else "failed"] += 1
        if timed_out:
            row["timeouts"] += 1


def _count_outcome(action: str, success: bool,
                   latency_ms: float | None, detail: str = "") -> None:
    with _metrics_lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0,
            "last_error": ""})
        row["calls"] += 1
        row["success" if success else "failure"] += 1
        if not success and detail:
            row["last_error"] = detail[:300]
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one execbox outcome: local metrics + shared learning.

    Success AND failure both teach, under their true label (an
    errored run is failure, a blocked route passes
    ``status="denied"`` and is never counted as incompetence or
    success). Lazy import of the shared contract; fail-open —
    learning never breaks execution, and execution never waits on
    the ledger (the shared organ records in memory and journals on
    its own background writer lane).
    """
    _count_outcome(action, success, latency_ms, detail)
    if _suppressed.get():
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True}
    try:
        from ..core.department_learning import record_outcome

        return record_outcome("execbox", action, success,
                              detail=detail, latency_ms=latency_ms,
                              status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("execbox learning record unavailable: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


def metrics() -> dict[str, Any]:
    """Per-action counters with mean/max latency (observability)."""
    with _metrics_lock:
        actions = {name: dict(row) for name, row in _metrics.items()}
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    with _metrics_lock:
        languages = {n: dict(r) for n, r in _lang_metrics.items()}
    return {"department": DEPARTMENT, "actions": actions,
            "calls": sum(r["calls"] for r in actions.values()),
            "failures": sum(r["failure"] for r in actions.values()),
            "languages": languages}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets + local."""
    shared: dict[str, Any] = {}
    targets: list[dict[str, Any]] = []
    try:
        from ..core.department_learning import department_learning_stats, evolution_targets

        shared = department_learning_stats("execbox")
        targets = evolution_targets(department="execbox")
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


#: Back-compat private spellings; the registry lives in
#: :mod:`nomorals.execbox.languages` (the detection specialist).
_LANGS = LANGUAGE_SPECS


class CodeRunner:
    """Multi-language sandboxed execution."""

    role = "runner"

    def __init__(self, context: Any) -> None:
        self.context = context
        self._journal: Any = None

    def attach_journal(self, journal: Any) -> Any:
        """Attach a durable run journal (evidence.RunJournal).

        Every subsequent :meth:`run` appends its result (hash of
        the code by default; code text only if the journal was
        created with ``store_code=True``).  Journal failures are
        fail-open: execution never depends on journaling.
        Returns the journal for chaining.
        """
        self._journal = journal
        return journal

    # ── capability discovery (languages specialist) ──────────────────────
    def languages(self, *, refresh: bool = False) -> dict[str, Language]:
        """Language registry probed against this box (cached 30 s).

        Capability never shrinks: every language stays registered on
        every profile; only availability is reported.  Returned rows
        are copies — caller mutation cannot poison the cache.
        """
        return probe_languages(refresh=refresh)

    def detect_language(self, code: str = "", filename: str = "") -> str:
        """Canonical lang by extension, shebang, or heuristic."""
        return _detect_language(code, filename)

    _version_cache: dict[str, str] = {}

    def language_version(self, lang: str) -> str:
        """Binary version string on demand (cached; '' if unknown).

        Probing 30+ toolchains on every health call would tax the
        owner lane, so versions are fetched only when asked, with a
        hard 3 s bound, and cached for the process.
        """
        canonical = normalize_language(lang)
        if canonical in CodeRunner._version_cache:
            return CodeRunner._version_cache[canonical]
        info = self.languages().get(canonical)
        version = ""
        if info is not None and info.available:
            try:
                proc = subprocess.run(
                    [info.binary, "--version"], capture_output=True,
                    text=True, timeout=3)
                version = (proc.stdout or proc.stderr or "").strip() \
                    .splitlines()[0][:120] if (
                        proc.stdout or proc.stderr) else ""
            except (OSError, subprocess.TimeoutExpired, IndexError):
                version = ""
        CodeRunner._version_cache[canonical] = version
        return version

    # ── execution ─────────────────────────────────────────────────────────
    def run(self, code: str, *, lang: str = "", file: str = "",
            timeout: float = 30.0, stdin: str = "",
            args: Sequence[str] = (),
            env: dict[str, str] | None = None,
            egress_token: Any = None, cassette_dir: str = "",
            cassette_mode: str = "record") -> dict[str, Any]:
        """Run code in the sandbox and record the true outcome.

        Success (exit 0, no timeout) and failure (non-zero exit,
        timeout, or an errored call) both teach the department via
        :func:`record_outcome`; the result shape is exactly
        :meth:`_run_impl`'s. See there for L1/L2 egress semantics.
        """
        started = time.perf_counter()
        try:
            result = self._run_impl(
                code, lang=lang, file=file, timeout=timeout,
                stdin=stdin, args=args, env=env, egress_token=egress_token,
                cassette_dir=cassette_dir, cassette_mode=cassette_mode)
        except Exception as exc:
            record_outcome(
                "run", False,
                detail=f"errored: {type(exc).__name__}: {exc}",
                latency_ms=(time.perf_counter() - started) * 1000,
                status="errored")
            raise
        _count_language(str(result.get("language") or lang),
                        ok=bool(result.get("ok")),
                        timed_out=bool(result.get("timed_out")))
        record_outcome(
            "run", bool(result.get("ok")),
            detail=(f"lang={result.get('language')} "
                    f"exit={result.get('exit_code')} "
                    f"timed_out={result.get('timed_out')}"),
            latency_ms=(time.perf_counter() - started) * 1000)
        if self._journal is not None:
            try:
                self._journal.append_result(
                    result, code=code, timeout=timeout,
                    stdin=stdin, args=args)
            except Exception:  # noqa: BLE001 — fail-open journaling
                pass
        return result

    def run_many(self, jobs: list[dict[str, Any]], *,
                 workers: int | None = None) -> dict[str, Any]:
        """Run many code jobs on parallel lanes, per-key ordered.

        Each job is ``{code, lang, timeout, stdin, file, args, env}``
        (same
        surface as :meth:`run`). Jobs execute concurrently on the
        department lanes — no single-lane queue, one slow/timed-out job
        never starves the rest, result *i* answers job *i* however
        the lanes finish, and a job that errors yields an
        ``{"ok": False, "error": ...}`` slot instead of sinking the
        batch (recovery). Lane width is profile-aware scheduling
        with an unlimited owner override (``workers=`` /
        ``NM_EXECBOX_WORKERS``; 0 = sized to the work); capability
        is invariant across profiles.
        """
        from .department import parallel_map, resolve_workers

        started = time.perf_counter()
        if isinstance(jobs, (str, bytes, dict)) or \
                not isinstance(jobs, (list, tuple)):
            raise ToolError(
                "run_many jobs must be a list of job objects, "
                "not a bare string or object")
        if any(not isinstance(job, dict) for job in jobs):
            raise ToolError("run_many each job must be an object")
        seq = list(jobs)

        def _one(job: dict[str, Any]) -> dict[str, Any]:
            with suppress_learning():
                return self.run(
                    job.get("code", ""), lang=job.get("lang", ""),
                    file=job.get("file", ""),
                    timeout=float(job.get("timeout", 30.0)),
                    stdin=job.get("stdin", ""),
                    args=tuple(job.get("args") or ()),
                    env=job.get("env"))

        results = parallel_map(_one, seq, workers=workers,
                               capture_errors=True)
        ok_count = sum(1 for r in results
                       if isinstance(r, dict) and r.get("ok"))
        elapsed = time.perf_counter() - started
        record_outcome(
            "run_many", ok_count == len(seq),
            detail=f"jobs={len(seq)} ok={ok_count} "
                   f"workers={resolve_workers(workers, items=len(seq))}",
            latency_ms=elapsed * 1000)
        return {"results": results, "jobs": len(seq), "ok": ok_count,
                "failed": len(seq) - ok_count,
                "workers": resolve_workers(workers, items=len(seq)),
                "seconds": round(elapsed, 3)}

    def _run_impl(self, code: str, *, lang: str = "", file: str = "",
            timeout: float = 30.0, stdin: str = "",
            args: Sequence[str] = (),
            env: dict[str, str] | None = None,
            egress_token: Any = None, cassette_dir: str = "",
            cassette_mode: str = "record") -> dict[str, Any]:
        """Run code in the sandbox.

        Default is L1 (offline). Pass ``egress_token`` (an
        :class:`~nomorals.core.egress.EgressToken` bound to the task) for
        L2: same result shape plus ``level``/``egress``, with network ON
        only through the token-gated egress proxy. With
        ``cassette_mode="replay"`` the run is L1-offline and recorded
        traffic is replayed through the egress client.
        """
        from ..tools.shell import SandboxLimits, run_sandboxed

        if isinstance(args, (str, bytes)) or \
                not isinstance(args, (list, tuple)):
            raise ToolError(
                "args must be a list of strings, not a bare string")
        if not isinstance(code, str):
            raise ToolError("code must be a string")
        if not (code or "").strip() and not file:
            raise ToolError("run_code needs code or file=")
        lang = normalize_language(lang) or self.detect_language(code, file)
        if not lang:
            raise ToolError(
                "could not detect the language — pass lang= "
                f"({', '.join(sorted(self.languages()))})")
        spec = _LANGS.get(lang)
        if spec is None:
            raise ToolError(
                f"unsupported language {lang!r} — registered: "
                f"{', '.join(sorted(_LANGS))} "
                f"(aliases: {', '.join(sorted(ALIASES))})")
        info = self.languages()[lang]
        if not info.available:
            raise ToolError(
                f"{lang} is not installed here — install "
                f"{' or '.join(spec['bins'])[:60]} first")
        timeout, timeout_clamped = resolve_timeout(timeout)

        if file:
            from ..tools.filesystem import safe_path

            src_path = safe_path(self.context, file, must_exist=True)
            code = src_path.read_text(encoding="utf-8", errors="ignore")

        # session workdir
        from ..tools.sandbox_code import _session_dir

        # Unique per run even under parallel lanes: a timestamp-only
        # stamp collides when batch jobs start in the same
        # millisecond and they would share (and overwrite) one
        # workdir — measured by the wave-5 batch test.
        stamp = (time.strftime("%H%M%S")
                 + f"-{int(time.time() * 1000) % 10000}"
                 + f"-{threading.get_ident() % 100000}"
                 + f"-{next(_run_counter)}")
        work = _session_dir(f"run-{stamp}")
        ext = spec.get("ext") or "txt"
        src = work / f"main.{ext}"
        src.write_text(code, encoding="utf-8")

        # Build the command from the registry templates.  Every
        # substitution is shell-quoted: a binary or workdir path
        # containing spaces must not split into extra argv words.
        # ``run_by_bin`` covers languages whose run syntax depends
        # on which binary won (deno run vs bun vs ts-node).
        quoted = {"bin": shlex.quote(info.binary),
                  "work": shlex.quote(str(work)),
                  "src": shlex.quote(str(src))}
        run_template = (spec.get("run_by_bin") or {}).get(
            os.path.basename(info.binary)) or spec.get(
                "run", "{bin} {src}")
        run_cmd = run_template.format(**quoted)
        if args:
            suffix = " " + " ".join(shlex.quote(str(a)) for a in args)
            if " < " in run_cmd:  # sqlite: args precede the redirect
                run_cmd = run_cmd.replace(" < ", suffix + " < ", 1)
            else:
                run_cmd += suffix
        if "compile" in spec:
            compile_cmd = spec["compile"].format(**quoted)
            command = f"{compile_cmd} && {run_cmd}"
        else:
            command = run_cmd
        # CR-5: stdin is NEVER interpolated into the command string
        # (a fixed heredoc delimiter lets a payload line break out into
        # shell execution). It travels via run_sandboxed(stdin=...) ->
        # Popen.communicate(input=...).

        # ceil, never int(): a 0.5 s timeout must not become a
        # 0-second RLIMIT_CPU that kills the child at exec.
        limits = SandboxLimits(
            cpu_seconds=max(1, math.ceil(timeout)))
        result = None
        if egress_token is not None:
            from ..core.cassette import GenericCassetteStore
            from ..tools.sandbox_l2 import run_sandboxed_l2

            cassette = (GenericCassetteStore(cassette_dir, filename="network_cassettes.jsonl")
                        if cassette_dir else None)
            result = run_sandboxed_l2(
                command, cwd=work, timeout=timeout, stdin=stdin,
                env=env, limits=limits,
                egress_token=egress_token, cassette=cassette,
                cassette_mode=cassette_mode)
        else:
            # Explicit caller env is the owner's choice, so it
            # passes deny-only (PATH/HOME/TMPDIR and LD_/DYLD_/
            # PYTHON* injection keys are still scrubbed by the
            # sandbox); ambient env is never inherited either way.
            result = run_sandboxed(
                command, cwd=work, timeout=timeout, network=False,
                stdin=stdin, env=env, limits=limits,
                env_mode="deny-only" if env else None)
        output_cap = _max_output()
        stdout = _clip_output(result.get("stdout") or "", output_cap)
        stderr = _clip_output(result.get("stderr") or "", output_cap)
        exit_code = int(result.get("exit_code", -1))
        timed_out = bool(result.get("timed_out"))

        # Bounded harvest: code that writes a million files must not
        # hang the result path.  Traversal stops at the owner cap
        # (NM_EXECBOX_MAX_FILES, default 5000 scanned / 50 reported;
        # 0 = unlimited) and truncation is reported, never silent.
        try:
            max_scan = int(os.environ.get(
                "NM_EXECBOX_MAX_FILES", "5000"))
        except ValueError:
            max_scan = 5000
        files = []
        scanned = 0
        harvest_truncated = False
        stack = [work]
        while stack:
            current = stack.pop()
            try:
                entries = list(os.scandir(current))
            except OSError:
                continue
            for entry in entries:
                scanned += 1
                if max_scan and scanned > max_scan:
                    harvest_truncated = True
                    stack.clear()
                    break
                try:
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(Path(entry.path))
                    elif entry.is_file(follow_symlinks=False) \
                            and entry.name != f"main.{ext}":
                        size = entry.stat(
                            follow_symlinks=False).st_size
                        if size <= 200_000:
                            files.append({
                                "path": str(Path(entry.path)
                                            .relative_to(work)),
                                "bytes": size})
                except (OSError, ValueError):
                    continue
        files.sort(key=lambda row: row["path"])
        return {
            "language": lang,
            "binary": info.binary,
            "stdout": stdout,
            "stderr": stderr,
            "exit_code": exit_code,
            "ok": exit_code == 0 and not timed_out,
            "seconds": round(float(result.get("seconds", 0.0)), 3),
            "timed_out": timed_out,
            "backend": result.get("backend", ""),
            "network_enforced": bool(result.get("network_enforced", False)),
            "fs_confined": bool(result.get("fs_confined", False)),
            "level": result.get("level", "L1"),
            "egress": result.get("egress", {"mode": "L1", "network": False}),
            "workdir": str(work),
            "files": files[:50],
            "files_total": len(files),
            "files_truncated": harvest_truncated or len(files) > 50,
            "timeout_s": timeout,
            "timeout_clamped": timeout_clamped,
            "stdout_chars": len(result.get("stdout") or ""),
            "stderr_chars": len(result.get("stderr") or ""),
            "truncated": bool(output_cap) and (
                len(result.get("stdout") or "") > output_cap or
                len(result.get("stderr") or "") > output_cap),
        }

    # ── CI loop: run → fail → model rewrite → re-run until green ─────────
    def run_until_green(self, code: str, *, lang: str = "",
                        max_rounds: int = 4, timeout: float = 30.0,
                        expected: str = "") -> dict[str, Any]:
        """Run the code; while it fails, let the model fix it and re-run.

        Green means exit code 0 (plus ``expected`` text in stdout when
        given).  Each fix round sends the code + the failing output to the
        router and asks for a complete corrected rewrite.  Without an LLM
        backend the loop honestly reports the last failure — no pretending.
        """
        max_rounds = resolve_rounds(max_rounds)
        _started = time.perf_counter()
        current = code
        history: list[dict[str, Any]] = []
        final: dict[str, Any] | None = None
        green = False

        round_no = 0
        while max_rounds == 0 or round_no < max_rounds:
            round_no += 1
            try:
                with suppress_learning():
                    final = self.run(current, lang=lang, timeout=timeout)
            except Exception as exc:
                record_outcome(
                    "run_until_green", False,
                    detail=f"errored: {type(exc).__name__}: {exc}",
                    latency_ms=(time.perf_counter() - _started) * 1000,
                    status="errored")
                raise
            ok = bool(final.get("ok"))
            if ok and expected:
                ok = expected in (final.get("stdout") or "")
            entry = {
                "round": round_no,
                "exit_code": final.get("exit_code"),
                "ok": ok,
                "timed_out": bool(final.get("timed_out")),
                "stdout_tail": (final.get("stdout") or "")[-400:],
                "stderr_tail": (final.get("stderr") or "")[-800:],
                "seconds": final.get("seconds"),
            }
            history.append(entry)
            if ok:
                green = True
                break
            if max_rounds and round_no >= max_rounds:
                break

            # ask the model for a fixed rewrite
            fixed, fix_note = self._fix_code(
                current, lang, final, expected)
            entry["fix_note"] = fix_note
            if fixed is None:
                break
            entry["fixed_by"] = "model"
            current = fixed

        record_outcome(
            "run_until_green", green,
            detail=f"rounds={len(history)} lang={lang or 'auto'}",
            latency_ms=(time.perf_counter() - _started) * 1000)
        return {
            "green": green,
            "rounds": len(history),
            "max_rounds": max_rounds,
            "final_code": current,
            "final_run": final,
            "history": history,
            "expected": expected,
            "note": "" if green else (
                "still red after "
                f"{len(history)} rounds — see the last stderr_tail for the "
                "failure; widen max_rounds or hand the final_code to a "
                "human/model with more context"),
        }

    # ── green = test suite: whole files & projects ─────────────────────────
    _TEST_FILE_RE = re.compile(r"^(test_.*|.*_test)\.py$|^tests?(/|$)")
    _SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv",
                  "build", "dist", ".next", ".tox", ".mypy_cache",
                  ".pytest_cache", "coverage", ".cache", ".local"}

    def _iter_project_files(self, root: "Path", *,
                            cap: int = 5000) -> list["Path"]:
        """Project files, skip-dirs pruned, traversal bounded.

        ``rglob`` over a huge tree (vendored deps, build output)
        made green-criterion selection itself the slow queue; the
        walk prunes skip dirs during traversal and stops at ``cap``
        files (0 = unlimited, owner override).
        """
        out: list[Path] = []
        stack = [root]
        while stack:
            current = stack.pop()
            try:
                entries = list(os.scandir(current))
            except OSError:
                continue
            for entry in entries:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        if entry.name not in self._SKIP_DIRS:
                            stack.append(Path(entry.path))
                    elif entry.is_file(follow_symlinks=False):
                        out.append(Path(entry.path))
                        if cap and len(out) >= cap:
                            return sorted(out)
                except OSError:
                    continue
        return sorted(out)

    def _resolve_target(self, path: str) -> "Path":
        from ..tools.filesystem import safe_path

        return safe_path(self.context, path, must_exist=True)

    def _test_command(self, root: "Path") -> tuple[list[str], str]:
        """Choose the green-criterion command for a path.

        * project dir  → its test suite (pytest when installed + present,
          else unittest discover; npm test, go test, cargo test,
          make test, mvn/gradle test for their project shapes)
        * test file    → that file as a test run
        * other file   → the file itself, exit 0
        """
        import sys

        if root.is_dir():
            pkg = root / "package.json"
            if pkg.exists():
                try:
                    import json as _json

                    data = _json.loads(pkg.read_text(errors="ignore"))
                    if (data.get("scripts") or {}).get("test"):
                        npm = shutil.which("npm") or "npm"
                        return [npm, "test", "--silent"], "npm test"
                except (ValueError, OSError):  # noqa: E103 - falls through to unittest detection
                    pass
            # Non-Python project shapes first when their manifest is
            # the project's identity and no Python suite competes.
            project_files = self._iter_project_files(root)
            py_tests = [
                p for p in project_files
                if p.suffix == ".py"
                and self._TEST_FILE_RE.match(p.name)
            ]
            if not py_tests:
                for manifest, cmd, label in (
                        ("go.mod", ["go", "test", "./..."], "go test ./..."),
                        ("Cargo.toml", ["cargo", "test"], "cargo test"),
                        ("pom.xml", ["mvn", "-q", "test"], "mvn test"),
                        ("build.gradle", ["gradle", "test"], "gradle test"),
                        ("build.gradle.kts", ["gradle", "test"],
                         "gradle test")):
                    if (root / manifest).exists():
                        binary = shutil.which(cmd[0]) or cmd[0]
                        return [binary, *cmd[1:]], label
                makefile = root / "Makefile"
                if makefile.exists():
                    try:
                        text = makefile.read_text(errors="ignore")
                    except OSError:
                        text = ""
                    if re.search(r"(?m)^test\s*:", text):
                        make = shutil.which("make") or "make"
                        return [make, "test"], "make test"
            if py_tests:
                # unittest is ALWAYS good enough: the green criterion must not
                # hinge on whether an optional package happens to be
                # installed here. pytest is chosen only when the suite
                # actually speaks pytest (imports/markers/fixtures).
                def _uses_pytest() -> bool:
                    for tp in py_tests[:20]:
                        try:
                            text = tp.read_text(errors="ignore")
                        except OSError:
                            continue
                        if "import pytest" in text or "pytest.mark" in text \
                                or "pytest.fixture" in text:
                            return True
                    return False

                try:
                    import importlib.util

                    have_pytest = importlib.util.find_spec("pytest") is not None
                except (ImportError, ValueError):
                    have_pytest = False
                if have_pytest and _uses_pytest():
                    return ([sys.executable, "-m", "pytest", "-q",
                             str(root)], "pytest -q <project>")
                tests_dir = str(root / "tests") if (root / "tests").is_dir() \
                    and any(p.parent == root / "tests"
                            or (root / "tests") in p.parents
                            for p in py_tests) \
                    else str(root)
                # no top-level-dir arg: with cwd=root the project root is on
                # sys.path, which is what makes `import <module>` work from
                # the test files (passing a top-level dir made discover find
                # 0 tests and report a false green)
                return ([sys.executable, "-m", "unittest", "discover",
                         "-s", tests_dir, "-p", "test_*.py"],
                        "unittest discover <project>")
            main = root / "main.py"
            if not main.exists():
                pys = sorted(p for p in root.glob("*.py"))
                if pys:
                    main = pys[0]
            if main.exists():
                return [sys.executable, str(main)], f"python {main.name}"
            raise ToolError(
                f"no test suite or runnable entry found in {root} "
                "(test_*.py files, tests/ dir, package.json test "
                "script, go.mod, Cargo.toml, Makefile test target, "
                "pom.xml, build.gradle, or main.py)")
        # a single file
        if self._TEST_FILE_RE.match(root.name) and root.suffix == ".py":
            return [sys.executable, str(root)], f"python {root.name} (tests)"
        return [sys.executable, str(root)], f"python {root.name}"

    def _run_cmd(self, cmd: list[str], cwd: str,
                 timeout: float) -> dict[str, Any]:
        """Run a project test command INSIDE the sandbox.

        This used to be a bare ``subprocess.run``: the suite inherited
        the full parent environment (secrets included) and the full
        filesystem, while the module contract claims CodeRunner extends
        the sandbox the whole system uses. A project's test suite is
        exactly the untrusted-input surface the sandbox exists for, so
        it now runs through :func:`run_sandboxed` like every other
        execution path — scrubbed env, cwd = the project, network off,
        rlimits, process-group timeout kill. ``run_sandboxed`` reports
        timeouts in-band (``timed_out``) instead of raising.
        """
        import shlex

        from ..tools.shell import SandboxLimits, run_sandboxed

        result = run_sandboxed(
            shlex.join([str(part) for part in cmd]),
            cwd=cwd, timeout=timeout, network=False,
            limits=SandboxLimits(cpu_seconds=int(timeout)),
            max_output=2_000_000)
        return {
            "exit_code": result.get("exit_code", -1),
            "ok": result.get("exit_code") == 0
            and not result.get("timed_out"),
            "stdout": (result.get("stdout") or "")[-20_000:],
            "stderr": (result.get("stderr") or "")[-20_000:],
            "timed_out": bool(result.get("timed_out")),
            "seconds": result.get("seconds", 0.0),
            "backend": result.get("backend", ""),
            "network_enforced": bool(result.get("network_enforced", False)),
            "fs_confined": bool(result.get("fs_confined", False)),
        }

    @staticmethod
    def _traceback_files(stderr: str) -> list[str]:
        """File names mentioned in a Python traceback."""
        out: list[str] = []
        for m in re.finditer(
                r'File "([^"]+\.py)", line \d+', stderr):
            name = m.group(1)
            if name not in out:
                out.append(name)
        return out

    def _project_context(self, root: "Path",
                         result: dict[str, Any]) -> tuple[str, list["Path"]]:
        """Layout + the files a failing round most likely touched."""
        files: list["Path"] = []
        if root.is_dir():
            files = self._iter_project_files(root)[:40]
        else:
            files = [root]
        lines = []
        if root.is_dir():
            lines.append(f"Project: {root}")
            for p in files:
                try:
                    size = p.stat().st_size
                except OSError:
                    size = 0
                lines.append(f"  {p.relative_to(root)}  ({size} B)")
        # include the files the traceback blames + the test files, full text
        blamed = [b for b in self._traceback_files(
            result.get("stderr", ""))]
        wanted: list["Path"] = []
        for b in blamed:
            for p in files:
                if str(p).endswith(b) or b.endswith(str(p)):
                    if p not in wanted:
                        wanted.append(p)
        for p in files:
            if self._TEST_FILE_RE.match(p.name) and p not in wanted:
                wanted.append(p)
        wanted = wanted[:6]
        for p in wanted:
            try:
                text = p.read_text(errors="ignore")[:15000]
            except OSError:
                continue
            rel = p.relative_to(root) if root.is_dir() else p.name
            lines.append(f"\n=== {rel} ===\n{text}")
        return "\n".join(lines), files

    def _fix_project(self, root: "Path", ctx: str,
                     run_result: dict[str, Any],
                     *, fix_policy: str = "reject",
                     max_fix_files: int = 0,
                     max_fix_bytes: int = 0) -> tuple[list[tuple["Path", str]], str]:
        # CR-4 fix policies (all options, safe default "reject"):
        #   "reject" — a FILE section escaping the project root (or an
        #     absolute path / symlink) is skipped + logged.
        #   "allow" — escapes are written anyway; ONLY with the explicit
        #     env opt-in NM_EXECBOX_ALLOW_FIX_ESCAPE=1 (a bare config
        #     value can never allow it).
        # Caps (max_fix_files / max_fix_bytes) are configurable per call;
        # 0 = no cap, which is the default.
        """One rewrite round. Returns (list of (path, new_content), note)."""
        router = getattr(self.context, "router", None)
        if router is None:
            return [], ("no LLM backend available — automatic project "
                        "fixing needs a configured model (the suite ran "
                        "and failed; the failure is in final_run)")
        prompt = (
            "A project\'s test suite is FAILING. Fix the code until the "
            "suite is green.\n\n"
            f"Suite command output (exit {run_result.get('exit_code')}):\n"
            f"STDERR:\n{(run_result.get('stderr') or '')[-6000:]}\n\n"
            f"STDOUT (tail):\n{(run_result.get('stdout') or '')[-2000:]}\n\n"
            f"Project context (layout + relevant file contents):\n{ctx[:24000]}\n\n"
            "Reply with the COMPLETE corrected content of EACH file that "
            "needs to change, in this exact format — one section per "
            "file, a `# FILE: <relative/path>` line, then a fenced code "
            "block with the FULL file (never a diff, never a snippet, "
            "never placeholders):\n\n"
            "# FILE: path/to/file.py\n"
            "```python\n<full file>\n```\n\n"
            "Only files that must change. No explanation outside the "
            "sections."
        )
        try:
            from ..llm.base import Message, SamplingParams

            resp = brain_for(self.context).chat(
                [Message.system(
                    "You are a surgical test-suite repair engine. You "
                    "make failing test suites green by rewriting the "
                    "minimal set of files. You always emit complete "
                    "files, never diffs."),
                 Message.user(prompt)],
                SamplingParams(temperature=0.1, max_tokens=8000), task_kind="chat")
            if not resp.ok or not (resp.text or "").strip():
                return [], f"model fix failed: {resp.error or 'empty response'}"
            out: list[tuple[Path, str]] = []
            # CR-4: model output is untrusted — containment, caps.
            _root = root.resolve() if root.is_dir() else root.parent.resolve()
            _MAX_FIX_FILES = int(max_fix_files)
            _MAX_FIX_BYTES = int(max_fix_bytes)
            _allow_escape = fix_policy == "allow" and os.environ.get("NM_EXECBOX_ALLOW_FIX_ESCAPE", "") in {"1", "true", "yes"}
            # A section ends at a fence followed by the next FILE
            # header or end-of-reply, so code containing ``` (docs,
            # markdown templates) is not truncated at its first
            # inner fence.  Duplicate sections: last wins, counted.
            seen_targets: dict[Path, int] = {}
            duplicates = 0
            for m in re.finditer(
                    r"#\s*FILE:\s*(\S+)\s*\n"
                    r"```[a-zA-Z0-9_+-]*\s*\n(.*?)\n```"
                    r"(?=\s*(?:#\s*FILE:|\Z))",
                    resp.text, re.S):
                rel = m.group(1).strip()
                content = m.group(2).rstrip("\n") + "\n"
                if not self._CODE_TOKENS.search(content):
                    continue  # chatty garbage, not code
                if _MAX_FIX_FILES and len(out) >= _MAX_FIX_FILES:
                    _log.warning("execbox _fix_project: file-count cap %d hit; ignoring further FILE sections", _MAX_FIX_FILES)
                    break
                if _MAX_FIX_BYTES and len(content.encode("utf-8", errors="ignore")) > _MAX_FIX_BYTES:
                    _log.warning("execbox _fix_project: skipping oversized FILE section %r (>%d bytes)", rel, _MAX_FIX_BYTES)
                    continue
                if Path(rel).is_absolute() and not _allow_escape:
                    _log.warning("execbox _fix_project: rejecting absolute path %r", rel)
                    continue
                try:
                    target = (_root / rel).resolve()
                    target.relative_to(_root)
                except (ValueError, RuntimeError):
                    if _allow_escape:
                        _log.warning("execbox _fix_project: ALLOWING escape %r (fix_policy=allow, NM_EXECBOX_ALLOW_FIX_ESCAPE=1)", rel)
                    else:
                        _log.warning("execbox _fix_project: rejecting path escaping project root: %r", rel)
                        continue
                # Symlink escape: a pre-existing symlink inside the root
                # pointing out is caught by resolve()+relative_to above;
                # a symlink component that is itself the target is also
                # rejected when it already exists and points outside.
                if target.is_symlink():
                    _log.warning("execbox _fix_project: rejecting symlinked target %r", rel)
                    continue
                if target in seen_targets:
                    duplicates += 1
                    out[seen_targets[target]] = (target, content)
                else:
                    seen_targets[target] = len(out)
                    out.append((target, content))
            if not out:
                return [], ("model returned no usable FILE sections "
                            f"(got: {(resp.text or '')[:80].strip()!r})")
            note = f"rewrote {len(out)} file(s) by model"
            if duplicates:
                note += f" ({duplicates} duplicate section(s), last won)"
            return out, note
        except Exception as exc:  # noqa: BLE001
            return [], f"model fix error: {exc}"

    def run_project_until_green(self, path: str, *,
                                max_rounds: int = 4,
                                timeout: float = 180.0,
                                command: str = "",
                                fix_policy: str = "reject",
                                max_fix_files: int = 0,
                                max_fix_bytes: int = 0,
                                restore_on_red: bool = False,
                                ) -> dict[str, Any]:
        """Run a FILE or whole PROJECT until its test suite is green.

        Green = exit 0 of the suite: unittest/pytest for Python,
        ``npm test`` for JS projects, the file itself for a plain script.
        The suite itself runs in the sandbox (see :meth:`_run_cmd`); the
        model's file rewrites between rounds are host-side by design —
        fixing the owner's project is the tool's purpose.
        While red, the model gets the failing output + the relevant files
        and rewrites what must change; the suite re-runs each round.
        Without an LLM backend the loop honestly reports the last failure.
        Fix writes are atomic (tmp + replace) and every touched file's
        original bytes are backed up first; ``restore_on_red=True``
        puts the project back exactly as found when the loop ends red.
        """
        max_rounds = resolve_rounds(max_rounds)
        _started = time.perf_counter()
        try:
            root = self._resolve_target(path)
        except Exception as exc:
            record_outcome(
                "run_project_until_green", False,
                detail=f"errored: {type(exc).__name__}: {exc}",
                latency_ms=(time.perf_counter() - _started) * 1000,
                status="errored")
            raise
        try:
            if command:
                import shlex as _shlex
                cmd = _shlex.split(command)
                if not cmd:
                    raise ToolError("empty command")
                label = command
            else:
                cmd, label = self._test_command(root)
        except Exception as exc:
            record_outcome(
                "run_project_until_green", False,
                detail=f"errored: {type(exc).__name__}: {exc}",
                latency_ms=(time.perf_counter() - _started) * 1000,
                status="errored")
            raise
        cwd = str(root if root.is_dir() else root.parent)
        history: list[dict[str, Any]] = []
        final: dict[str, Any] | None = None
        green = False
        files_changed: list[str] = []
        backups: dict[str, bytes | None] = {}
        round_no = 0
        while max_rounds == 0 or round_no < max_rounds:
            round_no += 1
            # M-13: _run_cmd reports timeouts in-band (timed_out) via
            # run_sandboxed and never raises TimeoutExpired — the old
            # except here was dead code and is removed.
            final = self._run_cmd(cmd, cwd, timeout)
            entry = {
                "round": round_no, "exit_code": final.get("exit_code"),
                "ok": final.get("ok"),
                "timed_out": bool(final.get("timed_out")),
                "stdout_tail": (final.get("stdout") or "")[-400:],
                "stderr_tail": (final.get("stderr") or "")[-800:],
                "seconds": final.get("seconds"),
            }
            history.append(entry)
            if final.get("ok"):
                green = True
                break
            if max_rounds and round_no >= max_rounds:
                break
            ctx, _files = self._project_context(root, final)
            fixes, note = self._fix_project(root, ctx, final,
                                            fix_policy=fix_policy,
                                            max_fix_files=max_fix_files,
                                            max_fix_bytes=max_fix_bytes)
            entry["fix_note"] = note
            if not fixes:
                break
            for target, content in fixes:
                if str(target) not in backups:
                    backups[str(target)] = (
                        target.read_bytes() if target.exists() else None)
                target.parent.mkdir(parents=True, exist_ok=True)
                tmp = target.with_name(
                    f".{target.name}.execbox-tmp-{os.getpid()}")
                tmp.write_text(content, encoding="utf-8")
                os.replace(tmp, target)  # atomic: never a torn file
                if str(target) not in files_changed:
                    files_changed.append(str(target))
            entry["fixed_files"] = [str(t) for t, _ in fixes]

        restored = False
        if not green and restore_on_red and backups:
            for path_str, original in backups.items():
                target = Path(path_str)
                try:
                    if original is None:
                        target.unlink(missing_ok=True)
                    else:
                        target.write_bytes(original)
                except OSError:
                    pass
            restored = True
        record_outcome(
            "run_project_until_green", green,
            detail=f"criterion={label} rounds={len(history)} "
                   f"files_changed={len(files_changed)}",
            latency_ms=(time.perf_counter() - _started) * 1000)
        return {
            "green": green,
            "target": str(root),
            "criterion": label,
            "rounds": len(history),
            "max_rounds": max_rounds,
            "files_changed": files_changed,
            "backups": sorted(backups),
            "restored_on_red": restored,
            "final_run": final,
            "history": history,
            "note": "" if green else (
                "still red after "
                f"{len(history)} rounds — last failure is in "
                "final_run.stderr_tail; widen max_rounds or hand "
                "files_changed + the suite output to a human"),
        }

    def _fix_code(self, code: str, lang: str,
                  run_result: dict[str, Any],
                  expected: str = "") -> tuple[str | None, str]:
        """One rewrite round. Returns (new_code or None, note)."""
        router = getattr(self.context, "router", None)
        if router is None:
            return None, ("no LLM backend available — automatic fixing "
                          "needs a configured model (the code ran and "
                          "failed; the failure is in final_run)")
        lang = lang or (run_result.get("language") or "")
        spec = (f"Expected in stdout: {expected!r}\n" if expected else "")
        prompt = (
            f"The following {lang or 'code'} was executed and FAILED.\n\n"
            f"Code:\n```\n{code}\n```\n\n"
            f"Exit code: {run_result.get('exit_code')}\n"
            f"Stderr:\n{(run_result.get('stderr') or '')[-2000:]}\n"
            f"Stdout:\n{(run_result.get('stdout') or '')[-2000:]}\n\n"
            f"{spec}"
            "Fix it. Reply with ONLY the complete corrected program in a "
            "single fenced code block — no explanation, no truncation, no "
            "placeholders."
        )
        try:
            from ..llm.base import Message, SamplingParams

            resp = brain_for(self.context).chat(
                [Message.system(
                    "You are a surgical code repair engine. You rewrite "
                    "failing programs so they run cleanly and produce the "
                    "requested output. You never lecture; you only emit "
                    "the fixed code."),
                 Message.user(prompt)],
                SamplingParams(temperature=0.1, max_tokens=8000), task_kind="chat")
            if not resp.ok or not (resp.text or "").strip():
                return None, f"model fix failed: {resp.error or 'empty response'}"
            fixed = self._extract_code_block(resp.text, lang)
            if not fixed or not fixed.strip():
                return None, ("model returned no usable code "
                              f"(got: {(resp.text or '')[:80].strip()!r})")
            return fixed, "rewritten by model"
        except Exception as exc:  # noqa: BLE001
            return None, f"model fix error: {exc}"

    #: token that should appear somewhere in real source code
    _CODE_TOKENS = re.compile(
        r"(?m)^\s*(def |class |import |from |return |print\(|if |elif |"
        r"else:|for |while |function |const |let |var |echo |exit |main|"
        r"#include|package |public |fun |fn |SELECT |INSERT |BEGIN |END |"
        r"#!|//|\{|\}|=|\w+\s*=[^=])")

    @classmethod
    def _extract_code_block(cls, text: str, lang: str = "") -> str:
        """Pull the (longest) fenced block out of a model reply.  Without
        fences, the raw text is used only if it plausibly IS code — this
        keeps chatty non-compliant replies ("working on it…") out of the
        sandbox."""
        m = re.findall(r"```[a-zA-Z0-9_+-]*\s*\n(.*?)```", text, re.S)
        blocks = [b for b in m if b.strip()]
        if blocks:
            return max(blocks, key=len).strip()
        raw = text.strip()
        if len(raw) < 20 or not cls._CODE_TOKENS.search(raw):
            return ""
        return raw


def register(registry: Any) -> None:
    """Register the ``run_code`` tool on the shared registry."""
    context = registry.context

    @registry.register(
        "run_code",
        description=(
            "Execute code in the sandbox and get structured results: "
            "30+ languages (python, javascript/typescript, bash/zsh/fish, "
            "powershell, ruby, perl, php, lua, tcl, awk, julia, deno, bun, "
            "r, haskell, elixir, dart, zig, swift, kotlin, groovy, java, "
            "sqlite, octave, crystal, c, cpp, rust, go, nim — whatever is "
            "installed; aliases py/js/ts/sh/c++ resolve). Returns stdout, "
            "stderr, exit code, wall time, timeout flag, and files the code "
            "wrote. action=run (code|file, lang, timeout, stdin) | "
            "until_green (code|project, lang, max_rounds, expected) — CI "
            "loop: run, and on failure the model rewrites and it runs "
            "again until exit 0. With project= (a file or whole project "
            "path) green = the test suite (unittest/pytest/npm test). "
            "| languages | detect (code|file -> language) | batch "
            "(jobs=[{code,lang,timeout,stdin,args,env}] run on parallel "
            "lanes, per-key ordered) | report (output -> structured "
            "pytest/unittest/junit/go/cargo verdict + coverage) | "
            "health | metrics. run accepts "
            "args=[...] argv and env={...} (sandbox-scrubbed)."
        ),
        capability=Capability.EXEC_SHELL,
    )
    def run_code(action: str = "run", code: str = "", file: str = "",
                 lang: str = "", timeout: float = 30.0,
                 stdin: str = "", max_rounds: int = 4,
                 expected: str = "", project: str = "",
                 jobs: list[dict[str, Any]] | None = None,
                 workers: int | None = None,
                 args: list[str] | None = None,
                 env: dict[str, str] | None = None) -> dict[str, Any]:
        box = CodeRunner(context)
        if action == "languages":
            return {"languages": [L.to_dict() for L in box.languages().values()]}
        if action == "detect":
            return {"language": box.detect_language(code, file),
                    "normalized": normalize_language(lang) if lang else ""}
        if action == "batch":
            return box.run_many(list(jobs or []), workers=workers)
        if action == "health":
            from .department import execbox_health

            return execbox_health(box)
        if action == "report":
            from .evidence import parse_output

            return parse_output(code, framework=lang).to_dict()
        if action == "metrics":
            return {"metrics": metrics(), "learning": learning_stats()}
        if action == "until_green":
            if project:
                return box.run_project_until_green(
                    project, max_rounds=max_rounds, timeout=timeout)
            return box.run_until_green(code, lang=lang,
                                       max_rounds=max_rounds,
                                       timeout=timeout, expected=expected)
        if action != "run":
            raise ToolError(f"unknown run_code action {action!r}")
        return box.run(code, lang=lang, file=file, timeout=timeout,
                       stdin=stdin, args=tuple(args or ()), env=env)


# ---------------------------------------------------------------------------
# Corporation organ re-exports (specialists/lanes/QA/standalone proof).
# Imported last: department.py lazy-imports this package at call time,
# so there is no import cycle and ``nomorals.execbox`` keeps every
# name it had as a flat module (CodeRunner, Language, MAX_OUTPUT,
# brain_for patch point, register, …).
# ---------------------------------------------------------------------------

from .department import (  # noqa: E402
    SPECIALISTS,
    execbox_health,
    main,
    parallel_map,
    qa_self_check,
    resolve_workers,
    self_proof,
)
from .query import (  # noqa: E402
    execbox_is_write,
    execbox_query,
    format_execbox_query,
)
