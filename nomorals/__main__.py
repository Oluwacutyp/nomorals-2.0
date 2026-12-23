"""Console entry point: ``python -m nomorals``.

Thin by design — the CLI corporation lives in
:mod:`nomorals.cmdline` behind the lazy :mod:`nomorals.cli`
façade, and this module imports nothing beyond the stdlib until
dispatch, so ``python -m nomorals --help`` boots at façade speed.

Entry contract (wave 13):

* ``main(argv=None)`` — explicit argv for embedders/tests,
  ``sys.argv[1:]`` by default; returns the CLI's exit code.
* ``KeyboardInterrupt`` → exit 130 (128+SIGINT), no traceback:
  Ctrl-C is the owner speaking, not a crash.
* ``BrokenPipeError`` (``nm … | head``) → exit 0 with stdout
  redirected to devnull so interpreter shutdown stays quiet.
* Any other failure → one-line ``nomorals: <error>`` on stderr
  and exit 1; ``NM_TRACEBACK=1`` (owner override) re-raises the
  full traceback for debugging.  Nothing is swallowed silently:
  the error is always named.
* ``NM_BOOT_TIMING=1`` prints dispatch wall-time to stderr —
  measured boot evidence on demand, zero cost when off.
"""

from __future__ import annotations

import os
import sys
import time
from typing import Sequence

__all__ = ["main"]


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    timing = os.environ.get("NM_BOOT_TIMING", "").strip() in (
        "1", "true", "yes")
    started = time.perf_counter() if timing else 0.0
    try:
        from .cli import main as _cli_main

        code = _cli_main(args)
    except KeyboardInterrupt:
        print("nomorals: interrupted", file=sys.stderr)
        return 130
    except BrokenPipeError:
        try:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, sys.stdout.fileno())
        except Exception:  # noqa: BLE001 - shutdown hygiene only
            pass
        return 0
    except Exception as exc:  # noqa: BLE001 - named, never hidden
        if os.environ.get("NM_TRACEBACK", "").strip() in (
                "1", "true", "yes"):
            raise
        print(f"nomorals: {type(exc).__name__}: {exc}",
              file=sys.stderr)
        return 1
    if timing:
        print(f"nomorals: dispatch "
              f"{(time.perf_counter() - started) * 1000:.1f}ms",
              file=sys.stderr)
    return int(code or 0)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
