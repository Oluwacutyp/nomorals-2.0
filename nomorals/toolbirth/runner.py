"""Tool-birth sandbox runner: run candidate code, believe nothing.

A candidate is Python source defining ``run(payload)`` returning a
JSON-able value. It runs in a fresh ``python -I`` subprocess with a
temporary working directory, a scrubbed environment (no inherited
secrets, ever), an owner-set timeout and an owner-set output cap.
Payload goes in as JSON on stdin; exactly one JSON envelope comes
back on stdout. Candidate prints are discarded, candidate stderr is
counted but never echoed, and exception text is never returned --
it can carry payload secrets. Failures are named, never dressed
up: ``timeout``, ``crash`` or ``bad_output``.

No category whitelist and no content judgement: any source the
owner directs may run. The controls here are owner sovereignty,
anti-hijack and reliability only. Defaults are sizing, not limits;
the owner may raise timeout and caps freely.

Honest boundary: this is process isolation (separate interpreter,
temp cwd, scrubbed env, timeout, caps, process-group kill), not an
OS-level jail -- there is no seccomp/container confinement, so
candidate code can still reach the filesystem and network by
absolute path. A sandbox pass is therefore labelled unverified;
it is never live proof.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any

RUNNER_FAILURES = ("timeout", "crash", "bad_output")
DEFAULT_TIMEOUT_S = 5.0
DEFAULT_MAX_OUTPUT_BYTES = 1_048_576
_STDERR_FLOOR_BYTES = 65_536
_MESSAGES = {
    "timeout": "candidate exceeded the owner-set timeout",
    "crash": "candidate crashed or defined no callable run(payload)",
    "bad_output": "candidate output was not one JSON-able result "
                  "within the owner-set output cap",
}

# The harness runs under `python -I` in a temp cwd, so it cannot
# import this package; its JSON check deliberately mirrors
# canonical_json below. It consumes all of stdin itself, so the
# candidate reads EOF, and it discards candidate prints so they
# can neither corrupt the envelope nor leak into receipts.
_HARNESS = r"""
import contextlib
import io
import json
import math
import sys


class _Sink(io.TextIOBase):
    def write(self, text):
        return len(text)

    def writable(self):
        return True


def _valid(value, seen):
    if value is None or isinstance(value, (str, bool, int)):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, (list, tuple)):
        if id(value) in seen:
            return False
        seen.add(id(value))
        ok = all(_valid(item, seen) for item in value)
        seen.discard(id(value))
        return ok
    if isinstance(value, dict):
        if id(value) in seen:
            return False
        if any(not isinstance(key, str) for key in value):
            return False
        seen.add(id(value))
        ok = all(_valid(item, seen) for item in value.values())
        seen.discard(id(value))
        return ok
    return False


def _emit(obj):
    data = json.dumps(obj, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")
    sys.stdout.buffer.write(data + b"\n")
    sys.stdout.buffer.flush()


def _main():
    try:
        request = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        source = request["source"]
        payload = request["payload"]
        cap = request["max_output_bytes"]
    except BaseException:
        _emit({"ok": False, "failure": "bad_output"})
        return
    namespace = {"__name__": "candidate", "__file__": "<candidate>"}
    sink = _Sink()
    try:
        with contextlib.redirect_stdout(sink), \
                contextlib.redirect_stderr(sink):
            exec(compile(source.encode("utf-8"), "<candidate>",
                         "exec"), namespace)
            run = namespace.get("run")
            if not callable(run):
                raise TypeError("run(payload) is not defined")
            result = run(payload)
    except BaseException:
        _emit({"ok": False, "failure": "crash"})
        return
    try:
        if not _valid(result, set()):
            raise TypeError("result is not JSON-able")
        body = json.dumps({"ok": True, "result": result},
                          ensure_ascii=False, allow_nan=False,
                          separators=(",", ":")).encode("utf-8")
    except BaseException:
        _emit({"ok": False, "failure": "bad_output"})
        return
    if len(body) + 1 > cap:
        _emit({"ok": False, "failure": "bad_output"})
        return
    sys.stdout.buffer.write(body + b"\n")
    sys.stdout.buffer.flush()


_main()
"""


def source_hash(source: str | bytes) -> str:
    """SHA-256 of the exact candidate bytes; the receipt identity."""
    if isinstance(source, str):
        raw = source.encode("utf-8")
    elif isinstance(source, (bytes, bytearray)):
        raw = bytes(source)
    else:
        raise TypeError("source must be a string")
    return hashlib.sha256(raw).hexdigest()


def _validate_json(value: Any, seen: set[int]) -> None:
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("non-finite numbers are not JSON-able")
        return
    if isinstance(value, (list, tuple)):
        if id(value) in seen:
            raise ValueError("cyclic values are not JSON-able")
        seen.add(id(value))
        try:
            for item in value:
                _validate_json(item, seen)
        finally:
            seen.discard(id(value))
        return
    if isinstance(value, dict):
        if id(value) in seen:
            raise ValueError("cyclic values are not JSON-able")
        if any(not isinstance(key, str) for key in value):
            raise ValueError("JSON object keys must be strings")
        seen.add(id(value))
        try:
            for item in value.values():
                _validate_json(item, seen)
        finally:
            seen.discard(id(value))
        return
    raise ValueError("value is not JSON-able")


def canonical_json(value: Any) -> str:
    """Strict canonical JSON: sorted keys, finite numbers only.

    Distinguishes ``1`` from ``1.0`` from ``true`` (Python ``==``
    does not), so exact comparison downstream is truly exact.
    Raises ValueError naming no part of the value itself.
    """
    try:
        _validate_json(value, set())
        return json.dumps(value, sort_keys=True,
                          separators=(",", ":"),
                          ensure_ascii=False, allow_nan=False)
    except (ValueError, RecursionError):
        raise ValueError("value is not JSON-able") from None


def is_json_value(value: Any) -> bool:
    try:
        canonical_json(value)
    except ValueError:
        return False
    return True


def _check_limits(timeout_s: Any, max_output_bytes: Any) -> None:
    if (isinstance(timeout_s, bool)
            or not isinstance(timeout_s, (int, float))
            or not math.isfinite(timeout_s) or timeout_s <= 0):
        raise ValueError("timeout_s must be a finite number > 0")
    if (isinstance(max_output_bytes, bool)
            or not isinstance(max_output_bytes, int)
            or max_output_bytes < 1):
        raise ValueError("max_output_bytes must be an integer >= 1")


def _scrubbed_env(home: str) -> dict[str, str]:
    """Allowlist only: nothing inherited, so no secret can leak in."""
    env = {
        "PATH": os.defpath,
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "HOME": home,
        "TMPDIR": home,
        "TEMP": home,
        "TMP": home,
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
    }
    for key in ("SYSTEMROOT", "WINDIR"):
        if os.environ.get(key):
            env[key] = os.environ[key]
    return env


def _kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        if os.name == "posix":
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        else:
            proc.kill()
    except OSError:
        try:
            proc.kill()
        except OSError:
            pass


def _result(*, ok: bool, result: Any, failure: str | None,
            digest: str, exit_code: int | None, duration_ms: float,
            stdout_bytes: int, stderr_bytes: int,
            truncated: bool) -> dict[str, Any]:
    return {
        "ok": ok,
        "result": result,
        "failure": failure,
        "error_kind": failure,
        "error": _MESSAGES[failure] if failure else None,
        "source_hash": digest,
        "exit_code": exit_code,
        "duration_ms": round(duration_ms, 3),
        "stdout_bytes": stdout_bytes,
        "stderr_bytes": stderr_bytes,
        "output_truncated": truncated,
        "verification": "unverified",
        "proof_level": "sandbox_only_unverified_live",
        "provenance": "toolbirth runner",
    }


def run_candidate(source: str, payload: Any = None, *,
                  timeout_s: float = DEFAULT_TIMEOUT_S,
                  max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES,
                  ) -> dict[str, Any]:
    """Run candidate ``run(payload)`` isolated; never raises for
    candidate behaviour, only for caller errors (bad source type,
    non-JSON payload, invalid owner-set limits)."""
    if not isinstance(source, str):
        raise TypeError("source must be a string")
    _check_limits(timeout_s, max_output_bytes)
    try:
        digest = source_hash(source)
        canonical_json(payload)
        request = json.dumps(
            {"source": source, "payload": payload,
             "max_output_bytes": max_output_bytes},
            ensure_ascii=False, allow_nan=False,
            separators=(",", ":")).encode("utf-8")
    except (ValueError, RecursionError):
        raise ValueError(
            "source and payload must be JSON-encodable") from None

    started = time.monotonic()

    def done(failure: str | None, result: Any = None,
             exit_code: int | None = None, stdout_bytes: int = 0,
             stderr_bytes: int = 0,
             truncated: bool = False) -> dict[str, Any]:
        return _result(
            ok=failure is None, result=result, failure=failure,
            digest=digest, exit_code=exit_code,
            duration_ms=(time.monotonic() - started) * 1000.0,
            stdout_bytes=stdout_bytes, stderr_bytes=stderr_bytes,
            truncated=truncated)

    if not sys.executable:
        return done("crash")

    stderr_cap = max(max_output_bytes, _STDERR_FLOOR_BYTES)
    # Capture floor lets a small failure envelope through even
    # under a tiny owner cap, so crash is not masked as bad_output;
    # a success envelope over the cap is still refused below.
    capture_cap = max(max_output_bytes, 128)
    captured = bytearray()
    counts = {"stdout": 0, "stderr": 0}
    overflow = threading.Event()

    with tempfile.TemporaryDirectory(
            prefix="toolbirth-candidate-",
            ignore_cleanup_errors=True) as cwd:
        try:
            proc = subprocess.Popen(
                [sys.executable, "-I", "-B", "-c", _HARNESS],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, cwd=cwd,
                env=_scrubbed_env(cwd), close_fds=True,
                start_new_session=(os.name == "posix"),
                creationflags=(getattr(
                    subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                    if os.name == "nt" else 0))
        except OSError:
            return done("crash")

        def read_stdout() -> None:
            # Cap while reading: a flooding candidate is killed at
            # the cap, never buffered whole into this process.
            try:
                while True:
                    chunk = proc.stdout.read1(65_536)
                    if not chunk:
                        return
                    counts["stdout"] += len(chunk)
                    room = capture_cap + 1 - len(captured)
                    if room > 0:
                        captured.extend(chunk[:room])
                    if counts["stdout"] > capture_cap:
                        overflow.set()
                        _kill_tree(proc)
            except (OSError, ValueError):
                return

        def read_stderr() -> None:
            # Counted, discarded, never echoed: stderr can carry
            # payload secrets. Floods past the cap are bad_output.
            try:
                while True:
                    chunk = proc.stderr.read1(65_536)
                    if not chunk:
                        return
                    counts["stderr"] += len(chunk)
                    if counts["stderr"] > stderr_cap:
                        overflow.set()
                        _kill_tree(proc)
            except (OSError, ValueError):
                return

        def write_stdin() -> None:
            try:
                view = memoryview(request)
                fd = proc.stdin.fileno()
                while view:
                    view = view[os.write(fd, view):]
            except (BrokenPipeError, OSError, ValueError):
                pass
            finally:
                try:
                    proc.stdin.close()
                except (OSError, ValueError):
                    pass

        threads = [
            threading.Thread(target=read_stdout, daemon=True,
                             name="toolbirth-stdout"),
            threading.Thread(target=read_stderr, daemon=True,
                             name="toolbirth-stderr"),
            threading.Thread(target=write_stdin, daemon=True,
                             name="toolbirth-stdin"),
        ]
        for thread in threads:
            thread.start()

        timed_out = False
        try:
            proc.wait(timeout=float(timeout_s))
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill_tree(proc)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        # Readers end at EOF once the group is dead; a detached
        # grandchild holding a pipe must not hang the caller.
        grace = time.monotonic() + 1.0
        for thread in threads:
            thread.join(timeout=max(0.0, grace - time.monotonic()))
        for stream in (proc.stdout, proc.stderr):
            try:
                stream.close()
            except (OSError, ValueError):
                pass

    common = {"exit_code": proc.returncode,
              "stdout_bytes": counts["stdout"],
              "stderr_bytes": counts["stderr"],
              "truncated": overflow.is_set()}
    if overflow.is_set():
        return done("bad_output", **common)
    if timed_out:
        return done("timeout", **common)
    if proc.returncode != 0:
        return done("crash", **common)

    def reject_constant(_name: str) -> Any:
        raise ValueError("non-finite JSON constant")

    try:
        text = bytes(captured).decode("utf-8")
        if not text.endswith("\n") or text.count("\n") != 1:
            raise ValueError("envelope is not one line")
        envelope = json.loads(text, parse_constant=reject_constant)
    except ValueError:
        return done("bad_output", **common)
    if not isinstance(envelope, dict) \
            or not isinstance(envelope.get("ok"), bool):
        return done("bad_output", **common)
    if envelope["ok"]:
        if set(envelope) != {"ok", "result"} \
                or counts["stdout"] > max_output_bytes \
                or not is_json_value(envelope["result"]):
            return done("bad_output", **common)
        return done(None, result=envelope["result"], **common)
    if set(envelope) != {"ok", "failure"} \
            or envelope.get("failure") not in ("crash", "bad_output"):
        return done("bad_output", **common)
    return done(envelope["failure"], **common)


__all__ = ["DEFAULT_MAX_OUTPUT_BYTES", "DEFAULT_TIMEOUT_S",
           "RUNNER_FAILURES", "canonical_json", "is_json_value",
           "run_candidate", "source_hash"]
