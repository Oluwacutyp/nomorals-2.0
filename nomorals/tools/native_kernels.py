"""Native kernels: the C++ accelerators, as a brain tool.

A thin surface over :mod:`nomorals.native` — the organ owns the four
kernels (vecsim top-k, mlptrain, bpe, memextract), the parallel build
and the pure-Python fallback contract; the tool only routes arguments
and shapes the reply. A missing build is silent degradation, never a
failure: ``status`` says which kernels run on C++ and which fell
back, by name.

(The ``tools/native`` package is a different thing — the hash
cracker's C layer — so this module is ``native_kernels`` and the tool
itself is ``native``.)

Actions: status=<which kernels are C++ vs fallback, compiler,
provision>; build=<compile the missing libraries, params=<{force}>>;
benchmark=<python vs native top-k timing + agreement>.
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability
from .. import native as _native

__all__ = ["register", "native", "native_sync"]

_ACTIONS = ("status", "build", "benchmark")


def _params(params: dict | None) -> dict:
    return dict(params or {})


def native(action: str = "status", **kwargs: Any) -> dict[str, Any]:
    """The native-kernel family, as a plain function (sync)."""
    action = (action or "status").lower()
    if action not in _ACTIONS:
        raise ValueError(f"unknown native action {action!r}; "
                         f"use one of {', '.join(_ACTIONS)}")
    args = _params(kwargs.get("params"))
    if action == "status":
        info = _native.info()
        kernels = {}
        for name in ("mlp", "bpe", "mem"):
            block = info.get(name) or {}
            kernels[name] = {
                "backend": block.get("backend", "pure-python"),
                "built": bool(block.get("built")),
                "loaded": bool(block.get("loaded")),
            }
        return {
            "ok": True,
            "backend": info.get("backend", "pure-python"),
            "simd": info.get("simd"),
            "compiler": info.get("compiler"),
            "kernels": kernels,
            "provision": info.get("provision") or {},
            "version": info.get("version"),
            "note": ("pure-python fallback is fine — every kernel has "
                     "a reference implementation with the same answers"
                     if info.get("backend") == "pure-python" else ""),
        }
    if action == "build":
        ok, msg = _native.build(force=bool(args.get("force", True)))
        info = _native.info()
        return {"ok": bool(ok), "message": msg,
                "backend": info.get("backend", "pure-python")}
    # benchmark
    bench = _native.benchmark()
    return {"ok": True, "benchmark": bench,
            "agreement": bool(bench.get("match"))}


def native_sync(action: str = "status", **kwargs: Any) -> dict[str, Any]:
    """Sync entry — the registry, the chat handler and the CLI call this."""
    try:
        return native(action, **kwargs)
    except Exception as exc:  # noqa: BLE001 - chat replies, never traces
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def register(registry: Any) -> None:
    """Attach the native-kernel family to a registry."""
    @registry.register(
        "native",
        description=(
            "The native C++ accelerators (vecsim top-k, mlptrain, "
            "bpe, memextract) with their pure-Python fallback. "
            "Actions: status=<which kernels are C++ vs fallback, "
            "compiler, provision>; build=<compile the missing "
            "libraries, params=<{force}>>; benchmark=<python vs "
            "native top-k timing + agreement>. A missing build is "
            "silent degradation, never a failure — status names "
            "exactly which kernels fell back. (The /native chat "
            "command and `nm native` CLI drive the same kernels.)"
        ),
        capability=Capability.SYS_CONFIG,
    )
    def native_tool(action: str = "status",
                    params: dict | None = None) -> dict[str, Any]:
        return native_sync(action, params=params)
