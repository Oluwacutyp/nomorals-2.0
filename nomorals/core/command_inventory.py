"""Command inventory: one audit of CLI vs chat command surfaces.

CLI verbs (``nm <verb>``, :mod:`nomorals.cmdline.dispatch`) and chat
commands (``/<kind>``, :mod:`nomorals.social.chat.control`) are
intentionally different namespaces — a CLI verb drives the operator's
machine, a chat command drives a conversation — but a name that exists
on BOTH surfaces must resolve on both, and every name must be
classified. :func:`inventory` returns that classification; the
``unclassified`` bucket names registered commands the caller's
classification (chat catalogue groups / CLI groups) does not cover,
so a command that lands without classification fails loudly instead
of silently diverging. Production caller: ``/core audit`` and
``nm core audit``.

Layering: this module lives in core (L1, the kernel) and therefore
imports NOTHING from any other subpackage — not even lazily. The
command sets are INJECTED by the caller (a higher layer that owns
the surfaces, e.g. the test or a cmdline audit command). The old
version imported cmdline (L7) + social/chat (L4) from core — an
upward dependency the layering test rightly failed on.
"""

from __future__ import annotations

from typing import Any, Iterable

__all__ = ["inventory"]


def inventory(*, cli_commands: Iterable[str],
              chat_commands: Iterable[str],
              brain_tools: Iterable[str] | None = None,
              known_commands: Iterable[str] | None = None,
              classified_chat: Iterable[str] | None = None,
              classified_cli: Iterable[str] | None = None) -> dict[str, Any]:
    """Classify every command on both surfaces (plus brain tools).

    Args:
        cli_commands: CLI verb names (``nm <verb>``).
        chat_commands: chat command names (``/<kind>``).
        brain_tools: optional brain-tool names (Devon's own hands) —
            classified against both surfaces so parity gaps are named,
            not vibes.
        known_commands: optional reviewed set of every legitimate name.
            When supplied, ``unclassified`` is REAL: any live name not
            in the reviewed set is drift. (It used to be ``[]`` by
            construction — a decoy that could never fail.) When omitted,
            unclassified is empty and ``known_provided`` says so.

    Returns ``cli_commands`` / ``chat_commands`` (sorted names),
    ``overlap`` (names resolving on both), ``cli_only`` / ``chat_only``
    (names legitimate on one surface only), ``unclassified``, counts,
    and — when brain tools are supplied — ``brain_tools``,
    ``brain_and_cli``, ``brain_and_chat``, ``brain_only``,
    ``cli_without_brain``, ``chat_without_brain``.
    """
    cli = set(cli_commands)
    chat = set(chat_commands)
    overlap = cli & chat
    # Unclassified = registered names the caller's classification
    # (e.g. the chat LIST_GROUPS catalogue) does not cover, unioned
    # with known-set drift below.
    classified_unclassified: set[str] = set()
    if classified_chat is not None:
        classified_unclassified |= chat - set(classified_chat)
    if classified_cli is not None:
        classified_unclassified |= cli - set(classified_cli)
    out: dict[str, Any] = {
        "cli_commands": sorted(cli),
        "chat_commands": sorted(chat),
        "overlap": sorted(overlap),
        "cli_only": sorted(cli - chat),
        "chat_only": sorted(chat - cli),
        "counts": {"cli": len(cli), "chat": len(chat),
                   "overlap": len(overlap),
                   "cli_only": len(cli - chat),
                   "chat_only": len(chat - cli)},
        "known_provided": known_commands is not None,
    }
    live = cli | chat
    if brain_tools is not None:
        brain = set(brain_tools)
        live |= brain
        out.update({
            "brain_tools": sorted(brain),
            "brain_and_cli": sorted(brain & cli),
            "brain_and_chat": sorted(brain & chat),
            "brain_only": sorted(brain - cli - chat),
            "cli_without_brain": sorted(cli - brain),
            "chat_without_brain": sorted(chat - brain),
        })
        out["counts"].update({
            "brain": len(brain),
            "brain_and_cli": len(brain & cli),
            "brain_and_chat": len(brain & chat),
            "brain_only": len(brain - cli - chat),
        })
    if known_commands is not None:
        known = set(known_commands)
        out["unclassified"] = sorted((live - known)
                                     | classified_unclassified)
        out["known_missing"] = sorted(known - live)
    else:
        out["unclassified"] = sorted(classified_unclassified)
        out["known_missing"] = []
    return out
