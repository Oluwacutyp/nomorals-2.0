"""Own processes — Devon's record of the processes SHE spawned,
and the fenced kill the immune police arrest through (doc 20 P7).

SCOPE LAW (the whole point of this module): the police may
terminate ONLY a process Devon herself spawned and registered
here, identified by her own records. A pid that merely exists on
the host — an externally-run GoldenSwing, a bridge she adopted but
did not spawn, the owner's own work, anything — is outside the
fence and is
refused IN WORDS, untouched. Host-population signals never select
a target (the baseline monitor's standing refusal); a target is
named by registry identity only.

IDENTITY = pid + start token. A pid alone proves nothing: pids
are recycled. At registration the process's start token is read
from the OS (Linux: ``/proc/<pid>/stat`` starttime; Windows: the
creation FILETIME via ``GetProcessTimes``) and stored on the row.
At kill time the token is re-read and must match exactly — a
mismatch means the pid now belongs to a different process than
the one Devon spawned, and the kill refuses. Where no token can
be read (a platform that does not expose one, a process that
vanished mid-look), the identity is UNVERIFIABLE and the kill
refuses: an unprovable identity is not an identity.

The kill itself is confirm-or-report: SIGTERM first (the process
group when the recorded pid leads its own group — sandboxed
children are spawned in their own session; otherwise the single
pid, never Devon's own group), a bounded grace, SIGKILL
escalation, and a liveness re-check. A kill that cannot be
confirmed raises instead of claiming success — the police receipt
machinery turns the raise into a failed effect, in words.

ADOPTED SUPERVISION (wave 15): a system Devon launches herself
(e.g. GoldenSwing in supervised mode) IS an own process — spawned
through the registry, fenced by the same identity, and supervised
by :class:`SupervisedProcess` (restart with exponential backoff, a
circuit-breaker after repeated failures in a window, health/status,
and an unlimited owner force/reset override).  The same system run
externally stays outside the fence: observed, never killed, never
restarted by Devon.  Supervision is reliability/owner-sovereignty
machinery only — no content or moral filtering of what the child
does, and the owner override is never capped.

Persistence mirrors the grant registry: one path-backed JSON
store (atomic tmp + fsync + ``os.replace``), one row per spawned
process plus an event journal. Rows for ended processes are
pruned on save (newest 300 kept); running rows are never pruned.

Layer: core (L1), stdlib-only process inspection in the
``social/bridge_process.py`` idiom (total functions, never raise
on a look) — duplicated rather than imported because that module
sits in a higher layer.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .failures import record_failure
from .ids import new_short_id
from .limits import env_limit, tail
from .logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "OwnProcessRefusal",
    "OwnProcessRegistry",
    "SupervisedProcess",
    "SupervisionPolicy",
    "default_own_process_registry",
    "default_processes_path",
    "mark_spawned_exited",
    "police_kill_fn",
    "process_start_token",
    "register_spawned",
    "reset_shared_process_registries",
    "shared_process_registry",
]

_FORMAT = "core.own_processes.v1"
#: Defaults 0 = unlimited; env knobs (read at call time) set finite
#: caps: NM_CORE_OWN_PROCESSES_MAX_EVENTS /
#: NM_CORE_OWN_PROCESSES_MAX_ENDED_ROWS.
_MAX_EVENTS = 0
_MAX_ENDED_ROWS = 0
_TERM_GRACE_S = 2.0
_KILL_GRACE_S = 2.0

_IS_WINDOWS = sys.platform.startswith("win")
_IS_LINUX = sys.platform.startswith("linux")


class OwnProcessRefusal(Exception):
    """The fenced kill refused — the message says why, in words."""


# ── OS process identity (total: failures answer None) ────────────


def process_start_token(pid: int) -> str | None:
    """The process's start token, or None when it cannot be read
    (process gone, platform without one, permission). Two reads of
    the same live process always agree; a recycled pid never
    matches the original's token."""
    try:
        pid = int(pid)
        if _IS_LINUX:
            stat = Path(f"/proc/{pid}/stat").read_text(
                encoding="utf-8", errors="replace")
            # Fields after the comm: index 0 is state (field 3);
            # starttime is field 22 → index 19 of the remainder.
            fields = stat.rsplit(")", 1)[-1].split()
            return str(int(fields[19]))
        if _IS_WINDOWS:
            return _win_start_token(pid)
    except Exception:  # noqa: BLE001 - no evidence, never a crash
        return None
    return None


def _win_start_token(pid: int) -> str | None:
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED
    if not handle:
        return None
    try:
        creation = wintypes.FILETIME()
        exit_t = wintypes.FILETIME()
        kernel_t = wintypes.FILETIME()
        user_t = wintypes.FILETIME()
        if not kernel32.GetProcessTimes(
                handle, ctypes.byref(creation), ctypes.byref(exit_t),
                ctypes.byref(kernel_t), ctypes.byref(user_t)):
            return None
        return str((creation.dwHighDateTime << 32)
                   | creation.dwLowDateTime)
    finally:
        kernel32.CloseHandle(handle)


def pid_alive(pid: int) -> bool:
    """Liveness in the bridge idiom: a zombie is dead (it holds
    nothing and can do nothing; its parent just hasn't reaped it)."""
    try:
        pid = int(pid)
        if _IS_WINDOWS:
            return _win_pid_alive(pid)
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # exists; another owner's process is alive
    except Exception:  # noqa: BLE001
        return False
    if _IS_LINUX:
        try:
            stat = Path(f"/proc/{pid}/stat").read_text(
                encoding="utf-8", errors="replace")
            state = stat.rsplit(")", 1)[-1].split()[0]
            if state in ("Z", "X", "x"):
                return False
        except Exception:  # noqa: BLE001 - the kill() verdict stands
            pass
    return True


def _win_pid_alive(pid: int) -> bool:
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return False
    kernel32.CloseHandle(handle)
    return True


def _terminate(pid: int, *, hard: bool) -> str:
    """Signal one process (its group when it leads its own).
    Returns the verb used. Windows has one verb for both."""
    if _IS_WINDOWS:
        _win_terminate(pid)
        return "TerminateProcess"
    import signal

    sig = signal.SIGKILL if hard else signal.SIGTERM
    try:
        if os.getpgid(pid) == pid:
            os.killpg(pid, sig)
            return f"{sig.name} (process group)"
    except (ProcessLookupError, PermissionError):
        pass
    os.kill(pid, sig)
    return sig.name


def _win_terminate(pid: int) -> None:
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.OpenProcess(0x0001 | 0x1000, False, pid)  # TERMINATE
    if not handle:
        raise OwnProcessRefusal(
            f"could not open process {pid} to terminate it")
    try:
        if not kernel32.TerminateProcess(handle, 1):
            raise OwnProcessRefusal(
                f"TerminateProcess failed for process {pid}")
    finally:
        kernel32.CloseHandle(handle)


def _wait_dead(pid: int, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not pid_alive(pid):
            return True
        time.sleep(0.05)
    return not pid_alive(pid)


# ── the registry ─────────────────────────────────────────────────


class OwnProcessRegistry:
    """Durable record of the processes Devon spawned, by proc id."""

    def __init__(self, path: Any = None) -> None:
        self.path: Path | None = Path(path) if path is not None else None
        self._lock = threading.RLock()
        self._processes: dict[str, dict[str, Any]] = {}
        self._events: list[dict[str, Any]] = []
        if self.path is not None:
            self._load()

    # ── persistence ──

    def _load(self) -> None:
        assert self.path is not None
        if not self.path.exists():
            return
        with open(self.path, encoding="utf-8") as fh:
            payload = json.load(fh)
        self._processes = {
            str(pid_): dict(row)
            for pid_, row in (payload.get("processes") or {}).items()
        }
        self._events = [dict(e) for e in payload.get("events") or []]

    def save(self) -> None:
        if self.path is None:
            return
        with self._lock:
            rows = self._processes
            max_ended = env_limit(
                "NM_CORE_OWN_PROCESSES_MAX_ENDED_ROWS", _MAX_ENDED_ROWS)
            if max_ended > 0 and len(rows) > max_ended + 50:
                running = {k: v for k, v in rows.items()
                           if v.get("state") == "running"}
                ended = sorted(
                    (v for v in rows.values()
                     if v.get("state") != "running"),
                    key=lambda v: float(v.get("ended_at")
                                        or v.get("spawned_at") or 0))
                kept = {v["proc_id"]: v
                        for v in tail(ended, max_ended)}
                self._processes = {**kept, **running}
            payload = {
                "format": _FORMAT,
                "saved_ts": time.time(),
                "processes": self._processes,
                "events": tail(
                    self._events,
                    env_limit("NM_CORE_OWN_PROCESSES_MAX_EVENTS",
                              _MAX_EVENTS)),
            }
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.parent.mkdir(parents=True, exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2, sort_keys=True)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)

    # ── registration ──

    def register(self, pid: int, *, label: str = "",
                 spawned_by: str = "", argv0: str = "") -> dict[str, Any]:
        """Record one just-spawned process, capturing its start
        token NOW (the fencing evidence the kill will re-check)."""
        pid = int(pid)
        token = process_start_token(pid)
        row = {
            "proc_id": new_short_id("proc_"),
            "pid": pid,
            "start_token": token,
            "label": str(label or ""),
            "spawned_by": str(spawned_by or ""),
            "argv0": str(argv0 or ""),
            "spawned_at": round(time.time(), 3),
            "state": "running",
            "ended_at": None,
            "end_note": "",
            "killed_by": "",
        }
        with self._lock:
            self._processes[row["proc_id"]] = row
            self._events.append({
                "ts": time.time(), "kind": "spawned",
                "proc_id": row["proc_id"], "pid": pid,
                "actor": row["spawned_by"],
                "detail": (f"{row['label'] or 'process'} "
                           f"({row['argv0'] or '?'}) spawned"),
            })
            self.save()
        return dict(row)

    def spawn(self, argv: list, *, label: str = "", spawned_by: str = "",
              **popen_kwargs: Any) -> tuple[subprocess.Popen, dict[str, Any]]:
        """Spawn a child AND register it — the one-call seam for
        work Devon starts and may later need to arrest. The child
        leads its own session by default (group-killable without
        ever touching Devon's own group)."""
        popen_kwargs.setdefault("start_new_session", True)
        proc = subprocess.Popen(argv, **popen_kwargs)
        row = self.register(proc.pid, label=label,
                            spawned_by=spawned_by,
                            argv0=str(argv[0]) if argv else "")
        return proc, row

    def mark_exited(self, proc_id: str, note: str = "") -> bool:
        """Record that a registered process ended on its own (the
        spawn seams call this when their child completes)."""
        with self._lock:
            row = self._processes.get(str(proc_id))
            if row is None or row.get("state") != "running":
                return False
            row["state"] = "exited"
            row["ended_at"] = round(time.time(), 3)
            row["end_note"] = str(note or "")
            self.save()
            return True

    # ── reads ──

    def get(self, proc_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._processes.get(str(proc_id))
            return dict(row) if row is not None else None

    def all(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._processes.values()]

    def events(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(e) for e in self._events]

    def resolve(self, target: str) -> dict[str, Any] | None:
        """A registry row by proc id, or — for a bare numeric
        target — the newest RUNNING row carrying that pid. A pid
        with no row resolves to None: outside the fence."""
        target = str(target or "")
        with self._lock:
            row = self._processes.get(target)
            if row is not None:
                return dict(row)
            if target.isdigit():
                pid = int(target)
                candidates = [r for r in self._processes.values()
                              if r.get("pid") == pid
                              and r.get("state") == "running"]
                if candidates:
                    return dict(max(
                        candidates,
                        key=lambda r: float(r.get("spawned_at") or 0)))
            return None

    # ── the fenced kill ──

    def kill(self, target: str, *, actor: str = "") -> dict[str, Any]:
        """Terminate a registered own process, fenced by identity.

        Every refusal raises :class:`OwnProcessRefusal` with the
        reason in words and touches NOTHING: unknown target,
        already-ended record, unverifiable identity, recycled pid.
        A kill that is signalled but cannot be confirmed also
        raises — success is claimed only for a confirmed death.
        """
        with self._lock:
            resolved = self.resolve(target)
            if resolved is None:
                raise OwnProcessRefusal(
                    f"no record of process {target!r} — the police "
                    "kill is fenced to processes Devon herself "
                    "spawned and registered; nothing was touched")
            proc_id = resolved["proc_id"]
            # Mutate the STORED row (resolve hands back a copy):
            # the state flips below are the record, not a draft.
            row = self._processes[proc_id]
            pid = int(row["pid"])
            if row.get("state") != "running":
                raise OwnProcessRefusal(
                    f"process {proc_id} is already recorded "
                    f"{row.get('state')} — no kill performed")
            if not pid_alive(pid):
                row["state"] = "exited"
                row["ended_at"] = round(time.time(), 3)
                row["end_note"] = "found already exited at kill time"
                self.save()
                raise OwnProcessRefusal(
                    f"process {proc_id} (pid {pid}) had already "
                    "exited before the kill — no kill performed")
            registered_token = row.get("start_token")
            if not registered_token:
                raise OwnProcessRefusal(
                    f"process {proc_id} (pid {pid}) has no start "
                    "token on record — its identity is unverifiable "
                    "on this platform, and the kill never acts on a "
                    "bare pid; nothing was touched")
            current_token = process_start_token(pid)
            if current_token is None:
                raise OwnProcessRefusal(
                    f"process {proc_id} (pid {pid}): the start "
                    "token cannot be re-read, so its identity is "
                    "unverifiable now; nothing was touched")
            if str(current_token) != str(registered_token):
                raise OwnProcessRefusal(
                    f"pid {pid} has been recycled — its current "
                    "start token does not match the registered "
                    f"process {proc_id}; refusing to kill a "
                    "process Devon did not spawn")
            verb = _terminate(pid, hard=False)
            if not _wait_dead(pid, _TERM_GRACE_S):
                verb = _terminate(pid, hard=True)
                if not _wait_dead(pid, _KILL_GRACE_S):
                    raise OwnProcessRefusal(
                        f"process {proc_id} (pid {pid}) was "
                        "signalled but is still alive — the kill "
                        "is NOT confirmed and is not claimed")
            row["state"] = "killed"
            row["ended_at"] = round(time.time(), 3)
            row["end_note"] = f"terminated via {verb}"
            row["killed_by"] = str(actor or "")
            self._events.append({
                "ts": time.time(), "kind": "killed",
                "proc_id": proc_id, "pid": pid,
                "actor": str(actor or ""),
                "detail": (f"{row.get('label') or 'process'} "
                           f"terminated via {verb}"),
            })
            self.save()
            return {
                "killed": True,
                "proc_id": proc_id,
                "pid": pid,
                "label": row.get("label") or "",
                "signal": verb,
            }


# ── shared instance (one per path, the wiring pattern) ───────────

_SHARED: dict[str, OwnProcessRegistry] = {}
_SHARED_LOCK = threading.Lock()


def default_processes_path() -> Path:
    """``<home>/data/own-processes.json`` — home is ``$NM_HOME``
    when set, else ``~/.nomorals``."""
    home = os.environ.get("NM_HOME", "").strip()
    base = Path(home) if home else Path.home() / ".nomorals"
    return base / "data" / "own-processes.json"


def shared_process_registry(path: Any = None) -> OwnProcessRegistry:
    resolved = Path(path) if path is not None else default_processes_path()
    key = str(resolved)
    with _SHARED_LOCK:
        registry = _SHARED.get(key)
        if registry is None:
            try:
                registry = OwnProcessRegistry(resolved)
            except Exception as exc:  # noqa: BLE001 - degrade, loudly
                record_failure("own_processes.shared_load", exc)
                registry = OwnProcessRegistry()
            _SHARED[key] = registry
        return registry


def default_own_process_registry() -> OwnProcessRegistry:
    return shared_process_registry()


def reset_shared_process_registries() -> None:
    """Drop all shared registries (tests / restart simulation)."""
    with _SHARED_LOCK:
        _SHARED.clear()


# ── spawn-seam helpers (fail-open: recording never breaks a run) ──


def register_spawned(pid: int, *, label: str = "", spawned_by: str = "",
                     argv0: str = "") -> dict[str, Any] | None:
    """Register a just-spawned process on the default registry.
    Returns the row, or None when recording failed — the spawn
    itself is never failed by its record."""
    try:
        return default_own_process_registry().register(
            pid, label=label, spawned_by=spawned_by, argv0=argv0)
    except Exception as exc:  # noqa: BLE001 - fail-open by design
        record_failure("own_processes.register_spawned", exc)
        return None


def mark_spawned_exited(row: dict[str, Any] | None, note: str = "") -> None:
    """Mark a row from :func:`register_spawned` as ended."""
    if not row:
        return
    try:
        default_own_process_registry().mark_exited(
            str(row.get("proc_id") or ""), note=note)
    except Exception as exc:  # noqa: BLE001 - fail-open by design
        record_failure("own_processes.mark_spawned_exited", exc)


def police_kill_fn(registry: OwnProcessRegistry | None = None
                   ) -> Callable[[str], Any]:
    """The police's ``kill_fn``: the fenced own-process kill. The
    registry resolves at call time — building the closure cannot
    fail, so a surface can wire it unconditionally."""

    def _kill(process_id: str) -> dict[str, Any]:
        reg = registry or default_own_process_registry()
        return reg.kill(str(process_id), actor="immune.police")

    return _kill


# ── adopted supervision: launch / restart / circuit-break ────────


@dataclass
class SupervisionPolicy:
    """Restart discipline for one adopted own process.

    ``max_failures`` failures inside ``window_s`` opens the circuit
    (0 = never opens: unlimited restarts).  Backoff doubles from
    ``backoff_base_s`` to ``backoff_max_s``.  A run lasting at
    least ``stable_after_s`` resets the failure count — a long
    healthy run that finally crashes is a first failure, not the
    Nth.  None of this caps the owner: force/reset always work.
    """

    max_failures: int = 5
    window_s: float = 600.0
    backoff_base_s: float = 2.0
    backoff_max_s: float = 300.0
    stable_after_s: float = 120.0

    def backoff_for(self, failure_count: int) -> float:
        n = max(1, int(failure_count))
        return min(float(self.backoff_max_s),
                   float(self.backoff_base_s) * (2.0 ** (n - 1)))


class SupervisedProcess:
    """Supervise one process Devon spawns and owns.

    The deterministic core is :meth:`tick` (call it on any cadence;
    tests drive it with a fake clock + fake process).  An optional
    daemon monitor thread ticks for real deployments.  Spawning
    goes through the own-process registry by default, so the child
    is registered at birth and the fenced kill can arrest it; an
    injected ``spawn_fn(argv) -> proc`` (or ``(proc, row)``) is the
    test seam — no real process, network, or credentials needed.

    ``on_event(event_dict)`` receives started / exited /
    restart_scheduled / circuit_open / circuit_reset / stopped /
    owner_override events; a raising callback never breaks
    supervision.  Exit of a wanted process (any code — a daemon
    that exits cleanly unasked is still down) schedules a restart
    with backoff until the circuit opens; the owner can force a
    start or reset the circuit at any time, without limit.

    Hang detection (wedged but alive): ``wedged_after_s`` > 0 arms
    it.  The last sign of life is the newest of the heartbeat
    file's mtime (``heartbeat_file``), ``heartbeat_fn()`` when one
    is given, a manual :meth:`beat`, and the spawn time — a process
    that never beats is judged from its start.  A running process
    older than ``wedged_after_s`` past its last beat is killed
    through the SAME fenced path as :meth:`stop` (it is an owned
    process) and the loss runs the exact exit flow: failure counted,
    restart with backoff, circuit after N failures in the window.
    The event kind is ``wedged`` (not ``exited``) so the banner
    names the hang distinctly.  ``wedged_after_s`` 0 (the default
    here) means no hang detection; the GoldenSwing supervisor
    passes its configured threshold in.
    """

    def __init__(self, argv: list, *, label: str = "",
                 spawned_by: str = "supervisor",
                 policy: SupervisionPolicy | None = None,
                 registry: OwnProcessRegistry | None = None,
                 spawn_fn: Callable | None = None,
                 clock: Callable[[], float] | None = None,
                 on_event: Callable | None = None,
                 popen_kwargs: dict | None = None,
                 heartbeat_fn: Callable[[], float | None] | None = None,
                 heartbeat_file: Any = None,
                 wedged_after_s: float = 0.0) -> None:
        self.argv = [str(a) for a in (argv or [])]
        self.label = str(label or (self.argv[0] if self.argv else ""))
        self.spawned_by = str(spawned_by or "supervisor")
        self.policy = policy or SupervisionPolicy()
        self._registry = registry
        self._spawn_fn = spawn_fn
        self._clock = clock or time.time
        self._on_event = on_event
        self._popen_kwargs = dict(popen_kwargs or {})
        self._heartbeat_fn = heartbeat_fn
        self._heartbeat_file = (Path(heartbeat_file)
                                if heartbeat_file else None)
        self.wedged_after_s = float(wedged_after_s or 0.0)
        self._manual_beat: float | None = None
        self._wedged_since: float | None = None
        self._lock = threading.RLock()
        self._proc: Any = None
        self._row: dict[str, Any] | None = None
        self._desired = False
        self._state = "stopped"  # stopped|running|backoff|circuit_open
        self._started_at: float | None = None
        self._failures: list[float] = []
        self._restarts = 0
        self._starts = 0
        self._last_exit: dict[str, Any] | None = None
        self._next_restart_at: float | None = None
        self._circuit_opened_at: float | None = None
        self._overrides: list[dict[str, Any]] = []
        self._monitor: threading.Thread | None = None
        self._monitor_stop = threading.Event()

    # -- internals ------------------------------------------------

    def _now(self) -> float:
        return float(self._clock())

    def _emit(self, kind: str, **extra: Any) -> None:
        if self._on_event is None:
            return
        try:
            self._on_event({"kind": kind, "label": self.label,
                            "ts": self._now(), **extra})
        except Exception as exc:  # noqa: BLE001 - never break supervision
            record_failure("own_processes.supervisor_on_event", exc)

    def _spawn(self) -> None:
        if not self.argv:
            raise OwnProcessRefusal(
                f"{self.label or 'supervised process'}: no command "
                "configured — nothing to launch")
        if self._spawn_fn is not None:
            out = self._spawn_fn(list(self.argv))
            if isinstance(out, tuple):
                self._proc, self._row = out[0], (out[1] if len(out) > 1
                                                 else None)
            else:
                self._proc, self._row = out, None
        else:
            registry = self._registry or default_own_process_registry()
            self._proc, self._row = registry.spawn(
                list(self.argv), label=self.label,
                spawned_by=self.spawned_by, **self._popen_kwargs)
        self._started_at = self._now()
        self._starts += 1
        if self._starts > 1:
            self._restarts += 1
        self._state = "running"
        self._next_restart_at = None
        self._manual_beat = None
        self._wedged_since = None
        self._emit("started", pid=getattr(self._proc, "pid", None),
                   proc_id=(self._row or {}).get("proc_id"),
                   starts=self._starts, restarts=self._restarts)

    def _prune_failures(self, now: float) -> None:
        if self.policy.window_s > 0:
            cutoff = now - float(self.policy.window_s)
            self._failures = [t for t in self._failures if t >= cutoff]

    # -- heartbeat / hang detection -----------------------------------

    def beat(self, ts: float | None = None) -> None:
        """Record a sign of life now (or at ``ts``).

        The seam a watcher uses to feed activity it observed
        elsewhere (a fresh bundle, a fresh log line) into the
        supervised process's hang check."""
        with self._lock:
            self._manual_beat = float(ts if ts is not None
                                      else self._now())

    def _last_beat(self, now: float) -> tuple[float | None, str]:
        """Newest sign of life + which source supplied it.

        Sources, newest wins: heartbeat file mtime, heartbeat_fn,
        manual beat, spawn time.  A beat source that errors (a
        callback raising, a file that vanished) is ignored, never
        fatal — the spawn time underneath still bounds the age."""
        candidates: list[tuple[float, str]] = []
        if self._started_at is not None:
            candidates.append((float(self._started_at), "start"))
        if self._manual_beat is not None:
            candidates.append((float(self._manual_beat), "manual"))
        if self._heartbeat_fn is not None:
            try:
                value = self._heartbeat_fn()
            except Exception:  # noqa: BLE001 - a dead probe is not a hang
                value = None
            if value is not None:
                try:
                    candidates.append((float(value), "function"))
                except (TypeError, ValueError):
                    pass
        if self._heartbeat_file is not None:
            try:
                mtime = self._heartbeat_file.stat().st_mtime
            except OSError:
                mtime = None
            if mtime is not None:
                candidates.append((float(mtime), "file"))
        if not candidates:
            return None, "none"
        best = max(candidates, key=lambda c: c[0])
        return best[0], best[1]

    def _wedged(self, now: float) -> dict[str, Any] | None:
        """Hang verdict for a running process, or None.

        Armed only when ``wedged_after_s`` > 0.  The age is measured
        from the newest sign of life; a process that never beats is
        measured from its start, so silence from birth is still
        noticed once the threshold passes."""
        if self.wedged_after_s <= 0:
            return None
        last_beat, source = self._last_beat(now)
        if last_beat is None:
            return None
        age = now - last_beat
        if age <= float(self.wedged_after_s):
            return None
        return {"last_beat": last_beat, "heartbeat_age_s": round(age, 3),
                "heartbeat_source": source,
                "wedged_after_s": float(self.wedged_after_s)}

    def _kill_owned(self, proc: Any, row: dict[str, Any] | None,
                    *, by: str = "") -> dict[str, Any] | None:
        """Terminate an owned child through the fenced registry kill
        when registered (identity re-verified), else the process
        handle Devon spawned.  Shared by :meth:`stop` and the hang
        path — both act only on a process Devon owns.  Returns the
        kill record, or None when the child was already dead."""
        if proc is None or proc.poll() is not None:
            return None
        proc_id = (row or {}).get("proc_id")
        registry = self._registry
        if proc_id and registry is not None:
            return registry.kill(str(proc_id), actor=str(by or "supervisor"))
        if proc_id and self._spawn_fn is None:
            return default_own_process_registry().kill(
                str(proc_id), actor=str(by or "supervisor"))
        terminate = getattr(proc, "terminate", None)
        if callable(terminate):
            terminate()
        return {"killed": True, "pid": getattr(proc, "pid", None),
                "via": "process handle"}

    def _handle_loss(self, now: float, *, exit_code: Any,
                     ran_for_s: float, kind: str,
                     extra: dict[str, Any] | None = None) -> None:
        """The shared loss flow for an exit AND a wedge.

        A long healthy run resets the failure count first (a crash
        after stability is a first failure, not the Nth); the loss
        is recorded, the registry row marked, the event emitted, and
        — when the process is still wanted — the failure counted
        toward the circuit, else a restart scheduled with backoff.
        ``kind`` is ``exited`` or ``wedged``; the rest of the flow
        is identical, so a hang engages the exact restart /
        circuit-breaker path an exit does."""
        if ran_for_s >= float(self.policy.stable_after_s):
            self._failures = []
        self._last_exit = {
            "ts": now, "exit_code": exit_code,
            "pid": getattr(self._proc, "pid", None),
            "ran_for_s": round(ran_for_s, 3)}
        if self._row and self._row.get("proc_id"):
            registry = self._registry or (
                default_own_process_registry()
                if self._spawn_fn is None else None)
            if registry is not None:
                note = (f"exit {exit_code}" if kind == "exited"
                        else "wedged — killed, unresponsive")
                registry.mark_exited(str(self._row["proc_id"]), note=note)
        self._proc = None
        self._emit(kind, **self._last_exit, **(extra or {}))
        if not self._desired:
            self._state = "stopped"
            return
        self._failures.append(now)
        self._prune_failures(now)
        if self.policy.max_failures > 0 and len(
                self._failures) >= int(self.policy.max_failures):
            self._state = "circuit_open"
            self._circuit_opened_at = now
            self._next_restart_at = None
            self._emit("circuit_open",
                       failures=len(self._failures),
                       **self._last_exit)
        else:
            delay = self.policy.backoff_for(len(self._failures))
            self._state = "backoff"
            self._next_restart_at = now + delay
            self._emit("restart_scheduled",
                       failures=len(self._failures),
                       delay_s=delay,
                       next_restart_at=self._next_restart_at,
                       **self._last_exit)

    # -- control ----------------------------------------------------

    def start(self, *, force: bool = False, by: str = "") -> dict[str, Any]:
        """Launch (or, with ``force``, owner-override launch past an
        open circuit / backoff — unlimited, recorded)."""
        with self._lock:
            if self._state == "running" and self._proc is not None \
                    and self._proc.poll() is None:
                return {**self.status(), "already_running": True}
            if self._state == "backoff" and not force:
                return {**self.status(), "started": False,
                        "reason": ("restart already scheduled with "
                                   "backoff; owner force starts now")}
            if self._state == "circuit_open" and not force:
                return {**self.status(), "started": False,
                        "reason": ("circuit is open after repeated "
                                   "failures; owner force/reset "
                                   "reopens it at any time")}
            if force:
                self._overrides.append(
                    {"ts": self._now(), "by": str(by or "owner"),
                     "action": "force_start",
                     "from_state": self._state})
                self._failures = []
                self._circuit_opened_at = None
                self._emit("owner_override", action="force_start",
                           by=str(by or "owner"))
            self._desired = True
            self._spawn()
            return {**self.status(), "started": True}

    def stop(self, *, by: str = "") -> dict[str, Any]:
        """Stop wanting it running and terminate the owned child
        through the fenced registry kill when registered (identity
        re-verified), else the process handle Devon spawned."""
        with self._lock:
            self._desired = False
            self._next_restart_at = None
            proc, row = self._proc, self._row
            self._proc = None
            self._state = "stopped"
            killed: dict[str, Any] | None = None
            if proc is not None and proc.poll() is None:
                killed = self._kill_owned(proc, row, by=by)
            elif row and (row or {}).get("proc_id"):
                registry = self._registry or (
                    default_own_process_registry()
                    if self._spawn_fn is None else None)
                if registry is not None:
                    registry.mark_exited(str(row["proc_id"]),
                                         note="supervisor stop")
            self._emit("stopped", by=str(by or ""))
            return {**self.status(), "stopped": True, "kill": killed}

    def reset_circuit(self, *, by: str = "") -> dict[str, Any]:
        """Owner reset: clear failures + circuit, unlimited."""
        with self._lock:
            self._overrides.append(
                {"ts": self._now(), "by": str(by or "owner"),
                 "action": "reset_circuit", "from_state": self._state})
            self._failures = []
            self._circuit_opened_at = None
            if self._state == "circuit_open":
                self._state = "stopped"
                self._next_restart_at = None
            self._emit("circuit_reset", by=str(by or "owner"))
            return self.status()

    # -- supervision tick --------------------------------------------

    def tick(self) -> dict[str, Any]:
        """One supervision step: notice exits, notice hangs, fire due
        restarts."""
        with self._lock:
            now = self._now()
            if self._state == "running" and self._proc is not None:
                code = self._proc.poll()
                if code is not None:
                    ran_for = (now - self._started_at
                               if self._started_at is not None else 0.0)
                    self._handle_loss(now, exit_code=code,
                                      ran_for_s=ran_for, kind="exited")
                    return self.status()
                # Alive — hang check: a wedged process is a loss
                # with kind "wedged", killed first through the
                # fenced owned-kill, then the exact exit flow.
                wedged = self._wedged(now)
                if wedged is not None:
                    ran_for = (now - self._started_at
                               if self._started_at is not None else 0.0)
                    self._wedged_since = now
                    killed = self._kill_owned(
                        self._proc, self._row, by="hang-watchdog")
                    self._handle_loss(
                        now, exit_code=None, ran_for_s=ran_for,
                        kind="wedged",
                        extra={**wedged,
                               "killed": bool(killed and killed.get(
                                   "killed"))})
                    return self.status()
            if self._state == "backoff" and self._desired \
                    and self._next_restart_at is not None \
                    and now >= self._next_restart_at:
                self._spawn()
            return self.status()

    def start_monitor(self, interval_s: float = 2.0) -> threading.Thread:
        """Daemon thread ticking supervision (real deployments)."""
        with self._lock:
            if self._monitor is not None and self._monitor.is_alive():
                return self._monitor
            self._monitor_stop.clear()

            def _loop() -> None:
                while not self._monitor_stop.wait(
                        max(0.05, float(interval_s))):
                    try:
                        self.tick()
                    except Exception as exc:  # noqa: BLE001
                        record_failure(
                            "own_processes.supervisor_tick", exc)

            self._monitor = threading.Thread(
                target=_loop, name=f"supervise-{self.label}",
                daemon=True)
            self._monitor.start()
            return self._monitor

    def stop_monitor(self) -> None:
        self._monitor_stop.set()

    # -- health -------------------------------------------------------

    def status(self) -> dict[str, Any]:
        now = self._now()
        self._prune_failures(now)
        running = bool(self._state == "running" and self._proc
                       is not None and self._proc.poll() is None)
        last_beat, beat_source = self._last_beat(now)
        return {
            "label": self.label,
            "argv": list(self.argv),
            "state": self._state,
            "desired_running": self._desired,
            "running": running,
            "healthy": running,
            "pid": getattr(self._proc, "pid", None) if running else None,
            "proc_id": (self._row or {}).get("proc_id"),
            "owned": True,
            "starts": self._starts,
            "restarts": self._restarts,
            "failures_in_window": len(self._failures),
            "circuit_open": self._state == "circuit_open",
            "circuit_opened_at": self._circuit_opened_at,
            "next_restart_at": self._next_restart_at,
            "started_at": self._started_at,
            "uptime_s": (round(now - self._started_at, 3)
                         if running and self._started_at else None),
            "last_exit": dict(self._last_exit) if self._last_exit else None,
            "heartbeat": {
                "last_beat": last_beat,
                "age_s": (round(now - last_beat, 3)
                          if last_beat is not None else None),
                "source": beat_source,
                "wedged_after_s": float(self.wedged_after_s),
                "detection": "on" if self.wedged_after_s > 0 else "off",
                "wedged": self._wedged_since is not None
                          and self._state in ("backoff", "circuit_open"),
                "wedged_since": self._wedged_since,
            },
            "owner_overrides": list(self._overrides),
            "policy": {
                "max_failures": self.policy.max_failures,
                "window_s": self.policy.window_s,
                "backoff_base_s": self.policy.backoff_base_s,
                "backoff_max_s": self.policy.backoff_max_s,
                "stable_after_s": self.policy.stable_after_s,
            },
        }
