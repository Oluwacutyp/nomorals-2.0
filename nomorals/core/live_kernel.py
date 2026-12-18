"""The live-kernel holder: which OS kernel (if any) is attached to this process.

Slice 114: the holder used to live in :mod:`nomorals.os.kernel` (L6),
which forced the L4 ``devon_os`` tool to import upward to read it. The
holder itself has no dependence on the kernel implementation — it is a
bare process-global registry, the same shape as
:func:`nomorals.core.events.global_bus` — so it genuinely belongs in
core (L1) and the kernel re-exports it. The kernel stays L6; only the
holder moved. The old location (``nomorals.os.kernel.live_kernel`` /
``register_live_kernel``) keeps working as a re-export: the boot
script (``scripts/run_chat_bot.py``) and the holder test import from
there.
"""

from __future__ import annotations

from typing import Any

__all__ = ["live_kernel", "register_live_kernel"]

#: The one live kernel for this process, when the boot script has
#: attached one (``scripts/run_chat_bot.py``). The ``devon_os`` brain
#: tool and ``nm os`` read through here so they report the kernel that
#: is actually supervising this process — never a fresh, unstarted one
#: pretending to be live. ``None`` means no kernel is attached in this
#: process, and surfaces must say so. The value is typed ``Any``: core
#: (L1) may not import the L6 kernel class, and the holder never calls
#: a method on it — it only stores and returns the object.
_LIVE_KERNEL: Any = None


def register_live_kernel(kernel: Any | None) -> None:
    """Remember (or clear) the live kernel for this process."""
    global _LIVE_KERNEL
    _LIVE_KERNEL = kernel


def live_kernel() -> Any | None:
    """The attached live kernel, or ``None`` when there is none."""
    return _LIVE_KERNEL
