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
              classified_chat: Iterable[str] | None = None,
              classified_cli: Iterable[str] | None = None) -> dict[str, Any]:
    """Classify every command on both surfaces.

    Args:
        cli_commands: CLI verb names (``nm <verb>``).
        chat_commands: chat command names (``/<kind>``).

    Returns ``cli_commands`` / ``chat_commands`` (sorted names),
    ``overlap`` (names resolving on both), ``cli_only`` / ``chat_only``
    (names legitimate on one surface only), and ``unclassified``
    (must stay empty — anything here is inventory drift).
    """
    cli = set(cli_commands)
    chat = set(chat_commands)
    overlap = cli & chat
    # Unclassified = registered names the caller's classification
    # (e.g. the chat LIST_GROUPS catalogue) does not cover. Without a
    # classification set there is nothing to drift from, so the bucket
    # is empty — with one, drift is real and named.
    unclassified: set[str] = set()
    if classified_chat is not None:
        unclassified |= chat - set(classified_chat)
    if classified_cli is not None:
        unclassified |= cli - set(classified_cli)
    return {
        "cli_commands": sorted(cli),
        "chat_commands": sorted(chat),
        "overlap": sorted(overlap),
        "cli_only": sorted(cli - chat),
        "chat_only": sorted(chat - cli),
        "unclassified": sorted(unclassified),
    }
