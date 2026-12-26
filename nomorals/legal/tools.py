"""``legal`` brain tool + scheduler tick tools — Devon's front door.

Chat had ``/legal`` and the CLI had ``nm legal``, but Devon herself
could not consult the legal corpus mid-task: no brain tool existed.
This registers one action-dispatched ``legal`` tool over the SAME
controls chat uses (contract review, portfolio, regulatory, aid,
research, citations, status, caps) — no duplicated logic, same
stores, same disclaimer on every reply — plus the two
scheduler-internal tick tools the daily jobs fire
(``__legal_portfolio_tick__`` / ``__legal_regulatory_tick__``,
routine-granted like the other organs' ticks).
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability
from .jobs import PORTFOLIO_TICK_TOOL, REGWATCH_TICK_TOOL

__all__ = ["register", "ACTIONS"]

#: Brain actions → the /legal tail each delegates to. ``args`` is
#: appended verbatim, exactly as chat takes it.
ACTIONS = (
    "contract", "portfolio", "regulatory", "aid", "research",
    "citations", "status", "caps", "health", "doctor", "metrics",
    "learning", "specialists", "help",
)


def register(registry: Any) -> None:
    context = registry.context

    @registry.register(
        "legal",
        description=(
            "Legal information (never legal advice) over the same "
            "engines /legal uses: contract (risk review with Nigerian "
            "playbooks — args 'review [tenancy|employment|freelance] "
            "<contract text>', or types|meta|rights|rewrite), "
            "portfolio (contract obligation tracker — renewals, notice "
            "deadlines, SLA; args as /contracts takes them), "
            "regulatory (CBN/SEC/NDPA/FIRS change watches; args as "
            "/regwatch takes them), aid (plain-language answer, "
            "optionally language-first en|pcm|yo|ha|ig), research "
            "(grounded corpus research with citations), citations "
            "(why information-only), status (live counts, job "
            "registration, failures), caps (every NM_LEGAL_* limit, "
            "0 = unlimited), health/doctor/metrics/learning/"
            "specialists (department corporation: specialists, "
            "lanes, QA, department-learning stats), help. "
            "Every reply carries the "
            "not-legal-advice disclaimer."
        ),
        capability=Capability.DB_WRITE,
        parameters={
            "action": "str — contract | portfolio | regulatory | aid | "
                      "research | citations | status | caps | health | "
                      "doctor | metrics | learning | specialists | help",
            "args": "str (optional) — the action's arguments, exactly "
                    "as /legal takes them (e.g. 'review tenancy "
                    "<text>' for contract, 'list' for regulatory, "
                    "'what is notice to quit?' for aid/research)",
        },
    )
    def legal(action: str, *, args: str = "") -> dict[str, Any]:
        if not isinstance(action, str) or not isinstance(args, str):
            raise ValueError("legal action and args must be strings")
        act = action.strip().lower()
        if act not in ACTIONS:
            raise ValueError(
                "unknown legal action — " + " | ".join(ACTIONS))
        rest = args.strip()
        if act == "help":
            tail = "help"
        elif act in ("citations", "status", "caps", "health",
                     "doctor", "metrics", "learning", "specialists"):
            tail = act
        else:
            tail = act + (f" {rest}" if rest else "")
        from .chat import control_legal_full
        reply = control_legal_full(tail, context=context)
        return {"ok": True, "reply": reply, "action": act}

    @registry.register(
        PORTFOLIO_TICK_TOOL,
        description="Run one legal portfolio tick: check tracked "
        "contracts for obligations due within the configured window "
        "(NM_LEGAL_PORTFOLIO_ALERT_DAYS, default 14; 0 = all) and "
        "publish one Notifier note when something needs attention. "
        "Scheduler-internal; runs daily at 08:00. Routine and silent "
        "when nothing is due; makes no network call.",
        capability=Capability.DB_READ,
        # No confirm=True: a scheduled job never carries an
        # interactive confirmation token (see __snapshot_prune_tick__).
        # Gated by capability + the routine grant instead.
        result_protocol="dict_ok",
    )
    def _portfolio_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import Notifier
        from .jobs import run_portfolio_tick_once

        try:
            return run_portfolio_tick_once(
                context=context, notifier=Notifier(context))
        except Exception as exc:  # noqa: BLE001 — one bad tick never kills the job
            return {"ok": False,
                    "error": f"legal portfolio tick failed: {exc}"}

    @registry.register(
        REGWATCH_TICK_TOOL,
        description="Run one legal regulatory tick: scan watched "
        "regulators (CBN/SEC/NDPA/FIRS) for new items and publish "
        "one Notifier note per new alert. Scheduler-internal; runs "
        "daily at 07:00. Routine and silent when nothing is new; "
        "live fetching stays the regulatory module's opt-in fetcher "
        "seam, so an unwired fetcher honestly reports zero.",
        capability=Capability.DB_WRITE,
        result_protocol="dict_ok",
    )
    def _regulatory_tick_tool() -> dict[str, Any]:
        from ..agents.notifier import Notifier
        from .jobs import run_regulatory_tick_once

        try:
            return run_regulatory_tick_once(
                context=context, notifier=Notifier(context))
        except Exception as exc:  # noqa: BLE001 — one bad tick never kills the job
            return {"ok": False,
                    "error": f"legal regulatory tick failed: {exc}"}
