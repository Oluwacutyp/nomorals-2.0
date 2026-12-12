"""``nm legacy`` — the digital will from the console.

The top-level twin of chat /legacy (``agents/partner/
runtime_reach.py: _control_legacy``): same verbs, same parsing,
same rendering — show/create/executor/beneficiary/asset/
instruction/witness/seal/reveal/checkin/watch/reset — over the same
will at ``<home>/data/legacy.json`` through the shared
``legacy.control.legacy_control``. Only the command names in usage
strings differ (``nm legacy`` for ``/legacy``).

Seal/reveal go through the accounts vault (encrypt_blob, purpose
"legacy-will") exactly as in chat; a locked vault fails closed.
Owner-only by design: the will is the owner's, and the CLI runs as
the owner.
"""

from __future__ import annotations

import sys
from typing import Any

__all__ = ["_cmd_legacy"]


def _cmd_legacy(args: Any, context: Any) -> int:
    """Route ``nm legacy ...``."""
    words = list(getattr(args, "task", None) or [])
    if not words:
        print("usage: nm legacy show | create <owner> | <executor> "
              "[| contact | backup] | executor <name> [| contact | backup] "
              "| beneficiary <name> [| relationship | share note] "
              "| asset <label> [| kind | location hint | instruction] "
              "| instruction <text> | witness <name> "
              "| seal <text> | reveal | checkin | watch [days|off] "
              "| reset yes", file=sys.stderr)
        return 2
    from ...accounts.vault import VaultLockedError, open_vault
    from ...legacy.control import legacy_control
    from ...legacy.will import WillStore

    settings = getattr(context, "settings", None)
    home = getattr(settings, "home_path", None) or getattr(settings, "home", None)
    if home is None:
        print("nm legacy needs a home path on the context",
              file=sys.stderr)
        return 2
    from pathlib import Path

    try:
        store = WillStore(str(Path(home) / "data" / "legacy.json"))
    except ValueError as exc:
        # A corrupt will file refuses to load instead of silently
        # becoming an empty will — same fail-closed rule as chat.
        print(str(exc), file=sys.stderr)
        return 2

    def vault_factory() -> Any:
        return open_vault(getattr(context, "db", None),
                          context=context, actor="legacy")

    try:
        print(legacy_control(" ".join(words), store=store,
                             vault_factory=vault_factory))
    except VaultLockedError as exc:
        print(f"cannot seal/reveal — vault locked: {exc}", file=sys.stderr)
        return 2
    return 0
