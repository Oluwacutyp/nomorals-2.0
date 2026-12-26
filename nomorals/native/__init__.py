"""Native (C++) accelerators with a pure-Python fallback.

The main system's hot paths run on a phone with no numpy, so by default
they are pure Python.  This package provides the C++ replacements:

* ``vecsim.cpp``   — C ABI top-k cosine search (memory recall); the dot
                     product dispatches at runtime to AVX2/SSE2/NEON via
                     ``__builtin_cpu_supports`` (one portable binary, never
                     ``-march=native``).  ``simd_level()`` reports the live
                     kernel.
* ``mlptrain.cpp`` — C ABI batch forward/backward + SGD step for the
                     native next-token MLP trainer (phone model training)
* ``bpe.cpp``      — C ABI BPE trainer/encoder: incremental pair counting
                     with a max-heap (lazy refresh), exactly matching the
                     Python reference's merge order
* ``memextract.cpp`` — C ABI heuristic memory-extraction pass
* ``load()`` / ``load_mlp()`` / ``load_bpe()`` / ``load_mem()`` — load each
                     shared library if built
* ``build()``     — compiles all four in parallel with the local C++
                     compiler (Termux: clang; Windows: MinGW ``g++`` or
                     MSVC ``cl.exe`` via ``vswhere``)
* ``ensure_built()`` — build the missing libraries, installing a
                     compiler first on Windows when none exists, and
                     record the attempt so a failure is not retried
                     on every boot
* ``topk()`` / ``topk_flat()`` / ``dot()`` / ``normalize()`` — native when
                     available, pure-Python otherwise
* ``mlp_batch()`` / ``bpe_train()`` / ``bpe_encode_word()`` /
  ``mem_heuristic()`` — kernel entry points with strict fallback contracts
* ``department.py`` — the corporation around the kernels (specialists,
  parallel batch lanes, parity verification with honest
  verified/unverified labels, quarantine/recovery, metrics, learning,
  health, QA, standalone proof: ``python -m nomorals.native``)

The Python fallback is the reference implementation: every test that runs
the native path also runs this one and compares the results (loss AND
every gradient element for the MLP; list-equal merges for BPE; scores to
1e-4 for top-k), so a broken build or ABI mismatch cannot silently change
what the bot remembers or what it learns.
"""

from __future__ import annotations

import array
import concurrent.futures
import contextlib
import ctypes
import hashlib
import heapq
import json
import math
import os
import platform
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

from ..core.logging_setup import get_logger
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

__all__ = [
    "available",
    "benchmark",
    "bpe_available",
    "bpe_encode_batch",
    "bpe_encode_word",
    "bpe_lib_path",
    "bpe_pack_stream",
    "bpe_train",
    "bpe_unpack",
    "build",
    "detect_compiler",
    "dot",
    "dot_batch",
    "ensure_built",
    "find_compiler",
    "info",
    "lib_path",
    "load",
    "load_bpe",
    "load_mem",
    "load_mlp",
    "kernel_status",
    "mem_available",
    "mem_batch",
    "mem_heuristic",
    "mem_lib_path",
    "mlp_available",
    "mlp_batch",
    "mlp_lib_path",
    "normalize",
    "normalize_batch",
    "provision_compiler",
    "provision_status",
    "quarantine_kernel",
    "reset_kernel",
    "resolve_workers",
    "python_dot",
    "python_topk",
    "simd_level",
    "topk",
    "topk_batch",
    "topk_flat",
    "verify_kernels",
]

#: Department-corporation surface, lazily loaded from department.py
#: (PEP 562) so importing the kernels never pays for the corporation
#: and there is no import cycle.
_DEPARTMENT_SURFACE = frozenset({
    "bpe_encode_batch", "dot_batch", "kernel_status", "mem_batch",
    "normalize_batch", "topk_batch", "verify_kernels",
})


def __getattr__(name: str) -> Any:
    if name in _DEPARTMENT_SURFACE:
        from . import department

        return getattr(department, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


_log = get_logger(__name__)

_HERE = Path(__file__).resolve().parent
_CPP_SOURCE = _HERE / "vecsim.cpp"
_MLP_SOURCE = _HERE / "mlptrain.cpp"
_BPE_SOURCE = _HERE / "bpe.cpp"
_MEM_SOURCE = _HERE / "memextract.cpp"

#: (source, library file stem) — everything build() compiles.
BUILD_TARGETS = (
    (_CPP_SOURCE, "libvecsim"),
    (_MLP_SOURCE, "libmlptrain"),
    (_BPE_SOURCE, "libbpe"),
    (_MEM_SOURCE, "libmemextract"),
)


def _lib_name(stem: str) -> str:
    system = platform.system()
    if system == "Darwin":
        return f"{stem}.dylib"
    if system == "Windows":
        return f"{stem}.dll"
    return f"{stem}.so"


def _lib_dir() -> Path:
    """Where built libraries live: ``NM_NATIVE_LIB_DIR`` owner override
    (standalone proof / recovery builds never touch the package tree),
    else beside this package (``_HERE``, monkeypatched by tests)."""
    raw = (os.environ.get("NM_NATIVE_LIB_DIR") or "").strip()
    return Path(raw).expanduser() if raw else _HERE


def lib_path() -> Path:
    return _lib_dir() / _lib_name("libvecsim")


def mlp_lib_path() -> Path:
    return _lib_dir() / _lib_name("libmlptrain")


def bpe_lib_path() -> Path:
    return _lib_dir() / _lib_name("libbpe")


def mem_lib_path() -> Path:
    return _lib_dir() / _lib_name("libmemextract")


_SLOT_STEMS = {"vec": "libvecsim", "mlp": "libmlptrain",
               "bpe": "libbpe", "mem": "libmemextract"}


def _slot_path(slot: str) -> Path:
    return _lib_dir() / _lib_name(_SLOT_STEMS[slot])


# ---------------------------------------------------------------------------
# Lane sizing + learning (department contract, fail-open)
# ---------------------------------------------------------------------------

_tune_cache: dict[str, Any] = {"at": 0.0, "workers": None, "tried": False}
_tune_lock = threading.Lock()


def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Parallel lane width for native batch/build/verify work.

    Precedence: explicit > ``NM_NATIVE_WORKERS`` owner override >
    runtime-tune sizing envelope (profile-aware) > CPU count.
    ``0``/negative from the owner means unlimited, sized to the work.
    Capability invariant: every profile runs every kernel and every
    parity check; only width adapts — never design down.
    """
    for label, val in (("workers", workers), ("items", items)):
        if val is not None and (isinstance(val, bool)
                                or not isinstance(val, int)):
            raise ValueError(f"{label} must be a whole number")
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_NATIVE_WORKERS") or "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        chosen = _tune_workers()
    if chosen is None or chosen <= 0:
        chosen = max(max(8, (os.cpu_count() or 4) * 4), items or 0)
    if items is not None:
        chosen = min(chosen, max(1, items))
    return max(1, int(chosen))


def _tune_workers() -> int | None:
    now = time.monotonic()
    with _tune_lock:
        if _tune_cache["tried"] and now - _tune_cache["at"] < 30.0:
            return _tune_cache["workers"]
    width: int | None = None
    try:
        from ..core.runtune import build_tune

        sizing = build_tune().sizing
        width = max(int(sizing.tool_batch_width),
                    int(sizing.background_width))
    except Exception:  # noqa: BLE001 - sizing is advisory; negative-cache it
        width = None
    with _tune_lock:
        _tune_cache.update(at=now, workers=width, tried=True)
    return width


def _record(action: str, success: bool, *, detail: str = "",
            latency_ms: float | None = None,
            status: str | None = None) -> None:
    """Department-learning outcome under its true label, fail-open:
    learning never breaks a kernel, a build, or the owner."""
    try:
        from ..core.department_learning import record_outcome

        record_outcome("native", action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001
        _log.debug("native learning unavailable: %s", exc)


class _NotGiven:  # pragma: no cover - sentinel
    """Distinguishes 'not probed yet' from 'probed and absent'."""

    def __repr__(self) -> str:
        return "not-loaded"


_NOT_GIVEN = _NotGiven()
_LIBS: dict[str, ctypes.CDLL | None | _NotGiven] = {
    "vec": _NOT_GIVEN, "mlp": _NOT_GIVEN, "bpe": _NOT_GIVEN,
    "mem": _NOT_GIVEN,
}
#: Guards the lazy _load_one() probes: two threads racing load() must not
#: CDLL() the same path twice (or interleave the _NOT_GIVEN → value swap).
_LOAD_LOCK = threading.Lock()
#: Serializes whole builds / ensure_built attempts: two concurrent
#: builders must never compile into the same target file, and two
#: boot hooks must never both run a compiler install.  Targets still
#: compile in parallel inside one build; callers queue only on the
#: build itself, never on kernel work.
_BUILD_LOCK = threading.Lock()
_ENSURE_LOCK = threading.Lock()
#: slot -> reason, for kernels quarantined to the Python fallback
#: after a verified parity failure (department.verify_kernels).
#: Owner override: reset_kernel() / build(force=True) clears it.
_QUARANTINE: dict[str, str] = {}
#: slot -> id(lib) whose ctypes signatures are already configured, so
#: concurrent load() calls never re-mutate argtypes under each other.
_CONFIGURED: dict[str, int] = {}


@dataclass(frozen=True)
class Compiler:
    """A C++ compiler :func:`detect_compiler` found.

    ``kind`` is ``"gcc"``, ``"clang"`` or ``"msvc"``.  ``vcvarsall`` is
    set only for an MSVC found through ``vswhere`` (not on PATH): the
    build then runs inside that environment, which is what provides
    the headers and libraries a bare ``cl.exe`` call lacks.
    """

    path: str
    kind: str
    vcvarsall: str | None = None


def _compiler_kind(path: str) -> str:
    name = os.path.basename(path).lower()
    if "clang" in name:
        return "clang"
    if name in ("cl", "cl.exe"):
        return "msvc"
    return "gcc"


def _find_vswhere() -> str | None:
    """``vswhere.exe`` — the Visual Studio locator — or None."""
    if platform.system() != "Windows":
        return None
    for root in (os.environ.get("PROGRAMFILES(X86)", ""),
                 os.environ.get("PROGRAMFILES", "")):
        if not root:
            continue
        candidate = os.path.join(
            root, "Microsoft Visual Studio", "Installer", "vswhere.exe")
        if os.path.isfile(candidate):
            return candidate
    return None


def _find_msvc() -> Compiler | None:
    """MSVC via ``vswhere``: the newest ``cl.exe`` + its ``vcvarsall.bat``.

    ``cl.exe`` on PATH is handled by :func:`detect_compiler` directly
    (that environment already has the headers); this is the fallback
    for a Visual Studio install that never entered PATH.
    """
    vswhere = _find_vswhere()
    if vswhere is None:
        return None
    try:
        proc = subprocess.run(
            [vswhere, "-latest", "-products", "*",
             "-requires",
             "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
             "-property", "installationPath"],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    install = (proc.stdout or "").strip().splitlines()
    if proc.returncode != 0 or not install:
        return None
    vcvarsall = os.path.join(install[0], "VC", "Auxiliary", "Build",
                             "vcvarsall.bat")
    if not os.path.isfile(vcvarsall):
        return None
    # Newest MSVC toolset wins; vcvarsall sets the environment either way.
    cl_glob = sorted(
        Path(install[0]).glob("VC/Tools/MSVC/*/bin/Hostx64/x64/cl.exe"))
    cl_path = str(cl_glob[-1]) if cl_glob else "cl"
    return Compiler(path=cl_path, kind="msvc", vcvarsall=vcvarsall)


def detect_compiler() -> Compiler | None:
    """The C++ compiler to build with, or None.

    Order is the proven path first: on Windows MinGW/Clang ``g++`` /
    ``clang++`` keep the GCC flags and the AVX2 dispatch, so they win
    over MSVC; MSVC (``cl.exe`` on PATH, else via ``vswhere``) is the
    fallback.  POSIX keeps the historical order.
    """
    if platform.system() == "Windows":
        candidates = ("g++", "clang++", "c++", "cc")
    else:
        candidates = ("c++", "clang++", "g++", "cc")
    for candidate in candidates:
        path = shutil.which(candidate)
        if path:
            return Compiler(path=path, kind=_compiler_kind(path))
    if platform.system() == "Windows":
        cl = shutil.which("cl") or shutil.which("cl.exe")
        if cl:
            return Compiler(path=cl, kind="msvc")
        return _find_msvc()
    return None


def find_compiler() -> str | None:
    """The first working C++ compiler on PATH (c++, clang++, g++)."""
    found = detect_compiler()
    return found.path if found is not None else None


def _msvc_command(compiler: Compiler, source: Path,
                  target: Path) -> list[str]:
    """The ``cl.exe`` invocation for one source.

    ``/O2 /LD`` is the MSVC shape of the GCC ``-O3 -shared`` build:
    ``/LD`` produces a DLL, ``/std:c++17`` matches the GCC standard
    flag, ``/EHsc`` is the standard C++ exception model.  Through
    ``vcvarsall`` the environment already carries the headers and
    libraries; a bare ``cl`` on PATH is assumed to be the same.
    """
    args = ["cl", "/O2", "/LD", "/std:c++17", "/EHsc", "/nologo",
            str(source), "/link", f"/OUT:{target}"]
    if compiler.vcvarsall is not None:
        inner = (f'call "{compiler.vcvarsall}" x64 && '
                 + " ".join(args))
        return ["cmd", "/c", inner]
    return args


def build(force: bool = False,
          workers: int | None = None) -> tuple[bool, str]:
    """Compile every C++ source next to this package.  Returns (ok, message).

    The four targets compile in parallel.  Flags are deliberately portable
    (``-O3 -fPIC -shared``): the SIMD kernels dispatch at *runtime* via
    ``__builtin_cpu_supports`` (usearch/SimSIMD pattern), so ``-march=native``
    is never used — on an AVX-512 host it would auto-vectorize the scalar
    fallback and SIGILL on older CPUs.  On Windows the same sources build
    to ``.dll`` files: MinGW ``g++`` takes the GCC flags, MSVC ``cl.exe``
    takes ``/O2 /LD /std:c++17`` (inside ``vcvarsall`` when the install
    was found through ``vswhere`` rather than PATH).
    """
    with _BUILD_LOCK:
        return _build_locked(force=force, workers=workers)


def _build_locked(*, force: bool,
                  workers: int | None) -> tuple[bool, str]:
    started_all = time.perf_counter()
    detected = detect_compiler()
    if detected is None:
        _record("build", False,
                detail="denied: no C++ compiler on this machine",
                status="denied")
        return False, "no C++ compiler found (need c++ / clang++ / g++ on PATH)"
    compiler = detected.path
    is_clang = detected.kind == "clang"
    try:
        _lib_dir().mkdir(parents=True, exist_ok=True)
    except OSError:
        pass

    def _compile_one(source: Path, stem: str) -> str:
        target = _lib_dir() / _lib_name(stem)
        if target.exists() and not force:
            return f"already built: {target.name}"
        if not source.is_file():
            raise FileNotFoundError(f"source missing: {source.name}")
        if detected.kind == "msvc":
            cmd = _msvc_command(detected, source, target)
        else:
            # -O3: the kernels are strict-aliasing-clean (plain float/double/int
            # arrays, no type punning); -fno-semantic-interposition keeps the
            # hot loop intra-library on ELF.
            cmd = [compiler, "-O3", "-fPIC", "-shared", "-std=c++17"]
            if not is_clang and platform.system() != "Darwin":
                cmd.append("-fno-semantic-interposition")
            cmd += [str(source), "-o", str(target)]
        # A failed force-rebuild must never destroy a working library:
        # keep the previous artifact and restore it on any failure.
        backup: Path | None = None
        if target.exists():
            backup = target.with_name(
                f".{target.name}.bak-{os.getpid()}-{threading.get_ident()}")
            with contextlib.suppress(OSError):
                shutil.copy2(target, backup)
                if not backup.exists():
                    backup = None
        started = time.monotonic()
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout or "").strip()[-400:]
                raise RuntimeError(
                    f"compilation failed for {source.name}:\n{detail}")
            if not target.exists():
                raise RuntimeError(
                    f"compiler reported success but {target.name} is missing")
        except BaseException:
            if backup is not None and backup.exists():
                with contextlib.suppress(OSError):
                    os.replace(backup, target)
            raise
        if backup is not None:
            with contextlib.suppress(OSError):
                backup.unlink()
        return (f"built {target.name} with {compiler} "
                f"in {time.monotonic() - started:.1f}s")

    results: list[str] = []
    all_ok = True
    built_stems: set[str] = set()
    width = resolve_workers(workers, items=len(BUILD_TARGETS))
    with ThreadPoolExecutor(
            max_workers=width, work_kind="io") as pool:
        future_of = {pool.submit(_compile_one, src, stem): (src, stem)
                     for src, stem in BUILD_TARGETS}
        # Collect in BUILD_TARGETS order for a stable message.
        ordered = {stem: fut for fut, (src, stem) in future_of.items()}
        for _, stem in BUILD_TARGETS:
            fut = ordered[stem]
            try:
                results.append(fut.result())
                built_stems.add(stem)
            except Exception as exc:  # noqa: BLE001 - report, don't crash
                all_ok = False
                results.append(str(exc))
    # A probe that ran before this build may have cached "absent";
    # every target that DID build (even on a partial build) must be
    # re-probed by the next load(), and a fresh build clears any
    # quarantine on it.  Failed targets keep their prior state.
    with _LOAD_LOCK:
        for slot, stem in _SLOT_STEMS.items():
            if stem in built_stems:
                _LIBS[slot] = _NOT_GIVEN
                _CONFIGURED.pop(slot, None)
                _QUARANTINE.pop(slot, None)
    _record("build", all_ok,
            detail=("; ".join(results))[:300],
            latency_ms=(time.perf_counter() - started_all) * 1000,
            status=None if all_ok else "errored")
    return all_ok, "; ".join(results)


# ── self-provision ───────────────────────────────────────────────────────
# Devon builds her own accelerators: when the libraries are missing at
# boot, ensure_built() builds them (installing a compiler first on
# Windows when none exists) and records the outcome on disk, so a
# failed attempt is never retried on every process start.  The
# libraries are build artifacts — they were deliberately dropped from
# the repo in 1954bd92, so a fresh checkout never has them.

#: A failed attempt is retried at most once a day, or when the C++
#: sources changed — a missing compiler never re-runs a winget
#: install on every boot.
_PROVISION_RETRY_S = 24 * 3600
#: The last attempt record, next to the package (gitignored — it is
#: machine state, not source).
_PROVISION_STATE_FILE = _HERE / ".native-build-state.json"


def _run_install(argv: list[str], timeout: int) -> tuple[int, str]:
    """Run one install step; (returncode, combined output)."""
    try:
        proc = subprocess.run(argv, capture_output=True, text=True,
                              encoding="utf-8", errors="replace",
                              timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {timeout}s"
    except OSError as exc:
        return 127, str(exc)
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _tail(output: str) -> str:
    """The last line-ish of installer output for a one-line record."""
    return " ".join((output or "").strip().split())[-200:]


def _msys2_roots() -> tuple[str, ...]:
    """Where a winget-installed MSYS2 can live (C:\\msys64 by default)."""
    roots = [r"C:\msys64"]
    for key in ("ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(key, "")
        if base:
            roots.append(os.path.join(base, "msys64"))
    return tuple(dict.fromkeys(roots))


def provision_compiler(
    *, runner: Callable[[list[str], int], tuple[int, str]] | None = None,
) -> tuple[str | None, list[str]]:
    """Install a C++ compiler on Windows and return its path.

    Routes, in order (the pairing.py ``provision_node`` shape: every
    route that fails or does not apply is recorded, and the runner is
    injectable so tests stage whole machines and no real install ever
    runs in one):

    1. ``winget install MSYS2.MSYS2`` then ``pacman -S`` the ucrt64
       GCC — the lightest real compiler on Windows.
    2. ``winget install Microsoft.VisualStudio.2022.BuildTools`` with
       the VCTools workload — multi-GB, the fallback only.

    Returns ``(path, attempts)``: the compiler path when a route
    landed one, else None with the attempts recorded.  Non-Windows
    returns (None, [reason]) — no install route is attempted there.
    """
    attempts: list[str] = []
    if platform.system() != "Windows":
        return None, ["compiler provisioning is Windows-only"]
    run = runner or _run_install
    winget = shutil.which("winget")
    if winget is None:
        return None, ["winget is not available on this machine"]
    # Route 1: MSYS2 + ucrt64 GCC.
    rc, output = run([winget, "install", "-e", "--id", "MSYS2.MSYS2",
                      "--silent", "--accept-source-agreements",
                      "--accept-package-agreements"], 900)
    if rc == 0:
        bash_found = False
        for root in _msys2_roots():
            bash = os.path.join(root, "usr", "bin", "bash.exe")
            gcc = os.path.join(root, "ucrt64", "bin", "g++.exe")
            if not os.path.isfile(bash):
                continue
            bash_found = True
            rc, output = run(
                [bash, "-lc",
                 "pacman -S --noconfirm mingw-w64-ucrt-x86_64-gcc"], 900)
            if rc != 0:
                attempts.append(
                    f"MSYS2 pacman install failed (exit {rc}): "
                    f"{_tail(output)}")
                continue
            if os.path.isfile(gcc):
                return gcc, attempts
            attempts.append(
                "MSYS2 pacman ran, but ucrt64 g++ is not where it "
                "should be")
        if not bash_found:
            attempts.append(
                "MSYS2 installed, but no bash.exe found under "
                + ", ".join(_msys2_roots()))
    else:
        attempts.append(
            f"winget install of MSYS2 failed (exit {rc}): {_tail(output)}")
    # Route 2: VS Build Tools + VCTools workload.
    rc, output = run([winget, "install", "-e", "--id",
                      "Microsoft.VisualStudio.2022.BuildTools",
                      "--silent", "--accept-source-agreements",
                      "--accept-package-agreements",
                      "--override",
                      "--add Microsoft.VisualStudio.Workload.VCTools "
                      "--includeRecommended --quiet --norestart"], 1800)
    if rc != 0:
        attempts.append(
            f"winget install of VS Build Tools failed (exit {rc}): "
            f"{_tail(output)}")
        return None, attempts
    found = _find_msvc()
    if found is not None:
        return found.vcvarsall or found.path, attempts
    attempts.append(
        "VS Build Tools installed, but no vcvarsall was found afterwards")
    return None, attempts


def _source_hash() -> str:
    """SHA-256 over the four C++ sources, in build order."""
    digest = hashlib.sha256()
    for source, _stem in BUILD_TARGETS:
        try:
            digest.update(source.read_bytes())
        except OSError:
            digest.update(source.name.encode("utf-8"))
    return digest.hexdigest()


def _provision_state_path() -> Path:
    """Provision record location: follows an ``NM_NATIVE_LIB_DIR``
    owner override, else the package-side state file."""
    if (os.environ.get("NM_NATIVE_LIB_DIR") or "").strip():
        return _lib_dir() / ".native-build-state.json"
    return _PROVISION_STATE_FILE


def provision_status() -> dict[str, Any]:
    """The last recorded self-provision attempt, or {} when none ran."""
    try:
        data = json.loads(
            _provision_state_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _record_provision(outcome: str, detail: str) -> None:
    # Atomic replace: a crash mid-write must not leave a torn record
    # that provision_status() then reads as "never attempted".
    path = _provision_state_path()
    tmp = path.with_name(
        f".{path.name}.tmp-{os.getpid()}-{threading.get_ident()}")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps({
            "source_hash": _source_hash(),
            "outcome": outcome,
            "detail": detail[:400],
            "attempted_at": time.time(),
        }), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        with contextlib.suppress(OSError):
            tmp.unlink()
        # the record is a courtesy; a failed write never breaks a build


def ensure_built(*, force: bool = False,
                 provision: bool = True) -> dict[str, Any]:
    """Build the missing native libraries, installing a compiler first.

    Returns ``{"status", "detail", "missing"}`` where status is
    ``"built"``, ``"build_failed"``, ``"no_compiler"`` or
    ``"provision_failed"``.  A failed attempt is recorded on disk and
    not retried for a day (or until the C++ sources change) — a
    missing compiler never re-runs a winget install on every boot.
    ``force`` re-attempts regardless of the record.  Never raises for
    a missing compiler or a failed build: the caller falls back to
    pure Python and the status says why.
    """
    with _ENSURE_LOCK:
        return _ensure_built_locked(force=force, provision=provision)


def _ensure_built_locked(*, force: bool,
                         provision: bool) -> dict[str, Any]:
    # Double-checked under the lock: concurrent boot hooks queue here
    # and the second one sees the first one's result instead of
    # re-running a compiler install / build beside it.
    missing = [stem for _src, stem in BUILD_TARGETS
               if not (_lib_dir() / _lib_name(stem)).exists()]
    if not missing:
        return {"status": "built",
                "detail": "all four native libraries are built",
                "missing": []}
    state = provision_status()
    now = time.time()
    if (not force
            and state.get("source_hash") == _source_hash()
            and state.get("outcome") in ("build_failed", "no_compiler",
                                         "provision_failed")
            and now - float(state.get("attempted_at") or 0)
            < _PROVISION_RETRY_S):
        return {"status": state["outcome"],
                "detail": state.get("detail", ""),
                "missing": missing,
                "attempted_at": state.get("attempted_at")}
    compiler = detect_compiler()
    if compiler is None and provision and platform.system() == "Windows":
        path, attempts = provision_compiler()
        if path is not None:
            compiler = detect_compiler()
        if compiler is None:
            detail = ("; ".join(attempts)
                      if attempts else "no C++ compiler on this machine")
            _record_provision("provision_failed", detail)
            _record("ensure_built", False,
                    detail=f"denied: compiler provision failed: {detail}"[:300],
                    status="denied")
            return {"status": "provision_failed", "detail": detail,
                    "missing": missing}
    if compiler is None:
        detail = "no C++ compiler on PATH"
        _record_provision("no_compiler", detail)
        _record("ensure_built", False,
                detail="denied: no C++ compiler on PATH",
                status="denied")
        return {"status": "no_compiler", "detail": detail,
                "missing": missing}
    ok, msg = build()
    _record_provision("built" if ok else "build_failed", msg)
    still_missing = [stem for _src, stem in BUILD_TARGETS
                     if not (_lib_dir() / _lib_name(stem)).exists()]
    _record("ensure_built", ok, detail=msg[:300],
            status=None if ok else "errored")
    return {"status": "built" if ok else "build_failed",
            "detail": msg, "missing": still_missing}


def quarantine_kernel(slot: str, reason: str = "") -> dict[str, Any]:
    """Quarantine one kernel to its pure-Python fallback.

    Recovery for a verified parity failure: the broken library stops
    being used immediately, answers stay correct via the reference,
    and the owner can always override with :func:`reset_kernel` or a
    forced rebuild.  Never a moral gate — a correctness circuit
    breaker with an owner reset.
    """
    if not isinstance(slot, str) or slot not in _SLOT_STEMS \
            or not isinstance(reason, str):
        raise ValueError("unknown native kernel slot; "
                         f"use one of {sorted(_SLOT_STEMS)}")
    with _LOAD_LOCK:
        _QUARANTINE[slot] = reason or "quarantined by owner/department"
        _LIBS[slot] = None
        _CONFIGURED.pop(slot, None)
    _record("quarantine", False,
            detail=f"errored: kernel {slot} quarantined: {reason}"[:300],
            status="errored")
    return {"slot": slot, "quarantined": True,
            "reason": _QUARANTINE[slot], "backend": "pure-python"}


def reset_kernel(slot: str) -> dict[str, Any]:
    """Owner override: clear quarantine/cache so the next load re-probes."""
    if not isinstance(slot, str) or slot not in _SLOT_STEMS:
        raise ValueError("unknown native kernel slot; "
                         f"use one of {sorted(_SLOT_STEMS)}")
    with _LOAD_LOCK:
        _QUARANTINE.pop(slot, None)
        _LIBS[slot] = _NOT_GIVEN
        _CONFIGURED.pop(slot, None)
    return {"slot": slot, "quarantined": False, "backend": "re-probe"}


def _load_one(slot: str) -> ctypes.CDLL | None | _NotGiven:
    if slot in _QUARANTINE:
        return None
    current = _LIBS[slot]
    if current is not _NOT_GIVEN:
        return current
    with _LOAD_LOCK:
        # Re-check under the lock: another thread may have probed first.
        current = _LIBS[slot]
        if current is not _NOT_GIVEN:
            return current
        target = _slot_path(slot)
        if not target.exists():
            # The library was never built — build artifacts are not
            # committed (1954bd92 dropped them on purpose), so a fresh
            # checkout never has them.  Say what Devon did or will do
            # about it, never hand the owner a command: the boot hook
            # builds these herself, and `nm native --build` stays as
            # the manual override for anyone who wants it.
            state = provision_status()
            outcome = state.get("outcome", "")
            detail = (state.get("detail") or "").strip()
            if outcome == "built":
                what = ("built at the last attempt but this library "
                        "is still missing")
            elif outcome == "build_failed":
                what = (f"the last build attempt failed: {detail}"
                        if detail else "the last build attempt failed")
            elif outcome in ("no_compiler", "provision_failed"):
                what = (f"no C++ compiler on this machine ({detail})"
                        if detail
                        else "no C++ compiler on this machine")
            else:
                what = "not built yet — Devon builds it at startup"
            _log.info("native %s not built (%s missing) — %s; using "
                      "pure-Python fallback (no acceleration).",
                      slot, target.name, what)
            value: ctypes.CDLL | None | _NotGiven = None
        else:
            try:
                value = ctypes.CDLL(str(target))
            except OSError as exc:
                _log.warning("could not load %s: %s — using pure-Python fallback",
                             target.name, exc)
                value = None
        _LIBS[slot] = value
        return value


def _already_configured(slot: str, lib: Any) -> bool:
    # Lock-free fast path: load() runs on every dot/topk call and
    # a dict get is atomic under the GIL; the write side stays
    # serialized in _mark_configured.  A stale miss only re-sets
    # identical ctypes signatures, as before.
    return _CONFIGURED.get(slot) == id(lib)


def _mark_configured(slot: str, lib: Any) -> None:
    with _LOAD_LOCK:
        _CONFIGURED[slot] = id(lib)


def load() -> ctypes.CDLL | None:
    """Load the vector-search library once.  None when not built (fallback)."""
    value = _load_one("vec")
    if value is None or value is _NOT_GIVEN:
        return None
    lib = value
    if _already_configured("vec", lib):
        return lib
    lib.nm_vecsim_version.restype = ctypes.c_char_p
    try:
        lib.nm_vecsim_simd_level.restype = ctypes.c_char_p
    except AttributeError as exc:
        # v1 .so predates the dispatch reporting; simd_level() falls back
        # to "unknown" for it.  Rebuild with `nm native --build`.
        _log.debug("__init__.load failed", exc_info=True)
    lib.nm_vecsim_dot.restype = ctypes.c_float
    lib.nm_vecsim_dot.argtypes = [ctypes.POINTER(ctypes.c_float),
                                  ctypes.POINTER(ctypes.c_float),
                                  ctypes.c_int32]
    lib.nm_vecsim_normalize.restype = ctypes.c_float
    lib.nm_vecsim_normalize.argtypes = [ctypes.POINTER(ctypes.c_float),
                                        ctypes.c_int32]
    lib.nm_vecsim_topk.restype = ctypes.c_int32
    lib.nm_vecsim_topk.argtypes = [ctypes.POINTER(ctypes.c_float), ctypes.c_int32,
                                   ctypes.c_int32, ctypes.POINTER(ctypes.c_float),
                                   ctypes.c_int32, ctypes.POINTER(ctypes.c_float),
                                   ctypes.POINTER(ctypes.c_int32)]
    _mark_configured("vec", lib)
    return lib


def load_mlp() -> ctypes.CDLL | None:
    """Load the MLP training kernel once.  None when not built (fallback)."""
    value = _load_one("mlp")
    if value is None or value is _NOT_GIVEN:
        return None
    lib = value
    if _already_configured("mlp", lib):
        return lib
    lib.nm_mlp_version.restype = ctypes.c_char_p
    lib.nm_mlp_batch.restype = ctypes.c_double
    lib.nm_mlp_batch.argtypes = [
        ctypes.POINTER(ctypes.c_int32), ctypes.POINTER(ctypes.c_int32),
        ctypes.c_int32,
        ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double),
        ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double),
        ctypes.POINTER(ctypes.c_double),
        ctypes.c_int32, ctypes.c_int32, ctypes.c_int32,
        ctypes.c_double, ctypes.c_double,
        ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double),
        ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double),
        ctypes.POINTER(ctypes.c_double),
        ctypes.POINTER(ctypes.c_int32),
    ]
    _mark_configured("mlp", lib)
    return lib


def load_bpe() -> ctypes.CDLL | None:
    """Load the BPE kernel once.  None when not built (fallback)."""
    value = _load_one("bpe")
    if value is None or value is _NOT_GIVEN:
        return None
    lib = value
    if _already_configured("bpe", lib):
        return lib
    lib.nm_bpe_version.restype = ctypes.c_char_p
    lib.nm_bpe_train.restype = ctypes.c_int32
    lib.nm_bpe_train.argtypes = [
        ctypes.POINTER(ctypes.c_int32), ctypes.POINTER(ctypes.c_int32),
        ctypes.POINTER(ctypes.c_int32), ctypes.c_int32,
        ctypes.c_int32, ctypes.c_int32,
        ctypes.POINTER(ctypes.c_int32), ctypes.c_int32,
    ]
    lib.nm_bpe_encode.restype = ctypes.c_int32
    lib.nm_bpe_encode.argtypes = [
        ctypes.POINTER(ctypes.c_int32), ctypes.c_int32,
        ctypes.POINTER(ctypes.c_int32), ctypes.c_int32,
        ctypes.POINTER(ctypes.c_int32),
    ]
    _mark_configured("bpe", lib)
    return lib


def available() -> bool:
    return load() is not None


def mlp_available() -> bool:
    return load_mlp() is not None


def bpe_available() -> bool:
    return load_bpe() is not None


def simd_level() -> str:
    """The dot-product kernel actually executing: ``"avx2"`` / ``"sse2"`` /
    ``"neon"`` / ``"scalar"`` — the usearch ``metricImplementation()`` idea.
    ``"unknown"`` when the vecsim library is absent or predates dispatch
    reporting (v1 .so — rebuild with ``nm native --build``).
    """
    lib = load()
    if lib is None:
        return "unknown"
    fn = getattr(lib, "nm_vecsim_simd_level", None)
    if fn is None:
        return "unknown"
    try:
        return fn().decode("utf-8", "replace")
    except Exception:  # noqa: BLE001 - never break a status probe
        return "unknown"


def normalize(values: Sequence[float]) -> list[float]:
    """L2-normalize ``values``.  A zero vector is returned unchanged.

    Native C++ (``nm_vecsim_normalize``) when the library is built, pure
    Python otherwise.  Mirrors ``storage/vectors.py:normalize`` so callers
    can normalize without a Python loop over the vector.
    """
    buf = _to_f32(values, copy=True)  # kernel mutates in place
    n = len(buf)
    if n == 0:
        return []
    lib = load()
    if lib is not None:
        lib.nm_vecsim_normalize(_fptr(buf), n)
        return list(buf)
    norm = math.sqrt(sum(v * v for v in buf))
    if norm == 0.0:
        return list(buf)
    return [v / norm for v in buf]


# ── BPE wire format ──────────────────────────────────────────────────────────
# One "blob" = [n_words:int32, packed UTF-8 bytes (4 per int32, LE, padded)].
# A merge stream = per merge: blob(left), blob(right).  An encode result =
# the final symbols as concatenated blobs.


def bpe_pack_blob(s: str) -> array.array:
    data = s.encode("utf-8")
    words = (len(data) + 3) // 4
    out = array.array("i", [0] * (1 + words))
    out[0] = words
    for i, byte in enumerate(data):
        out[1 + i // 4] |= byte << (8 * (i % 4))
    return out


def bpe_pack_stream(merges: Sequence[tuple[str, str]]) -> array.array:
    out = array.array("i")
    for left, right in merges:
        out.extend(bpe_pack_blob(left))
        out.extend(bpe_pack_blob(right))
    return out


def bpe_unpack(stream: array.array, n: int) -> list[str]:
    """Read blobs from ``stream[:n]`` until the stream is exhausted."""
    out: list[str] = []
    pos = 0
    while pos < n:
        words = stream[pos]
        pos += 1
        if words < 0 or pos + words > n:
            raise ValueError(
                f"bpe_unpack: truncated blob at cell {pos - 1} "
                f"(words={words}, stream cells={n})")
        buf = b"".join(
            (stream[pos + i] & 0xFFFFFFFF).to_bytes(4, "little")
            for i in range(words)
        )
        out.append(buf.rstrip(b"\0").decode("utf-8"))
        pos += words
    return out


def _unpack_blobs(buf: array.array, pos: int, count: int,
                  capacity: int) -> list[str] | None:
    """Read exactly ``count`` blobs starting at ``pos``.

    Returns None when the buffer ends early (truncated kernel output) —
    the caller must then use the pure-Python reference, never a partial
    result.
    """
    out: list[str] = []
    for _ in range(count):
        if pos >= capacity:
            return None
        words = buf[pos]
        pos += 1
        if words < 0 or pos + words > capacity:
            return None
        raw = b"".join(
            (buf[pos + i] & 0xFFFFFFFF).to_bytes(4, "little")
            for i in range(words)
        )
        try:
            out.append(raw.rstrip(b"\0").decode("utf-8"))
        except UnicodeDecodeError:
            return None
        pos += words
    return out


def bpe_train(words: Sequence[str], freqs: Sequence[int], *,
              target_merges: int, min_frequency: int) -> list[tuple[str, str]] | None:
    """C++ BPE training.  Returns the merge list, or None when the kernel
    is absent OR produced a truncated result (in which case the caller
    must use the pure-Python reference — never a partial merge list)."""
    if len(freqs) != len(words):
        # The kernel reads exactly len(words) frequencies; a short
        # freqs buffer would be an out-of-bounds read in C++.
        raise ValueError(
            f"bpe_train: {len(words)} words but {len(freqs)} freqs")
    if target_merges < 0 or min_frequency < 0:
        raise ValueError(
            "bpe_train: target_merges/min_frequency must be >= 0")
    if any(int(f) < 0 for f in freqs):
        raise ValueError("bpe_train: frequencies must be >= 0")
    lib = load_bpe()
    if lib is None:
        return None
    if not words or target_merges == 0:
        return []
    n = len(words)
    codes = array.array("i")
    lens = array.array("i", (len(w) for w in words))
    for w in words:
        codes.extend(ord(c) for c in w)
    fbuf = array.array("i", (int(f) for f in freqs))
    # Capacity: each merged symbol is at most the longest word's UTF-8
    # length; 4 bytes/word-int32 plus the two length cells.
    max_bytes = max((len(w.encode("utf-8")) for w in words), default=1)
    capacity = max(16, target_merges * (2 * ((max_bytes + 3) // 4) + 2) + 8)
    out = array.array("i", [0] * capacity)
    produced = lib.nm_bpe_train(
        (ctypes.c_int32 * len(codes)).from_buffer(codes),
        (ctypes.c_int32 * n).from_buffer(lens),
        (ctypes.c_int32 * n).from_buffer(fbuf),
        n, target_merges, min_frequency,
        (ctypes.c_int32 * capacity).from_buffer(out), capacity,
    )
    if produced <= 0:
        return [] if produced == 0 else None
    # nm_bpe_train returns the MERGE count, not cells written — unpack
    # exactly produced*2 blobs. (Unpacking the whole capacity used to
    # decode the trailing zero padding as empty blobs, so the length
    # check below failed on every run and the native path never
    # delivered.)
    blobs = _unpack_blobs(out, 0, produced * 2, capacity)
    if blobs is None or len(blobs) != produced * 2:
        return None  # truncated — refuse; caller falls back to Python
    return [(blobs[2 * i], blobs[2 * i + 1]) for i in range(produced)]


def bpe_encode_word(word: str, stream: array.array) -> list[str] | None:
    """C++ single-word encode.  Returns the final symbols, or None when the
    kernel is absent (caller uses the Python path)."""
    # Validate the merge stream's blob structure in Python first:
    # the kernel's read_blob trusts it, so a malformed stream would
    # be an out-of-bounds read in C++ instead of a clean fallback.
    pos = 0
    blobs = 0
    while pos < len(stream):
        words = stream[pos]
        if words < 0 or pos + 1 + words > len(stream):
            return None  # malformed stream -> caller uses reference
        pos += 1 + words
        blobs += 1
    if blobs % 2:
        return None  # merges are (left, right) blob pairs
    lib = load_bpe()
    if lib is None:
        return None
    if not word:
        return []
    codes = array.array("i", (ord(c) for c in word))
    n = len(codes)
    capacity = max(8, n * 4 + 8)
    out = array.array("i", [0] * capacity)
    written = lib.nm_bpe_encode(
        (ctypes.c_int32 * n).from_buffer(codes), n,
        (ctypes.c_int32 * len(stream)).from_buffer(stream), len(stream),
        (ctypes.c_int32 * capacity).from_buffer(out),
    )
    if written <= 0:
        # A non-empty word always yields >= 1 symbol; 0/negative is a
        # kernel refusal, never an empty encode.  Fall back honestly.
        return None
    if written > capacity:  # pragma: no cover - capacity is a hard upper bound
        return None
    try:
        return bpe_unpack(out, written)
    except (ValueError, UnicodeDecodeError):
        return None


# ── memory-extraction kernel ─────────────────────────────────────────────────
# Wire format (little-endian int32 cells + raw UTF-8 bytes):
#   [count] then per memory:
#     [kind_idx, importance_pct, content_len, content bytes]
#     [tag_count] then per tag: [tag_len, tag bytes]
# kind_idx: 0 preference, 1 decision, 2 relationship, 3 fact.

_KIND_BY_IDX = ("preference", "decision", "relationship", "fact")


def load_mem() -> ctypes.CDLL | None:
    """Load the memory-extraction kernel once.  None when not built."""
    value = _load_one("mem")
    if value is None or value is _NOT_GIVEN:
        return None
    lib = value
    if _already_configured("mem", lib):
        return lib
    lib.nm_memextract_version.restype = ctypes.c_char_p
    lib.nm_memextract.restype = ctypes.c_int32
    lib.nm_memextract.argtypes = [ctypes.POINTER(ctypes.c_uint8),
                                  ctypes.c_int32,
                                  ctypes.POINTER(ctypes.c_uint8),
                                  ctypes.c_int32]
    _mark_configured("mem", lib)
    return lib


def mem_available() -> bool:
    return load_mem() is not None


def mem_heuristic(text: str) -> list[tuple[str, float, str, list[str]]] | None:
    """C++ run of the heuristic extraction pass.

    Returns ``[(kind, importance, content, tags), ...]`` — exactly what the
    Python reference produces — or ``None`` when the kernel is absent or
    refused the buffer (truncation), in which case the caller MUST use the
    pure-Python reference.
    """
    lib = load_mem()
    if lib is None:
        return None
    raw = text.encode("utf-8")
    # worst case: 4 memories x (240 content chars x 4 bytes + 12 tags x ~12)
    capacity = 4 * (240 * 4 + 12 * 16 + 32) + 16
    buf = (ctypes.c_uint8 * capacity)()
    src = (ctypes.c_uint8 * len(raw)).from_buffer_copy(raw)
    written = lib.nm_memextract(src, len(raw), buf, capacity)
    if written <= 0:
        return None  # -1 truncation / -2 bad utf-8 → reference path

    data = bytes(buf[:written])

    def r32(off: int) -> int:
        v = int.from_bytes(data[off:off + 4], "little", signed=True)
        return v

    def rbytes(off: int, n: int) -> bytes:
        return data[off:off + n]

    count = r32(0)
    if count < 0 or count > 4:
        return None
    out: list[tuple[str, float, str, list[str]]] = []
    off = 4
    for _ in range(count):
        if off + 12 > written:
            return None
        kind = r32(off)
        imp = r32(off + 4)
        clen = r32(off + 8)
        off += 12
        if kind not in (0, 1, 2, 3) or imp < 0 or imp > 100 \
                or clen < 0 or off + clen > written:
            return None
        try:
            content = rbytes(off, clen).decode("utf-8")
        except UnicodeDecodeError:
            return None
        off += clen
        if off + 4 > written:
            return None
        tcount = r32(off)
        off += 4
        if tcount < 0 or tcount > 1024:
            return None
        tags: list[str] = []
        for _t in range(tcount):
            if off + 4 > written:
                return None
            tlen = r32(off)
            off += 4
            if tlen < 0 or off + tlen > written:
                return None
            try:
                tags.append(rbytes(off, tlen).decode("utf-8"))
            except UnicodeDecodeError:
                return None
            off += tlen
        out.append((_KIND_BY_IDX[kind], imp / 100.0, content, tags))
    if off != written:
        return None
    return out


def _to_f32(values: Sequence[float] | bytes, *,
            copy: bool = False) -> array.array:
    """Float32 buffer for ``values``.

    Wave 44: an ``array('f')`` input is returned as-is (zero copy)
    unless ``copy=True`` — callers that hand the buffer to a
    mutating kernel (normalize) must ask for the copy.  Read-only
    kernels (dot/topk) previously re-copied vectors the caller had
    already packed and cached, defeating that cache.  Bytes-like
    input is copied exactly once (``frombytes`` accepts any
    bytes-like; the old ``bytes(values)`` pre-copy doubled it)."""
    if isinstance(values, array.ArrayType) and values.typecode == "f":
        return array.array("f", values) if copy else values
    if isinstance(values, (bytes, bytearray, memoryview)):
        data = array.array("f")
        view = memoryview(values).cast("B")
        data.frombytes(view[: len(view) // 4 * 4])
        return data
    if isinstance(values, (str, dict)):
        raise ValueError(
            "vector must be a number sequence (a bare string "
            "is never char-split into a vector)")

    def _num(v: Any) -> float:
        if isinstance(v, bool) or isinstance(v, (str, bytes, dict)):
            raise ValueError(
                "vector elements must be numbers (bool/'false' "
                "is never a number)")
        return float(v)

    return array.array("f", (_num(v) for v in values))


# ── pure-Python reference (also the fallback) ────────────────────────────────

def python_dot(a: Sequence[float], b: Sequence[float]) -> float:
    if isinstance(a, (str, bytes, dict)) \
            or isinstance(b, (str, bytes, dict)):
        raise ValueError("python_dot: vectors must be number lists")
    acc = 0.0
    for x, y in zip(a, b):
        if isinstance(x, bool) or isinstance(y, bool) \
                or isinstance(x, (str, bytes, dict)) \
                or isinstance(y, (str, bytes, dict)):
            raise ValueError(
                "python_dot: elements must be numbers")
        acc += x * y
    return acc


def python_topk(matrix: Sequence[Sequence[float]], query: Sequence[float],
                k: int) -> list[tuple[float, int]]:
    """Top-k rows of ``matrix`` by dot with ``query``, descending.

    The reference implementation the native path is checked against.
    """
    rows = len(matrix)
    if rows == 0 or k <= 0:
        return []
    k = min(k, rows)
    scored = [(-python_dot(row, query), i) for i, row in enumerate(matrix)]
    heapq.heapify(scored)  # min-heap over -score → pop gives highest first
    out: list[tuple[float, int]] = []
    for _ in range(k):
        neg, i = heapq.heappop(scored)
        out.append((-neg, i))
    return out


# ── public native-or-fallback API ────────────────────────────────────────────

def _fptr(buf: array.array) -> Any:
    """Zero-copy float32 buffer → c_float* for ctypes."""
    return (ctypes.c_float * len(buf)).from_buffer(buf)


def dot(a: Sequence[float] | bytes, b: Sequence[float] | bytes) -> float:
    lib = load()
    buf_a, buf_b = _to_f32(a), _to_f32(b)
    n = min(len(buf_a), len(buf_b))
    if n == 0:
        return 0.0
    if lib is not None:
        return float(lib.nm_vecsim_dot(_fptr(buf_a), _fptr(buf_b), n))
    return python_dot(buf_a[:n], buf_b[:n])


def topk(matrix: Sequence[Sequence[float]] | bytes, query: Sequence[float] | bytes,
         k: int) -> list[tuple[float, int]]:
    """Top-k rows by (pre-normalized) dot product, descending.

    Native C++ when the library is built, pure Python otherwise.  When
    ``matrix`` is raw float32 bytes, pass its row count implicitly (rows =
    len(matrix)//(dim*4)); list input is always fine for both backends.
    """
    if k <= 0:
        return []
    if isinstance(matrix, (bytes, bytearray, memoryview)):
        return _topk_packed(bytes(matrix), query, k)
    if isinstance(matrix, array.ArrayType):  # flat float32, dim == len(query)
        if matrix.typecode != "f":
            raise ValueError(
                f"topk: flat array must be float32 ('f'), got "
                f"{matrix.typecode!r} — use topk_flat with packed bytes")
        # Zero copy: the packed array IS the kernel buffer.  The
        # old tobytes() -> bytes -> frombytes() round-trip copied
        # the whole matrix twice per query, defeating callers
        # (storage/vectors) that cache the packed form.
        dim = len(_to_f32(query))
        if dim == 0:
            return []
        return topk_flat(matrix, dim, query, k)
    if not matrix:
        return []
    dim = len(matrix[0])
    rows = len(matrix)
    if dim == 0:
        return []
    # The C++ kernel reads exactly `dim` floats from every row and
    # from the query — ragged rows or a short query would over-read
    # the heap.  Fail fast instead of returning garbage (or worse).
    # The Python fallback enforces the same contract, so answers do
    # not change shape when the library is absent.
    for i, row in enumerate(matrix):
        if len(row) != dim:
            raise ValueError(
                f"topk: row {i} has dim {len(row)}, expected {dim} "
                "(ragged matrix)")
    q = _to_f32(query)
    if len(q) < dim:
        raise ValueError(
            f"topk: query dim {len(q)} < matrix dim {dim}")
    q = q[:dim]
    kk = min(k, rows)
    lib = load()
    if lib is not None:
        flat = array.array("f")
        for row in matrix:
            flat.extend(float(v) for v in row)
        scores = (ctypes.c_float * kk)()
        indices = (ctypes.c_int32 * kk)()
        count = lib.nm_vecsim_topk(_fptr(flat), rows, dim, _fptr(q), kk,
                                   scores, indices)
        return [(float(scores[i]), int(indices[i])) for i in range(count)]
    return python_topk([[float(v) for v in row] for row in matrix],
                       list(q), kk)


def topk_flat(data: bytes | bytearray | memoryview | array.array,
              dim: int, query: Sequence[float] | bytes,
              k: int) -> list[tuple[float, int]]:
    """Top-k over a packed float32 row-major buffer with EXPLICIT ``dim``.

    Unlike ``topk()`` on raw bytes (which must infer ``dim == len(query)``),
    the caller states the dimension, so a query longer than ``dim`` is
    truncated safely instead of misreading the row layout.  Trailing bytes
    that don't fill a whole row are ignored.  Native C++ when the library
    is built, pure Python otherwise.  ``k <= 0`` or no full rows → ``[]``.
    """
    if dim <= 0:
        raise ValueError(f"topk_flat: dim must be positive, got {dim}")
    if isinstance(data, array.ArrayType) and data.typecode != "f":
        raise ValueError(
            f"topk_flat: array must be float32 ('f'), got "
            f"{data.typecode!r}")
    if isinstance(data, memoryview) and data.format not in (
            None, "B", "b", "f"):
        raise ValueError(
            f"topk_flat: memoryview format must be bytes/float32, "
            f"got {data.format!r}")
    if isinstance(data, array.ArrayType):
        rows = len(data) // dim
        flat = None
    else:
        flat = memoryview(data).cast("B")
        rows = len(flat) // (dim * 4)
    if rows == 0 or k <= 0:
        return []
    q = _to_f32(query)
    if len(q) < dim:
        raise ValueError(
            f"topk_flat: query dim {len(q)} < matrix dim {dim}")
    q = q[:dim]
    kk = min(k, rows)
    lib = load()
    if lib is not None:
        if isinstance(data, array.ArrayType):
            buf = data  # zero copy; kernel reads rows*dim floats
        else:
            buf = array.array("f")
            buf.frombytes(flat[: rows * dim * 4])
        scores = (ctypes.c_float * kk)()
        indices = (ctypes.c_int32 * kk)()
        count = lib.nm_vecsim_topk(_fptr(buf), rows, dim, _fptr(q), kk,
                                   scores, indices)
        return [(float(scores[i]), int(indices[i])) for i in range(count)]
    if isinstance(data, array.ArrayType):
        rows_list = [list(data[i * dim:(i + 1) * dim])
                     for i in range(rows)]
    else:
        rows_list = [list(chunk) for chunk in _chunk(flat.tobytes(), dim)]
    return python_topk(rows_list, list(q), k)


def _topk_packed(flat: bytes, query: Sequence[float] | bytes,
                 k: int) -> list[tuple[float, int]]:
    """Top-k over a raw float32 buffer when dim is not known: impossible to
    infer rows without dim, so this is only used when dim == len(query)."""
    q = _to_f32(query)
    dim = len(q)
    if dim == 0:
        return []
    return topk_flat(flat, dim, query, k)


def _chunk(data: bytes, dim: int):
    arr = array.array("f")
    arr.frombytes(data[: len(data) // 4 * 4])
    for start in range(0, len(arr), dim):
        yield arr[start:start + dim]


def _kernel_block(lib, target) -> dict[str, Any]:
    block = {
        "library": str(target),
        "built": target.exists(),
        "loaded": lib is not None,
        "backend": "native-cpp" if lib is not None else "pure-python",
        # Loaded is not verified: parity is department.verify_kernels.
        "verified": False,
        "verification": "unverified",
    }
    if lib is not None:
        for attr in ("nm_vecsim_version", "nm_mlp_version", "nm_bpe_version",
                     "nm_memextract_version"):
            fn = getattr(lib, attr, None)
            if fn is not None:
                try:
                    block["version"] = fn().decode("utf-8", "replace")
                    break
                except Exception:  # noqa: BLE001
                    pass
    return block


def info() -> dict[str, Any]:
    """Doctor-grade state: libraries, compiler, backends actually in use.

    The four kernel probes run on parallel lanes (first probe pays
    CDLL per library; they never queue serially behind each other).
    """
    loaders = {"vec": load, "mlp": load_mlp, "bpe": load_bpe,
               "mem": load_mem}
    width = resolve_workers(items=len(loaders))
    if width == 1:
        loaded = {name: fn() for name, fn in loaders.items()}
    else:
        with ThreadPoolExecutor(
                max_workers=width,
                thread_name_prefix="native-info", work_kind="io") as pool:
            futures = {name: pool.submit(fn)
                       for name, fn in loaders.items()}
            loaded = {name: fut.result()
                      for name, fut in futures.items()}
    lib, mlp, bpe, mem = (loaded["vec"], loaded["mlp"],
                          loaded["bpe"], loaded["mem"])
    info: dict[str, Any] = {
        "library": str(lib_path()),
        "built": lib_path().exists(),
        "loaded": lib is not None,
        "compiler": find_compiler(),
        "backend": "native-cpp" if lib is not None else "pure-python",
        "simd": simd_level(),
        "provision": provision_status(),
        "lib_dir": str(_lib_dir()),
        "quarantine": dict(_QUARANTINE),
        "workers": resolve_workers(),
        "mlp": _kernel_block(mlp, mlp_lib_path()),
        "bpe": _kernel_block(bpe, bpe_lib_path()),
        "mem": _kernel_block(mem, mem_lib_path()),
    }
    if lib is not None:
        try:
            info["version"] = lib.nm_vecsim_version().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            pass
    return info


def _dptr(buf: array.array) -> Any:
    """Zero-copy float64 buffer → c_double* for ctypes."""
    return (ctypes.c_double * len(buf)).from_buffer(buf)


def mlp_batch(
    seqs: array.array,
    lens: array.array,
    embedding: array.array,
    hidden_w: array.array,
    hidden_b: array.array,
    out_w: array.array,
    out_b: array.array,
    *,
    context: int,
    lr: float = 0.0,
    l2: float = 0.0,
) -> tuple[float, int, array.array]:
    """Run one training (lr > 0) or evaluation (lr == 0) batch in C++.

    Weights are ``array.array('d')`` flat buffers, row-major, updated
    IN PLACE when lr != 0 (SGD step + weight decay, l2 already includes
    lr — exactly what the Python ``_axpy`` receives).  Returns
    ``(mean_loss, count, grad_scratch)``; ``grad_scratch`` holds the
    batch-mean gradients (embed|hidden_w|hidden_b|out_w|out_b) so tests
    can compare every element against the pure-Python reference.
    """
    hidden = len(hidden_b)
    vocab = len(out_b)
    n = len(lens)
    # Shape contract, checked before any pointer crosses into C++:
    # the kernel indexes embedding/hidden_w/out_w by vocab/hidden
    # with no bounds checks, so a short buffer is a heap over-read,
    # not a wrong answer.  Token ids are hashed modulo vocab by
    # both implementations; negative ids are normalized the Python
    # way (C++ % would go negative and index before the buffer).
    if hidden <= 0 or vocab <= 0:
        raise ValueError(
            f"mlp_batch: hidden/vocab must be positive, got "
            f"hidden={hidden} vocab={vocab}")
    if context <= 0:
        raise ValueError(f"mlp_batch: context must be positive, got {context}")
    expected = {"embedding": vocab * hidden,
                "hidden_w": hidden * hidden,
                "out_w": hidden * vocab}
    actual = {"embedding": len(embedding), "hidden_w": len(hidden_w),
              "out_w": len(out_w)}
    for name, want in expected.items():
        if actual[name] != want:
            raise ValueError(
                f"mlp_batch: {name} has {actual[name]} cells, "
                f"expected {want} (vocab={vocab} hidden={hidden})")
    if any(int(length) < 0 for length in lens):
        raise ValueError("mlp_batch: sequence lengths must be >= 0")
    if sum(int(length) for length in lens) != len(seqs):
        raise ValueError(
            f"mlp_batch: lens sum {sum(int(x) for x in lens)} != "
            f"len(seqs) {len(seqs)}")
    if any(int(tok) < 0 or int(tok) >= vocab for tok in seqs):
        seqs = array.array("i", (int(tok) % vocab for tok in seqs))
    lib = load_mlp()
    if lib is None:
        raise RuntimeError("mlptrain library is not built — run: nm native --build")
    scratch_size = vocab * hidden + hidden * hidden + hidden + hidden * vocab + vocab
    scratch = array.array("d", bytes(8 * scratch_size))
    count_box = array.array("i", [0])
    # Pointer views into one scratch buffer at each gradient's offset —
    # no copies, so the gradients written by C++ land in `scratch`.
    base = _dptr(scratch)

    def ptr_at(off: int) -> Any:
        return ctypes.cast(ctypes.addressof(base) + 8 * off,
                           ctypes.POINTER(ctypes.c_double))
    off_embed = 0
    off_hw = off_embed + vocab * hidden
    off_hb = off_hw + hidden * hidden
    off_ow = off_hb + hidden
    off_ob = off_ow + hidden * vocab
    mean_loss = lib.nm_mlp_batch(
        (ctypes.c_int32 * len(seqs)).from_buffer(seqs),
        (ctypes.c_int32 * n).from_buffer(lens),
        n,
        _dptr(embedding), _dptr(hidden_w), _dptr(hidden_b),
        _dptr(out_w), _dptr(out_b),
        vocab, hidden, int(context),
        lr, l2,
        ptr_at(off_embed), ptr_at(off_hw), ptr_at(off_hb),
        ptr_at(off_ow), ptr_at(off_ob),
        (ctypes.c_int32 * 1).from_buffer(count_box),
    )
    return float(mean_loss), int(count_box[0]), scratch


def benchmark(n: int = 2000, dim: int = 128) -> dict[str, Any]:
    """Native vs pure-Python top-10, each measured in the FORM THE STORE
    ACTUALLY FEEDS IT: pure Python over lists of floats, native over the
    pre-packed float32 buffer (VectorStore packs once at load, so the
    native path has no per-search flattening).  Deterministic seed so the
    numbers are comparable across runs."""
    if isinstance(n, bool) or isinstance(dim, bool) \
            or not isinstance(n, int) or not isinstance(dim, int) \
            or n <= 0 or dim <= 0:
        raise ValueError(
            "benchmark: n/dim must be positive whole numbers "
            "(0 is named, never defaulted)")
    import random as _random

    rng = _random.Random(1234)
    matrix = [[rng.uniform(-1.0, 1.0) for _ in range(dim)] for _ in range(n)]
    query = [rng.uniform(-1.0, 1.0) for _ in range(dim)]
    flat = array.array("f")
    for row in matrix:
        flat.extend(row)

    # warm both paths, then time
    python_topk(matrix, query, 10)
    topk(flat, query, 10)

    t0 = time.perf_counter()
    for _ in range(5):
        py_hits = python_topk(matrix, query, 10)
    py_ms = (time.perf_counter() - t0) * 1000.0 / 5

    t0 = time.perf_counter()
    for _ in range(5):
        nat_hits = topk(flat, query, 10)
    nat_ms = (time.perf_counter() - t0) * 1000.0 / 5

    match = [h[1] for h in nat_hits] == [h[1] for h in py_hits]
    native_live = available()
    # Honest labels: fallback-vs-reference agreement is not native
    # verification.  verified only when the C++ kernel actually ran
    # and agreed; a measured disagreement is verified failure.
    verified = bool(native_live)
    result = {
        "vectors": n,
        "dim": dim,
        "python_ms": round(py_ms, 3),
        "native_ms": round(nat_ms, 3),
        "speedup": round(py_ms / nat_ms, 1) if nat_ms > 0 else 0,
        "backend": "native-cpp" if native_live else "pure-python",
        "simd": simd_level(),
        "native": [h[1] for h in nat_hits],
        "python": [h[1] for h in py_hits],
        "match": match,
        "verified": verified,
        "ok": match if verified else None,
        "status": ("verified" if verified and match else
                   "verified_failure" if verified else "unverified"),
    }
    _record("benchmark", bool(verified and match),
            detail=f"benchmark backend={result['backend']} "
                   f"match={match} status={result['status']}",
            status=(None if verified and match else
                    "errored" if verified else "pending"))
    return result
