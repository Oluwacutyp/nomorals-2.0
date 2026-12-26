"""``legacy`` brain tool — the digital will.

The same control the chat /legacy command and ``nm legacy`` run
(:func:`nomorals.legacy.control.legacy_control`), so Devon can show,
edit, seal and reveal the owner's will from her own tool loop — not
only when the owner drives the chat verb. The sealed body travels
only through the accounts vault (encrypt_blob, purpose
"legacy-will"); this tool never sees a key, and a locked vault fails
closed. ``checkin`` / ``watch`` drive the dead-man's watch; the
watch never contacts the executor and never releases the sealed
body (that needs the owner's vault key — no key escrow exists).

Owner-only surface, like the chat verb: the tool description says
so, and the registry's grant governs who may call it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.policy import Capability

__all__ = ["register"]


def register(registry: Any) -> None:
    """Attach the ``legacy`` tool to a registry."""
    context = registry.context

    @registry.register(
        "legacy",
        description=(
            "Digital will — owner-only, sealed through the accounts "
            "vault. command=<the /legacy tail, e.g. 'show' | 'create "
            "<owner> | <executor> [| contact | backup]' | 'executor "
            "<name> [| contact | backup]' | 'beneficiary <name> [| "
            "relationship | share note]' | 'asset <label> [| kind | "
            "location hint | instruction]' | 'instruction <text>' | "
            "'witness <name>' | 'seal <text>' | 'reveal' | 'checkin' | "
            "'watch [days|off]' | 'reset yes'>. Returns the same text "
            "the chat command would send. The sealed body is never "
            "shown except by 'reveal' with an unlocked vault."
        ),
        capability=Capability.FS_WRITE,
    )
    def legacy_tool(command: str = "", action: str = "",
                    **kw: Any) -> dict[str, Any]:
        if action:
            # Wave-285 parity verbs delegate to the one validated
            # query under the local tool scope; counts/arithmetic
            # only, seal/reveal stay on the command path below.
            from ..legacy.query import (LEGACY_QUERY_ACTIONS,
                                        legacy_query)
            act = action.strip().lower().replace("-", "_") \
                if isinstance(action, str) else ""
            if act not in LEGACY_QUERY_ACTIONS:
                return {"ok": False, "error_kind": "bad_input",
                        "error": "unknown legacy action",
                        "actions": list(LEGACY_QUERY_ACTIONS)}
            settings = getattr(context, "settings", None) \
                if context else None
            home = (getattr(settings, "home_path", None)
                    or getattr(settings, "home", None)) \
                if settings else None
            if home is not None:
                kw.setdefault("home", str(home))
            kw.setdefault("tenant_id", "local-tool")
            kw.setdefault("owner_id", "owner")
            return legacy_query(act, **kw)
        from ..accounts.vault import open_vault
        from ..legacy.control import legacy_control
        from ..legacy.will import WillStore

        settings = getattr(context, "settings", None) if context else None
        home = (getattr(settings, "home_path", None)
                or getattr(settings, "home", None)) if settings else None
        if home is None:
            return {"ok": False,
                    "error": "legacy needs a home path on the context"}
        try:
            store = WillStore(str(Path(home) / "data" / "legacy.json"))
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}

        def vault_factory() -> Any:
            return open_vault(getattr(context, "db", None),
                              context=context, actor="legacy")

        text = legacy_control((command or "").strip(), store=store,
                              vault_factory=vault_factory)
        return {"ok": True, "text": text}
