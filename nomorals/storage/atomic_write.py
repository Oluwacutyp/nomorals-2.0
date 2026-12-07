"""Atomic JSON writes that survive a sibling process holding the
file.

One shared helper for every JSON store two runtimes write (the
group store, the federation store, the ban list — all under
``data/social/``, all saved by the bot AND the userbot on one
box). The owner report 2026-12-06 was WinError 32 eight times:
the old per-store save wrote a FIXED ".tmp" then replaced it, so
a sibling's open handle made both the tmp write and the replace
fail on Windows, and the raise killed the group turn.

The discipline: a UNIQUE tmp per call (mkstemp — two processes
never share a tmp name) + flush + fsync + os.replace, with a
bounded retry when the replace hits a held file. The lock holder
releases in milliseconds (a read or a save), so five retries over
~1.5s cover it. A lock that never clears still raises — a save
that silently swallowed the error would lie about durability
(the in-memory data survives to the next save; the caller decides
what a failed durable write means for its turn).
"""
from __future__ import annotations

import contextlib
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

#: Backoff between replace retries. The holder is a sibling's
#: read or save — milliseconds, not seconds.
_RETRY_DELAYS_S = (0.05, 0.1, 0.2, 0.4, 0.8)


def atomic_write_json(path: str | Path, payload: dict[str, Any], *,
                      retries: int = 5) -> None:
    """Write ``payload`` as JSON atomically (unique tmp + fsync +
    replace), retrying a held destination. Raises the last
    PermissionError when the lock never clears."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=target.name + ".",
                               dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=1)
            fh.flush()
            os.fsync(fh.fileno())
        last_exc: PermissionError | None = None
        for attempt in range(retries + 1):
            try:
                os.replace(tmp, target)
                return
            except PermissionError as exc:
                last_exc = exc
                if attempt >= retries:
                    raise
                time.sleep(_RETRY_DELAYS_S[
                    min(attempt, len(_RETRY_DELAYS_S) - 1)])
        if last_exc is not None:  # pragma: no cover - the loop raises
            raise last_exc
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
