"""``nm i18n`` — the i18n organ from the console.

The console twin of ``/i18n`` (and the ``i18n`` brain tool): the
same control, the same words, the same pinned catalogs.

* ``nm i18n`` / ``nm i18n status`` — locales + coverage + the
  formatting rung
* ``nm i18n locales`` — every catalog locale + coverage
* ``nm i18n translate <locale> <key> [name=value …] [count=N]``
* ``nm i18n plural <locale> <key> <count>``
* ``nm i18n check`` — the checker gate
* ``nm i18n format number <locale> <value> [decimals=N]``
* ``nm i18n format date <locale> <YYYY-MM-DD> [short|medium|long]``
* ``nm i18n format currency <locale> <amount> [CODE]``
* ``nm i18n format percent <locale> <0.125>``
* ``nm i18n bridge <pack>`` · ``nm i18n mt <locale>``
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

__all__ = ["_cmd_i18n"]


def _usage_error(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def _cmd_i18n(args: argparse.Namespace, context: Any) -> int:
    """``nm i18n [verb …]``."""
    from ...i18n.control import control_i18n

    action = (getattr(args, "i18n_action", None) or "status").strip()
    rest = list(getattr(args, "i18n_rest", None) or [])
    as_json = bool(getattr(args, "json", False))
    # Re-quote tokens with spaces: catalog keys ARE sentences
    # ("Welcome to **{group}**!"), and the control re-splits its
    # tail with shlex — an unquoted key would fragment.
    import shlex

    tail = " ".join([action] + [shlex.quote(t) for t in rest]) \
        if action != "status" else ""
    try:
        text = control_i18n(tail, context=context)
    except Exception as exc:  # noqa: BLE001 - console never tracebacks
        print(f"i18n failed: {exc}", file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps({"i18n": text}, indent=1, default=str))
        return 0
    print(text)
    return 0
