"""Sandboxed shell execution.

Layered isolation, strongest available first:

1. ``bwrap`` (bubblewrap) — real namespace isolation, if installed *and* working.
   ``detect_backend`` probes each candidate at runtime: a shipped binary is not
   a working backend (containers often lack the mounts the sandbox needs).
2. ``unshare`` — namespaces without the bwrap dependency, probed the same way.
3. ``resource.setrlimit`` — CPU seconds, address space, file size, process count.
   Always applied, even under bwrap, because limits are the backstop.
4. cwd — the process starts in the workdir. Only bwrap makes that a jail
   (the workdir is bind-mounted as the child's whole writable world);
   under unshare/rlimit the filesystem stays fully visible.

Plus a hard wall-clock timeout that kills the process group, not just the parent,
so ``sleep 999 &`` cannot outlive the call.

Network is disabled by default *on the namespace backends*: bwrap drops
the net namespace, unshare adds ``--net``. Under the rlimit fallback
``network=False`` only strips proxy variables — the network stays
reachable. A code-execution tool with open network access is a
remote-access trojan the moment an agent is prompt-injected by a page
it fetched, so results carry ``network_enforced`` / ``fs_confined`` /
``proc_confined``: which of the requested guarantees the backend that
actually ran could and did provide.

One container wall, named rather than worked around: the unshare
backend's ``--mount-proc`` (a fresh ``/proc`` hiding host PIDs)
fails on containers that refuse the proc mount (``mount /proc
failed: Operation not permitted``) — the PID and net namespaces
still work there, only the proc remount is refused. The probe
tries the full invocation, then the same invocation without
``--mount-proc``; when the no-proc variant is what runs, the
backend stays ``unshare`` and ``proc_confined`` reads False, so
callers know the child can see host PIDs in ``/proc`` (it still
cannot signal them — the PID namespace and the user mapping hold —
and the filesystem was never jailed under unshare in the first
place). A flag that disagrees with its observation is a lie; the
no-proc variant is a weaker tier of the same backend, not a
silent downgrade to rlimit.
"""

from __future__ import annotations

import os
import shutil

try:
    import resource
except ImportError:  # Windows: no POSIX resource module; rlimits unavailable
    resource = None  # type: ignore[assignment]
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from ..core.errors import SandboxError, ToolError
from ..core.logging_setup import get_logger
from ..core.own_processes import mark_spawned_exited, register_spawned
from ..core.policy import Capability

__all__ = ["SandboxLimits", "register", "run_sandboxed"]

_log = get_logger(__name__)

DEFAULT_LIMITS = {
    "cpu_seconds": 120,
    "address_space_mb": 2048,
    "file_size_mb": 256,
    "max_processes": 64,
}


class SandboxLimits:
    """Resource ceilings applied to the child via ``setrlimit``."""

    def __init__(
        self,
        *,
        cpu_seconds: int = 120,
        address_space_mb: int = 2048,
        file_size_mb: int = 256,
        max_processes: int = 64,
    ) -> None:
        self.cpu_seconds = cpu_seconds
        self.address_space_mb = address_space_mb
        self.file_size_mb = file_size_mb
        self.max_processes = max_processes

    def preexec(self) -> None:
        """Runs in the child after fork, before exec."""
        if resource is not None:
            # Windows / non-POSIX: no rlimits available. The cwd jail and
            # wall-clock timeout still apply; only the rlimit backstop is off.
            _set(resource.RLIMIT_CPU, self.cpu_seconds, self.cpu_seconds + 5)
            _set(resource.RLIMIT_AS, self.address_space_mb * 1024 * 1024, self.address_space_mb * 1024 * 1024)
            _set(resource.RLIMIT_FSIZE, self.file_size_mb * 1024 * 1024, self.file_size_mb * 1024 * 1024)
            # RLIMIT_NPROC counts every thread of our UID machine-wide. Setting it
            # below what this UID already runs makes even /bin/sh fail to fork
            # ("Cannot fork") on a busy machine — so floor the ceiling above
            # ambient usage. Fork-bomb protection is preserved: the ceiling still
            # caps runaway forking, just never below what already exists.
            try:
                ambient = _uid_thread_count()
            except Exception:  # noqa: BLE001 - /proc may be unavailable; keep the configured ceiling
                ambient = 0
            nproc = max(self.max_processes, ambient + 64)
            _set(resource.RLIMIT_NPROC, nproc, nproc)
            _set(resource.RLIMIT_CORE, 0, 0)
        try:
            os.setsid()  # own process group, so the whole tree can be signalled
        except OSError:  # pragma: no cover - already a leader  # noqa: E103 - already documented
            pass
        except AttributeError as exc:  # pragma: no cover - no setsid on Windows
            _log.debug("shell.preexec failed", exc_info=True)


def _set(which: int, soft: int, hard: int) -> None:
    if resource is None:  # Windows / non-POSIX: no rlimits; silently skip
        return
    try:
        resource.setrlimit(which, (soft, hard))
    except (ValueError, OSError) as exc:  # pragma: no cover - platform limits vary
        _log.debug("setrlimit(%s) failed: %s", which, exc)


def _uid_thread_count() -> int:
    """Threads currently owned by our real UID.

    RLIMIT_NPROC is enforced per real UID across the whole machine, not per
    sandbox, so the sandbox ceiling must be measured against this.
    """
    try:
        uid = os.getuid()
    except AttributeError:  # pragma: no cover - no getuid on Windows
        return 0
    count = 0
    try:
        pids = os.listdir("/proc")
    except OSError:
        return 0
    for pid in pids:
        if not pid.isdigit():
            continue
        try:
            if os.stat(f"/proc/{pid}").st_uid != uid:
                continue
            count += len(os.listdir(f"/proc/{pid}/task"))
        except OSError:
            continue  # exited (or unreadable) between the two syscalls
    return count


# Probe commands: trivial, no network, run once per process per backend.
# They use the same isolation flags run_sandboxed applies, so a passing probe
# means the backend works under the exact invocation we will use.
_PROBE_ARGV: dict[str, list[str]] = {
    "bwrap": ["bwrap", "--ro-bind", "/usr", "/usr", "--proc", "/proc", "--dev", "/dev", "/bin/true"],
    "unshare": ["unshare", "--map-root-user", "--fork", "--pid", "--mount-proc", "/bin/true"],
}
#: The unshare invocation without the proc remount, for containers
#: that refuse the ``/proc`` mount while the PID/net namespaces
#: still work — the same backend, one weaker tier (see the module
#: docstring). Only unshare has a no-proc variant.
_PROBE_ARGV_NOPROC: dict[str, list[str]] = {
    "unshare": ["unshare", "--map-root-user", "--fork", "--pid", "/bin/true"],
}
_PROBE_TIMEOUT = 5.0
_PROBE_CACHE: dict[str, bool] = {}
#: Which unshare invocation the probe proved: "proc" (fresh /proc)
#: or "noproc" (host /proc stays visible). Populated by
#: :func:`_probe_backend`; absent until unshare is probed.
_PROBE_VARIANT: dict[str, str] = {}


def _run_probe_argv(argv: list[str]) -> tuple[bool, str]:
    """Run one probe argv → (passed, stderr text)."""
    try:
        probe = subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=_PROBE_TIMEOUT,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"probe error: {exc}"
    if probe.returncode == 0:
        return True, "probe passed"
    return False, (probe.stderr or b"").decode(
        "utf-8", errors="replace").strip()


def _probe_backend(name: str) -> bool:
    """Return True if *name* works at runtime, not merely that it is installed.

    ``shutil.which`` only proves the binary exists — a container can ship
    ``unshare`` while refusing the ``/proc`` mount it needs, failing at runtime
    with ``mount /proc failed: Operation not permitted``. The probe result is
    cached at module level, so each backend is probed at most once per process.
    For unshare the full invocation is tried first; when the proc remount is
    what fails, the no-proc invocation is tried, and the variant that worked
    is recorded in :data:`_PROBE_VARIANT` — the backend is usable either way,
    and the variant says which tier of it ran.
    """
    if name in _PROBE_CACHE:
        return _PROBE_CACHE[name]
    usable = False
    if shutil.which(name) is None:
        _log.debug("sandbox backend %s is not installed", name)
    else:
        usable, detail = _run_probe_argv(_PROBE_ARGV[name])
        if not usable:
            _log.debug("sandbox backend %s probe exited: %s", name, detail)
        if name == "unshare":
            if usable:
                _PROBE_VARIANT[name] = "proc"
            else:
                noproc_ok, noproc_detail = _run_probe_argv(
                    _PROBE_ARGV_NOPROC[name])
                if noproc_ok:
                    usable = True
                    _PROBE_VARIANT[name] = "noproc"
                    _log.debug(
                        "sandbox backend unshare runs without a fresh "
                        "/proc (full probe failed: %s)", detail)
                else:
                    _log.debug(
                        "sandbox backend unshare no-proc probe failed: %s",
                        noproc_detail)
    _PROBE_CACHE[name] = usable
    return usable


def unshare_mounts_proc() -> bool:
    """Does the unshare backend mount a fresh ``/proc`` here?

    True on a host where the full probe passed; False where the
    no-proc variant is what runs (the container refuses the proc
    mount) or where unshare does not work at all. Probes once,
    cached — the same probe ``detect_backend`` runs.
    """
    _probe_backend("unshare")
    return _PROBE_VARIANT.get("unshare") == "proc"


def proc_confined(backend: str) -> bool:
    """Does ``backend`` hide host PIDs behind a fresh ``/proc``?

    bwrap always does (its ``--proc`` bind); unshare does when its
    proc variant runs and does not on the no-proc variant; the
    rlimit floor never does. This is the flag ``run_sandboxed``
    reports, so a caller never has to re-derive it.
    """
    if backend == "bwrap":
        return True
    if backend == "unshare":
        return unshare_mounts_proc()
    return False


def detect_backend(preferred: str = "auto") -> str:
    """Pick the strongest isolation that actually works at runtime.

    Each candidate is probe-executed under the flags ``run_sandboxed`` uses
    (cached once per process). ``"auto"`` degrades silently through
    bwrap → unshare → rlimit. An explicit ``"bwrap"``/``"unshare"`` whose
    binary exists but fails its probe raises ``SandboxError`` — an explicit
    choice is an explicit failure, never a silent downgrade. An explicit
    choice that is not installed falls back to ``rlimit``.
    """
    if preferred in {"rlimit", "none"}:
        return preferred
    if preferred in {"bwrap", "unshare"}:
        if _probe_backend(preferred):
            return preferred
        if shutil.which(preferred) is not None:
            raise SandboxError(
                f"sandbox backend {preferred!r} is installed but unavailable at runtime "
                "(probe failed); refusing to silently downgrade"
            )
        _log.debug("sandbox backend %r is not installed; using rlimit", preferred)
        return "rlimit"
    for candidate in ("bwrap", "unshare"):
        if candidate == "unshare" and not sys.platform.startswith("linux"):
            continue
        if _probe_backend(candidate):
            return candidate
    return "rlimit"


def run_sandboxed(
    command: str,
    *,
    cwd: str | os.PathLike[str],
    timeout: float = 120.0,
    env: dict[str, str] | None = None,
    network: bool = False,
    limits: SandboxLimits | None = None,
    backend: str = "auto",
    max_output: int = 1_000_000,
    stdin: str = "",
    allow_degraded: bool = False,
    degraded_mode: str | None = None,
    env_mode: str | None = None,
) -> dict[str, Any]:
    """Run a shell command under the strongest isolation available.

    H-5: when the only working backend is the ``rlimit`` floor (no
    namespace isolation — network reachable, filesystem fully visible)
    the run is REFUSED with :class:`SandboxError` unless
    ``allow_degraded`` is set (explicit opt-in, e.g. env
    ``NM_SANDBOX_ALLOW_DEGRADED=1``) or ``backend`` was explicitly
    ``"rlimit"``/``"none"``. Every degraded run that does proceed is
    logged at warning level, not debug.
    """
    limits = limits or SandboxLimits(**DEFAULT_LIMITS)
    workdir = Path(cwd).expanduser()
    workdir.mkdir(parents=True, exist_ok=True)
    chosen = detect_backend(backend)
    if chosen == "rlimit" and backend not in ("rlimit", "none"):
        # H-5 modes: "refuse" (default) | "opt-in" (refuse unless
        # allow_degraded=True or NM_SANDBOX_ALLOW_DEGRADED=1) | "warn"
        # (run, warning logged on every degraded run). Resolved:
        # run_sandboxed(degraded_mode=) > NM_SANDBOX_DEGRADED_MODE >
        # "refuse".
        _dmode = (degraded_mode or os.environ.get("NM_SANDBOX_DEGRADED_MODE", "")).strip().lower() or "refuse"
        _opted_in = bool(allow_degraded) or os.environ.get(
            "NM_SANDBOX_ALLOW_DEGRADED", "") in {"1", "true", "yes"}
        if _dmode == "refuse" or (_dmode == "opt-in" and not _opted_in):
            raise SandboxError(
                "sandbox degraded to rlimit fallback (no namespace "
                "isolation: network reachable, filesystem fully visible); "
                "refusing EXEC_SHELL/EXEC_CODE — set "
                "NM_SANDBOX_ALLOW_DEGRADED=1, pass allow_degraded=True, "
                "or set degraded_mode='warn' to opt in explicitly")
        _log.warning(
            "sandbox running DEGRADED on rlimit fallback (no namespace "
            "isolation) for command in %s (mode=%s)", workdir, _dmode)

    # H-6: caller env can never override the scrubbed keys, and
    # LD_*/DYLD_*/PYTHON* injection is stripped outright.
    # env_mode: "allowlist" (default — caller env filtered to a small
    # allowlist) | "deny-only" (legacy — caller env passes except the
    # scrubbed/denied keys). Resolved: run_sandboxed(env_mode=) >
    # NM_SANDBOX_ENV_MODE > settings.tools.sandbox_env_mode.
    _SCRUBBED = {"PATH", "HOME", "TMPDIR"}
    _DENY_PREFIXES = ("LD_", "DYLD_", "PYTHON")
    _ALLOWED_ENV = {
        "LANG", "LC_ALL", "TERM", "TZ", "USER", "LOGNAME",
        "http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY",
        "ALL_PROXY", "no_proxy", "NO_PROXY",
    }
    _env_mode = (env_mode or os.environ.get("NM_SANDBOX_ENV_MODE", "")).strip().lower()
    if not _env_mode:
        _env_mode = "allowlist"
    _caller_env: dict[str, str] = {}
    for _k, _v in (env or {}).items():
        if _k in _SCRUBBED or _k.upper().startswith(_DENY_PREFIXES):
            _log.warning("shell: caller env key %r rejected (scrubbed/denied)", _k)
            continue
        if _env_mode == "allowlist" and _k not in _ALLOWED_ENV:
            continue
        _caller_env[_k] = str(_v)
    child_env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": str(workdir),
        "TMPDIR": str(workdir),
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        **_caller_env,
    }
    if not network:
        # Not a guarantee — namespace isolation is — but it removes the ambient
        # proxy configuration so a naive outbound attempt fails fast.
        for key in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            child_env.pop(key, None)
        child_env["no_proxy"] = "*"

    argv: list[str]
    if chosen == "bwrap":
        argv = [
            "bwrap", "--ro-bind", "/usr", "/usr", "--ro-bind", "/bin", "/bin",
            "--ro-bind", "/lib", "/lib", "--symlink", "/usr/lib64", "/lib64",
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
            "--bind", str(workdir), str(workdir), "--chdir", str(workdir),
            *(["--unshare-all"] if not network else ["--unshare-pid"]),
            "--die-with-parent", "/bin/sh", "-c", command,
        ]
    elif chosen == "unshare":
        flags = ["--map-root-user", "--fork", "--pid"]
        if proc_confined("unshare"):
            flags.append("--mount-proc")
        if not network:
            flags.append("--net")
        argv = ["unshare", *flags, "/bin/sh", "-c", f"cd {workdir} && {command}"]
    else:
        argv = ["/bin/sh", "-c", command]

    started = time.perf_counter()
    try:
        process = subprocess.Popen(
            argv,
            cwd=str(workdir),
            env=child_env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace",
            preexec_fn=limits.preexec if os.name == "posix" else None,
        )
    except OSError as exc:
        raise SandboxError(f"could not start sandbox ({chosen}): {exc}") from exc

    # Doc 20 P7: the sandbox child is one of Devon's own spawned
    # processes — registered (fail-open; the record never breaks
    # the run) so the immune police's fenced kill can name it if
    # it ever runs away, and marked exited when it ends.
    proc_row = register_spawned(
        process.pid, label="sandboxed command",
        spawned_by="tools.shell.run_sandboxed",
        argv0=str(argv[0]) if argv else "")

    timed_out = False
    try:
        stdout, stderr = process.communicate(input=stdin, timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_tree(process)
        stdout, stderr = process.communicate()
    mark_spawned_exited(
        proc_row, note="timeout kill by the sandbox" if timed_out else "")

    elapsed = time.perf_counter() - started
    return {
        "exit_code": process.returncode,
        "stdout": (stdout or "")[:max_output],
        "stderr": (stderr or "")[:max_output],
        "truncated": bool(stdout and len(stdout) > max_output) or bool(stderr and len(stderr) > max_output),
        "timed_out": timed_out,
        "seconds": round(elapsed, 3),
        "backend": chosen,
        "network": network,
        # Which of the requested guarantees the backend that actually
        # ran enforces. "network" above is the *request*; under the
        # rlimit fallback network=False blocks nothing (no namespace),
        # and only bwrap confines the filesystem to the workdir.
        # proc_confined names the third guarantee: a fresh /proc
        # hiding host PIDs — true under bwrap and under unshare's
        # proc variant, false on unshare's no-proc variant (the
        # container refuses the proc mount) and on the rlimit floor.
        "network_enforced": chosen in ("bwrap", "unshare"),
        "fs_confined": chosen == "bwrap",
        "proc_confined": proc_confined(chosen),
        "cwd": str(workdir),
    }


def _kill_tree(process: subprocess.Popen) -> None:
    """Kill the whole process group. Killing only the parent orphans children."""
    try:
        os.killpg(os.getpgid(process.pid),
                  getattr(signal, "SIGKILL", signal.SIGTERM))
    except (ProcessLookupError, PermissionError, OSError, AttributeError):  # pragma: no cover
        # AttributeError: no killpg/getpgid/SIGKILL on Windows — fall through
        # to killing just this process.
        try:
            process.kill()
        except OSError:  # noqa: E103 - process already gone
            pass


def register(registry: Any) -> None:
    """Attach the shell tools to a registry."""
    context = registry.context

    @registry.register(
        "shell_run",
        description="Run a shell command in the sandboxed workspace and return its output.",
        capability=Capability.EXEC_SHELL,
    )
    def shell_run(
        command: str,
        *,
        timeout: float = 120.0,
        network: bool = False,
        env: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        if not command or not command.strip():
            raise ToolError("empty command")
        settings = getattr(context, "settings", None) if context is not None else None
        workspace = settings.workspace_dir if settings is not None else "workspace"
        from .filesystem import safe_path

        workdir = safe_path(context, ".")
        limits = SandboxLimits(
            cpu_seconds=int(timeout),
            address_space_mb=2048,
            file_size_mb=256,
        )
        backend = getattr(getattr(settings, "tools", None), "sandbox_backend", "auto") if settings else "auto"
        allow_degraded = bool(getattr(getattr(settings, "tools", None), "sandbox_allow_degraded", False)) if settings else False
        _dmode = getattr(getattr(settings, "tools", None), "sandbox_degraded_mode", None) if settings else None
        _emode = getattr(getattr(settings, "tools", None), "sandbox_env_mode", None) if settings else None
        result = run_sandboxed(
            command,
            cwd=workdir,
            timeout=timeout,
            env=env,
            network=network,
            limits=limits,
            backend=backend,
            allow_degraded=allow_degraded,
            degraded_mode=_dmode,
            env_mode=_emode,
            max_output=getattr(getattr(settings, "tools", None), "shell_max_output", 1_000_000) if settings else 1_000_000,
        )
        return result

    @registry.register(
        "python_run",
        description="Execute a Python snippet in the sandbox and return stdout/stderr.",
        capability=Capability.EXEC_CODE,
    )
    def python_run(code: str, *, timeout: float = 60.0) -> dict[str, Any]:
        from .filesystem import safe_path

        workdir = safe_path(context, ".")
        snippet = workdir / f"_snippet_{os.getpid()}_{int(time.time()*1000)}.py"
        snippet.write_text(code, encoding="utf-8")
        try:
            _settings = getattr(context, "settings", None) if context is not None else None
            _allow = bool(getattr(getattr(_settings, "tools", None), "sandbox_allow_degraded", False)) if _settings else False
            return run_sandboxed(
                f"{sys.executable} {snippet.name}",
                cwd=workdir,
                timeout=timeout,
                limits=SandboxLimits(cpu_seconds=int(timeout)),
                allow_degraded=_allow,
            )
        finally:
            snippet.unlink(missing_ok=True)
