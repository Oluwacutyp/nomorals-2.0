"""Real hot path, two implementations, one semantics.

scan_text / scan_jsonl: tokenize+hash+unique-count and JSONL census —
the shape of work done all over the repo (json.loads in 949 files,
hashlib in 417, jsonl stores everywhere; see docs/POLYGLOT.md) where a
pure-Python per-byte loop is GIL-bound and slow.

* Python reference below defines semantics and is the honest fallback.
* C kernel (native/hotpath.c) is compiled on demand with the detected
  cc, content-hash cached (buildcache), ctypes-loaded — same pattern
  as nomorals/native. If no compiler / build fails, callers get the
  Python result labelled impl='python-fallback', never a fake native.
Parity is exact (integer outputs), tested, and re-checked in benchmark().
"""
from __future__ import annotations

import ctypes
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from .buildcache import BuildCache, content_key
from .toolchain import detect

_MASK = (1 << 64) - 1
_FNV_OFFSET, _FNV_PRIME = 1469598103934665603, 1099511628211
_TOKEN = re.compile(rb"[A-Za-z0-9_]+")
_SRC = Path(__file__).parent / "native" / "hotpath.c"
FLAGS = ("-O3", "-shared", "-fPIC", "-std=c11")


@dataclass(frozen=True)
class ScanResult:
    tokens: int
    unique_tokens: int
    checksum: int
    lines: int
    nbytes: int
    max_token_len: int
    impl: str = "python"

    def core(self) -> tuple:
        return (self.tokens, self.unique_tokens, self.checksum,
                self.lines, self.nbytes, self.max_token_len)


@dataclass(frozen=True)
class JsonlResult:
    lines: int
    nonempty: int
    object_lines: int
    nbytes: int
    checksum: int
    max_line_len: int
    impl: str = "python"

    def core(self) -> tuple:
        return (self.lines, self.nonempty, self.object_lines,
                self.nbytes, self.checksum, self.max_line_len)


def _fnv(data: bytes) -> int:
    h = _FNV_OFFSET
    for b in data:
        h = ((h ^ b) * _FNV_PRIME) & _MASK
    return h


def scan_text_python(data: bytes) -> ScanResult:
    tokens = _TOKEN.findall(data)
    hashes = [_fnv(t.lower()) for t in tokens]
    lines = data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)
    return ScanResult(len(tokens), len({h if h else 1 for h in hashes}),
                      sum(hashes) & _MASK, lines, len(data),
                      max((len(t) for t in tokens), default=0), "python")


def scan_jsonl_python(data: bytes) -> JsonlResult:
    if not data:
        return JsonlResult(0, 0, 0, 0, _FNV_OFFSET, 0, "python")
    parts = data.split(b"\n")
    if data.endswith(b"\n"):
        parts.pop()
    nonempty = objects = 0
    for p in parts:
        s = p.strip(b" \t\r")
        if s:
            nonempty += 1
            if s[:1] == b"{" and s[-1:] == b"}":
                objects += 1
    return JsonlResult(len(parts), nonempty, objects, len(data), _fnv(data),
                       max(len(p) for p in parts), "python")


class NativeHotpath:
    """Compiled C kernel handle. Construct via build_or_none()."""

    def __init__(self, lib_path: Path, cache_hit: bool, key: str):
        self.lib_path, self.cache_hit, self.key = lib_path, cache_hit, key
        lib = ctypes.CDLL(str(lib_path))
        for name in ("poly_scan", "poly_jsonl_scan"):
            fn = getattr(lib, name)
            fn.argtypes = [ctypes.c_char_p, ctypes.c_int64,
                           ctypes.POINTER(ctypes.c_uint64)]
            fn.restype = ctypes.c_int
        self._lib = lib

    def _call(self, name: str, data: bytes) -> tuple:
        out = (ctypes.c_uint64 * 6)()
        rc = getattr(self._lib, name)(data, len(data), out)
        if rc != 0:
            raise RuntimeError(f"{name} rc={rc}")
        return tuple(int(x) for x in out)

    def scan_text(self, data: bytes) -> ScanResult:
        return ScanResult(*self._call("poly_scan", data), impl="c-native")

    def scan_jsonl(self, data: bytes) -> JsonlResult:
        return JsonlResult(*self._call("poly_jsonl_scan", data), impl="c-native")


def build_or_none(cache: BuildCache | None = None) -> tuple[NativeHotpath | None, str]:
    """(handle, status). Status is honest: 'built', 'cache-hit',
    'no-toolchain', or 'build-failed: ...'."""
    cc = detect("c")
    if not cc.installed:
        return None, "no-toolchain"
    cache = cache or BuildCache()
    source = _SRC.read_bytes()
    key = content_key(source, FLAGS, cc.version)
    hit = cache.lookup(key, "hotpath.so")
    if hit:
        return NativeHotpath(hit.artifact, True, key), "cache-hit"
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "hotpath.so"
        proc = subprocess.run([cc.path, *FLAGS, str(_SRC), "-o", str(out)],
                              capture_output=True, text=True, timeout=120)
        if proc.returncode != 0:
            return None, f"build-failed: {proc.stderr[:300]}"
        entry = cache.store(key, out, {"compiler": cc.version, "flags": list(FLAGS),
                                       "source": "hotpath.c"})
    return NativeHotpath(entry.artifact, False, key), "built"


_native: NativeHotpath | None = None
_native_status = "not-attempted"


def native() -> tuple[NativeHotpath | None, str]:
    global _native, _native_status
    if _native_status == "not-attempted":
        _native, _native_status = build_or_none()
    return _native, _native_status


def _scan_text_native(data: bytes, prefer_native: bool = True) -> ScanResult:
    """Native-impl seam for executor routing: C kernel when built
    (ctypes releases the GIL, so lane/native threads scale),
    honest python-fallback otherwise — impl field says which."""
    handle, _ = native()
    if prefer_native and handle is not None:
        return handle.scan_text(data)
    r = scan_text_python(data)
    return ScanResult(*r.core(), impl="python-fallback")


def _scan_jsonl_native(data: bytes, prefer_native: bool = True) -> JsonlResult:
    handle, _ = native()
    if prefer_native and handle is not None:
        return handle.scan_jsonl(data)
    r = scan_jsonl_python(data)
    return JsonlResult(*r.core(), impl="python-fallback")


def scan_text(data: bytes, prefer_native: bool = True) -> ScanResult:
    if prefer_native:
        handle, _ = native()
        if handle is not None:
            return handle.scan_text(data)
    r = scan_text_python(data)
    return ScanResult(*r.core(), impl="python-fallback")


def scan_jsonl(data: bytes, prefer_native: bool = True) -> JsonlResult:
    if prefer_native:
        handle, _ = native()
        if handle is not None:
            return handle.scan_jsonl(data)
    r = scan_jsonl_python(data)
    return JsonlResult(*r.core(), impl="python-fallback")


def benchmark(nbytes: int = 4_000_000, repeats: int = 3) -> dict:
    """Throughput of Python reference vs C kernel on a deterministic
    corpus, with exact parity re-checked. Speedup is None (not 1.0,
    not invented) when native is unavailable."""
    unit = (b"The quick brown fox jumps over 13 lazy dogs; "
            b"Devon scans jsonl logs and hashes tokens fast.\n")
    corpus = (unit * (nbytes // len(unit) + 1))[:nbytes]

    def timed(fn):
        best, result = float("inf"), None
        for _ in range(repeats):
            t0 = time.perf_counter()
            result = fn(corpus)
            best = min(best, time.perf_counter() - t0)
        return best, result

    py_t, py_r = timed(scan_text_python)
    handle, status = native()
    out = {"corpus_bytes": len(corpus), "native_status": status,
           "python_s": py_t, "python_mb_s": len(corpus) / py_t / 1e6,
           "native_s": None, "native_mb_s": None, "speedup": None,
           "parity": None}
    if handle is not None:
        c_t, c_r = timed(handle.scan_text)
        out.update(native_s=c_t, native_mb_s=len(corpus) / c_t / 1e6,
                   speedup=py_t / c_t, parity=(py_r.core() == c_r.core()))
    return out


# Declared physics (wave 19): scans are CPU work with a native
# in-process kernel, so executors route them native-inprocess
# instead of pickling megabytes into a process pool.  The Python
# references are plain CPU (process-pool eligible, module-level).
scan_text.__nm_work_kind__ = "cpu"  # type: ignore[attr-defined]
scan_text.__nm_native_impl__ = _scan_text_native  # type: ignore[attr-defined]
scan_jsonl.__nm_work_kind__ = "cpu"  # type: ignore[attr-defined]
scan_jsonl.__nm_native_impl__ = _scan_jsonl_native  # type: ignore[attr-defined]
scan_text_python.__nm_work_kind__ = "cpu"  # type: ignore[attr-defined]
scan_jsonl_python.__nm_work_kind__ = "cpu"  # type: ignore[attr-defined]
benchmark.__nm_work_kind__ = "cpu"  # type: ignore[attr-defined]
build_or_none.__nm_work_kind__ = "blocking_native"  # type: ignore[attr-defined]
