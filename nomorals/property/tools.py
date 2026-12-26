"""``property`` brain tool — one front door over the rental commands
(census #14).

The five chat surfaces (/scamcheck, /passport, /truecost, /value,
/valuepick) already live in this package; until now Devon could not
run any of them herself mid-conversation — the per-module
``register()`` hooks called the registry with a positional
description and no capability, which the current registry rejects,
and nothing called them anyway. This tool follows the
``matching/tools.py`` pattern: it never duplicates a control's
logic, it delegates the argument tail to the same control chat
uses, over the same stores — so a listing checked by the brain is
remembered for the owner's next /scamcheck, and a passport the
brain updates is the one /passport shows.

Owner-data note: /passport and /truecost are owner-only in chat
(gated in the runtime). The brain tool runs as Devon, the owner's
agent, so it carries ``Capability.DB_WRITE`` and must only be
exposed on owner surfaces — the coordinator's registry seam owns
that decision, exactly as chat gating does today.
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability
from .passport import control_passport, control_truecost
from .scam import control_scamcheck
from .standalone import render_status, status
from .value import control_value, control_valuepick

__all__ = ["register", "run_property", "ACTIONS"]

ACTIONS = ("scamcheck", "passport", "truecost", "value",
           "valuepick", "status", "help")

_CONTROLS = {
    "scamcheck": control_scamcheck,
    "passport": control_passport,
    "truecost": control_truecost,
    "value": control_value,
    "valuepick": control_valuepick,
}

_HELP = (
    "property — Nigerian rental intelligence. Actions:\n"
    "  scamcheck <listing text or link> [photo:<path>] — seven "
    "scam checks, verdict + score\n"
    "  passport <generate|show|income <band>|history add …|"
    "ref add …|doc add …|export|readiness|reattest|"
    "property <address>> — verify-once rental passport\n"
    "  truecost [afford] <listing text> — headline vs real "
    "move-in cost\n"
    "  value <e.g. '2br flat in Surulere'> — value range + "
    "confidence + comparables\n"
    "  valuepick <estimate id> <1,2,4> — refine from picked comps\n"
    "  status — honest package status (sources, stores, gaps)"
)


def run_property(action: str, args: str = "",
                 context: Any = None) -> dict[str, Any]:
    """Dispatch one property action. Raises ValueError on an
    unknown action (matching-tool pattern); the controls
    themselves never raise."""
    if not isinstance(action, str) or not isinstance(args, str):
        raise ValueError("property action and args must be strings")
    act = action.strip().lower()
    if act not in ACTIONS:
        # Failure teaches under its true label, then raises as before.
        try:
            from .department import record_property_outcome

            record_property_outcome(
                act or "unknown", False,
                detail="unknown property action", status="errored")
        except Exception:  # noqa: BLE001 - learning is fail-open
            pass
        raise ValueError(
            "unknown property action — " + " | ".join(ACTIONS))
    tail = (args or "").strip()
    import time as _time

    started = _time.perf_counter()
    try:
        if act == "help":
            result = {"ok": True, "action": act, "reply": _HELP}
        elif act == "status":
            report = status()
            result = {"ok": True, "action": act, "status": report,
                      "reply": render_status(report)}
        else:
            reply = _CONTROLS[act](tail, context=context)
            result = {"ok": True, "action": act, "reply": reply}
    except Exception as exc:  # noqa: BLE001 - record, then re-raise
        try:
            from .department import record_property_outcome

            record_property_outcome(
                act, False, detail=f"{type(exc).__name__}: {exc}",
                status="errored",
                latency_ms=(_time.perf_counter() - started) * 1000)
        except Exception:  # noqa: BLE001
            pass
        raise
    try:
        from .department import record_property_outcome

        record_property_outcome(
            act, True,
            latency_ms=(_time.perf_counter() - started) * 1000)
    except Exception:  # noqa: BLE001 - learning never breaks a flow
        pass
    return result


def register(registry: Any) -> None:
    """Attach the ``property`` tool. Idempotent per registry, so
    the legacy per-module register() hooks can delegate here
    without duplicate-registration warnings."""
    if getattr(registry, "_property_tool_registered", False):
        return
    context = registry.context

    @registry.register(
        "property",
        description=(
            "Nigerian rental property intelligence — the same "
            "engine behind /scamcheck /passport /truecost /value "
            "/valuepick, over the same stores. Actions: scamcheck "
            "(seven scam checks on a listing text/link: price "
            "anomaly vs area norms, duplicates, illegal fees, "
            "vague address, payment channel, no-viewing script), "
            "passport (verify-once rental passport: KYC summary, "
            "income band, history, references, vault doc refs, "
            "readiness), truecost (headline rent vs real move-in "
            "cost, optional affordability vs the passport band), "
            "value (DIY valuation range + confidence + "
            "comparables; seeded comps honestly labeled), "
            "valuepick (refine an estimate from picked comps), "
            "status (honest package status: data sources, "
            "stores, gaps), help. Estimates inform; humans commit "
            "— never move money on a valuation."
        ),
        capability=Capability.DB_WRITE,
        parameters={
            "action": "str — scamcheck | passport | truecost | "
                      "value | valuepick | status | help",
            "args": "str (optional) — the action's arguments, "
                    "exactly as the chat command takes them (e.g. "
                    "the listing text for scamcheck/truecost, "
                    "'2br Surulere' for value, 'readiness' for "
                    "passport)",
        },
    )
    def property_tool(action: str, *, args: str = "") -> dict[str, Any]:
        return run_property(action, args, context=context)

    registry._property_tool_registered = True
