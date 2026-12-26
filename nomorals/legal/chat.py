"""Chat control for /legal — one front door over nomorals.legal.

Never raises. Owner-only (same gate as /contract, /contracts, /regwatch).

Routing — bare questions keep the EXISTING /legal aid behaviour
(``control_legal`` in :mod:`nomorals.legal.aid`); the new subcommands
route to the matching existing control:

    /legal contract ...    → control_contract (Nigerian playbooks)
    /legal portfolio ...   → control_contracts (obligation tracker)
    /legal contracts ...   → control_contracts (alias)
    /legal regulatory ...  → control_regwatch (CBN/SEC/NDPA/FIRS/…)
    /legal regwatch ...    → control_regwatch (alias)
    /legal aid ...         → control_legal (plain-language aid)
    /legal research ...    → control_research (grounded RAG)
    /legal citations       → precedent citations (not advice)
    /legal health|doctor|metrics|learning|specialists
                           → department corporation surface
    /legal <question>      → control_legal (unchanged aid behaviour)

Every verb records its outcome (success AND failure, true label)
into department learning via ``department.record_outcome`` —
fail-open, so learning never breaks an answer.

Every output this router generates itself carries the "not legal
advice" disclaimer. Delegated outputs already carry it (each legal
module attaches :data:`DISCLAIMER` to every public output).

The DoNotPay FTC $193K precedent and the NBA 2024 AI guidelines are
surfaced here as CITATIONS for why Devon gives information, never
advice — never as a claim that Devon is, or performs like, a lawyer.
"""

from __future__ import annotations

from typing import Any

from ..core.logging_setup import get_logger
from .contracts import DISCLAIMER
from ..core.tool_render import describe_exc

_log = get_logger(__name__)

__all__ = ["control_legal_full", "LEGAL_USAGE"]


def LEGAL_USAGE() -> str:
    return (
        "⚖️ /legal — legal information, never legal advice\n"
        "  /legal contract review [tenancy|employment|freelance] <paste contract text>\n"
        "  /legal contract types | meta | rights | rewrite — contract risk review (Nigerian playbooks)\n"
        "  /legal portfolio — obligation tracker (renewals, notice deadlines, SLA)\n"
        "  /legal regulatory regulators | add <REG> [topics] | list | check | calendar\n"
        "  /legal aid [en|pcm|yo|ha|ig] <question> — plain-language aid (English/Pidgin/Yoruba/Hausa/Igbo)\n"
        "  /legal research <question> — grounded research with citations\n"
        "  /legal citations — why information-only (precedent citations)\n"
        "  /legal status — live counts, daily jobs, failures\n"
        "  /legal health | doctor | metrics | learning — department corporation\n"
        "  /legal caps — every NM_LEGAL_* limit (0 = unlimited)\n"
        "  /legal [en|pcm|yo|ha|ig] <question> — ask directly (aid)\n"
        + DISCLAIMER
    )


CITATIONS_TEXT = (
    "📚 Why Devon gives legal information, never legal advice — citations:\n"
    "  • DoNotPay — FTC settlement, $193,000 (2024): the FTC held AI "
    "legal-service claims to substantiation; an AI product that claimed "
    "to perform like a lawyer was penalised. Devon therefore never "
    "claims to be or perform like a lawyer.\n"
    "  • Nigerian Bar Association (NBA) 2024 AI guidelines: technology "
    "supports professional judgment, never replaces it. Devon points "
    "consequential decisions at real, qualified Nigerian lawyers.\n"
    "  • Every /legal output carries the disclaimer below and cites the "
    "corpus provisions it used, so you can take it to a lawyer.\n\n"
    + DISCLAIMER
)


def _control_legal_full_inner(tail: str, context: Any = None, chat: Any = None,
                       sender_id: str = "", sender: str = "",
                       scheduler: Any = None) -> str:
    """``/legal`` router — subcommands + unchanged aid fallback. Never raises."""
    try:
        if not isinstance(tail, str):
            return "Legal needs text. " + DISCLAIMER
        rest = tail.strip()
        if not rest or rest.lower() == "help":
            return LEGAL_USAGE()
        verb, _, sub = rest.partition(" ")
        verb = verb.lower()
        sub = sub.strip()
        if verb == "citations":
            return CITATIONS_TEXT
        if verb == "status":
            from .status import format_status
            scheduler = scheduler or getattr(context, "scheduler", None) or \
                getattr(context, "_scheduler", None)
            return format_status(scheduler=scheduler)
        if verb == "caps":
            from .limits import format_caps
            return format_caps() + "\n\n" + DISCLAIMER
        if verb == "contract":
            from .contracts import control_contract
            return control_contract(sub, context=context, chat=chat,
                                    sender_id=sender_id, sender=sender)
        if verb in ("portfolio", "contracts"):
            from .portfolio import control_contracts
            return control_contracts(sub, context=context, chat=chat,
                                     sender_id=sender_id, sender=sender)
        if verb in ("regulatory", "regwatch"):
            from .regulatory import control_regwatch
            return control_regwatch(sub, context=context, chat=chat,
                                    sender_id=sender_id, sender=sender)
        if verb in ("aid", "ask"):
            from .aid import control_legal
            return control_legal(sub, context=context, chat=chat,
                                 sender_id=sender_id, sender=sender)
        if verb == "research":
            from .research import control_research
            return control_research(sub, context=context, chat=chat,
                                    sender_id=sender_id, sender=sender)
        if verb in ("health", "doctor", "metrics", "learning",
                    "specialists"):
            import json as _json

            from .department import department_action
            result = department_action(verb)
            return (_json.dumps(result, indent=2, default=str)
                    + "\n\n" + DISCLAIMER)
        # Unchanged aid behaviour: bare question (optionally language-first).
        from .aid import control_legal
        return control_legal(rest, context=context, chat=chat,
                             sender_id=sender_id, sender=sender)
    except Exception as exc:  # noqa: BLE001 — never raise from chat
        return f"Legal hit an error ({describe_exc(exc)}). {DISCLAIMER}"


def control_legal_full(tail: str, context: Any = None, chat: Any = None,
                       sender_id: str = "", sender: str = "",
                       scheduler: Any = None) -> str:
    """``/legal`` front door + department learning. Never raises.

    The verb (or ``aid`` for a bare question) records success when
    the router answers and failure — under its true label — when
    it hits the error path. Fail-open: a learning failure never
    breaks the answer.
    """
    import time as _time

    started = _time.perf_counter()
    rest = tail.strip() if isinstance(tail, str) else ""
    verb = rest.partition(" ")[0].lower() if rest else "help"
    known = {"contract", "portfolio", "contracts", "regulatory",
             "regwatch", "aid", "ask", "research", "citations",
             "status", "caps", "health", "doctor", "metrics",
             "learning", "specialists", "help"}
    action = f"control:{verb if verb in known else 'aid'}"
    reply = _control_legal_full_inner(
        tail, context=context, chat=chat, sender_id=sender_id,
        sender=sender, scheduler=scheduler)
    try:
        from .department import record_outcome

        failed = reply.startswith("Legal hit an error")
        record_outcome(
            action, not failed,
            detail="errored: router error path" if failed else "",
            latency_ms=(_time.perf_counter() - started) * 1000)
    except Exception:  # noqa: BLE001 — fail-open by contract
        pass
    return reply
