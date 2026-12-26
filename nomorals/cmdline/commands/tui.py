"""``nm tui`` — terminal UI launcher.

TUI modes (H-27, both options, new user rule):

* ``"partner"`` (default, safe): plain text routes through the
  partner runtime — ``PartnerRuntime._handle_control_inner`` for
  slash commands and ``agent_loop.run_loop`` for plain text — so the
  TUI gets the same tools, brain gate and Devon as Telegram/WhatsApp.
  When no runtime/mind is available in this process the TUI falls
  back to raw model chat and says so.
* ``"raw"``: raw model chat only (the old behaviour) — no tools, no
  gate, no Devon. Choose it with ``NM_TUI_MODE=raw`` or
  ``settings.tui_mode = "raw"`` (or ``context.tui_mode``).

Cancellation: ``/cancel`` sets the submit cancellation token
(``state._tui_cancel_event``); a pending plain-text dispatch checks
it before starting and reports "cancelled" instead of running. A
brain call already in flight cannot be interrupted from here — true
mid-call interruption needs the curses driver
(``nomorals/tui/app.py``, outside this worker's file set) to set the
same token from its cancel key; see the worker report.
"""

from __future__ import annotations

__all__ = [
    "TUI_MODES",
    "tui_mode_for",
    "tui_cancel_event",
    "_cmd_tui",
]

import argparse
import os
import sys
import threading
from types import SimpleNamespace
from typing import Any
from ...llm.brain import brain_for

#: TUI input modes.
TUI_MODES = frozenset({"partner", "raw"})


def tui_mode_for(context: Any) -> str:
    """Effective TUI mode: ``"partner"`` (default) or ``"raw"``."""
    raw = ""
    try:
        settings = getattr(context, "settings", None)
        raw = str(getattr(settings, "tui_mode", "") or "")
    except Exception:  # noqa: BLE001 - settings read never breaks the TUI
        raw = ""
    if not raw:
        raw = str(getattr(context, "tui_mode", "") or "")
    if not raw:
        raw = os.environ.get("NM_TUI_MODE", "")
    mode = (raw or "partner").strip().lower()
    return mode if mode in TUI_MODES else "partner"


def tui_cancel_event(state: Any) -> threading.Event:
    """The submit cancellation token for this TUI state (created once)."""
    event = getattr(state, "_tui_cancel_event", None)
    if event is None or not isinstance(event, threading.Event):
        event = threading.Event()
        try:
            state._tui_cancel_event = event
        except Exception:  # noqa: BLE001 - a state that cannot hold it gets a fresh event per call
            pass
    return event


def _partner_runtime(context: Any) -> Any | None:
    """The PartnerRuntime attached to this context, if any."""
    for attr in ("partner_runtime", "runtime", "partner"):
        runtime = getattr(context, attr, None)
        if runtime is not None and hasattr(runtime, "_handle_control_inner"):
            return runtime
    return None


def _route_partner_text(context: Any, state: Any, text: str) -> bool | None:
    """Route one plain-text line through the partner runtime (H-27).

    Returns True when the runtime answered (reply shown), False when
    the runtime ran but produced no reply, and None when routing was
    not possible (no runtime/mind) — the caller then falls back to
    raw model chat. Never raises.
    """
    runtime = _partner_runtime(context)
    if runtime is None:
        return None
    if text.startswith("/"):
        try:
            reply = runtime._handle_control_inner(text, "tui", message=None)
        except Exception as exc:  # noqa: BLE001 - routing failure falls back to raw
            state.error(f"partner routing failed ({exc}); using raw chat")
            return None
        if reply:
            state.say(str(reply), kind="assistant")
            return True
        return False
    mind = getattr(runtime, "mind", None) or getattr(context, "mind", None)
    if mind is None:
        return None
    try:
        from ...agents.agent_loop import run_loop
        from ...social.chat.base import ChatMessage, ChatRef
        message = ChatMessage(chat=ChatRef.parse("local:tui"),
                              incoming=True, text=text)
    except Exception:
        # A duck-typed stand-in is enough for the loop's context pack.
        message = SimpleNamespace(
            chat=SimpleNamespace(platform="local", chat_id="tui",
                                 kind="dm", thread_id="",
                                 key="local:tui"),
            text=text, incoming=True, media=None)
    try:
        reply, _ctx = run_loop(mind, text, message=message,
                               chat_key="local:tui", runtime=runtime)
    except Exception as exc:  # noqa: BLE001 - routing failure falls back to raw
        state.error(f"partner routing failed ({exc}); using raw chat")
        return None
    if reply:
        state.say(str(reply), kind="assistant")
        return True
    return False



def _cmd_tui(args: argparse.Namespace, context: Any) -> int:
    """Interactive terminal UI. Commands are dispatched against the context."""
    _action = getattr(args, "action", None)
    if _action:
        # Wave 274 parity verbs; bare `nm tui` below still
        # launches the live terminal unchanged.
        from ...tui.query import format_tui_query, tui_query
        out = tui_query(_action, context=context,
                        tenant_id="local-cli", owner_id="owner",
                        limit=getattr(args, "limit", 20) or 20)
        print(format_tui_query(out))
        return 0 if out.get("ok") else 1
    from ...tui import TuiState, run as run_tui
    from ...tui.app import TuiApp

    state = TuiState(status=f"profile {context.settings.profile}")
    _max_history = getattr(args, "max_history", None)
    _max_lines = getattr(args, "max_lines", None)
    if _max_history is not None:
        state.max_history = max(0, int(_max_history))
    if _max_lines is not None:
        state.max_lines = max(0, int(_max_lines))
    # The submit cancellation token lives on the state so /cancel (a
    # later submit) and the dispatch below share it.
    tui_cancel_event(state)

    def on_submit(text: str) -> None:
        _dispatch_tui_command(context, state, text)

    app = TuiApp(context, state=state, on_submit=on_submit)
    try:
        import curses
    except ImportError:
        print("TUI unavailable: curses is not installed "
              "(on Windows: pip install windows-curses)", file=sys.stderr)
        return 1

    try:
        curses.wrapper(app.run)
    except curses.error as exc:
        print(f"could not start the TUI: {exc}", file=sys.stderr)
        return 1
    return 0


def _dispatch_tui_command(context: Any, state: Any, text: str) -> None:
    """Handle one line of TUI input. Slash-commands first, then chat."""
    if text.startswith("/"):
        parts = text.split(maxsplit=1)
        command = parts[0][1:].lower()
        argument = parts[1] if len(parts) > 1 else ""
        if command in {"q", "quit", "exit"}:
            raise KeyboardInterrupt
        if command == "help":
            _mode = tui_mode_for(context)
            state.say(
                f"plain text routes through the partner runtime "
                f"(mode={_mode}; NM_TUI_MODE=raw for raw model chat only)\n"
                "/cancel cancel the pending submit   "
                "/mem <text> remember   /recall <query> search memory\n"
                "/tools list tools   /models list models   /missions list missions\n"
                "/doctor environment   /clear clear   /quit exit\n"
                "press ? (or F1) for the full key-binding overlay",
                kind="info",
            )
        elif command == "cancel":
            tui_cancel_event(state).set()
            state.say("cancelled — the pending submit will not run",
                      kind="info")
        elif command == "mode":
            state.say(f"tui mode: {tui_mode_for(context)} "
                      "(partner = runtime + tools + brain gate; "
                      "raw = model chat only; NM_TUI_MODE switches)",
                      kind="info")
        elif command == "tools":
            for name in context.tools.names():
                state.tool(name)
        elif command == "mem":
            state.say(f"remembered: {context.memory.remember(argument, source='tui')}", kind="tool")
        elif command == "recall":
            for record in context.memory.recall(argument, limit=5).records:
                state.say(f"{record.score:.3f} {record.content[:120]}", kind="assistant")
        elif command == "missions":
            from ...missions import MissionStore

            for mission in MissionStore(context.db).list(limit=10):
                state.say(f"{mission.id}  [{mission.status}]  {mission.goal[:60]}", kind="info")
        elif command == "models":
            from ...llm.registry import ModelRegistry

            for record in ModelRegistry(context.db).list(limit=10):
                mark = "*" if record.active else " "
                state.say(f" {mark} {record.name} ({record.kind})", kind="info")
        elif command == "doctor":
            state.say(f"profile={context.settings.profile} schema={context.db.scalar('SELECT COALESCE(MAX(version),0) FROM schema_migrations')}", kind="info")
        elif command == "clear":
            state.clear()
        else:
            # H-27: the TUI only owns its own commands; any other slash
            # command belongs to the partner runtime (which serves all
            # 667 kinds) — route it there in partner mode instead of
            # erroring. Raw mode, or no runtime, keeps the old error.
            if tui_mode_for(context) == "partner":
                _routed = _route_partner_text(context, state, text)
                if _routed is not None:
                    return
            state.error(f"unknown command /{command} — try /help")
        return

    # Cancellation token: a /cancel since the last submit stops this
    # dispatch before it starts (a call already in flight cannot be
    # interrupted from here — see the module docstring).
    _cancel = tui_cancel_event(state)
    if _cancel.is_set():
        _cancel.clear()
        state.say("cancelled", kind="info")
        return
    # H-27: partner mode routes through the runtime (tools + brain
    # gate); raw mode — or an unavailable runtime — is raw model chat.
    if tui_mode_for(context) == "partner":
        _routed = _route_partner_text(context, state, text)
        if _routed is not None:
            return
        state.say("partner runtime unavailable — raw model chat",
                  kind="info")
    from ...llm.base import Message, SamplingParams

    response = brain_for(context).chat(
        [Message.user(text)], SamplingParams(temperature=0.7, max_tokens=1024)
    , task_kind="chat")
    if response.ok:
        state.say(response.text, kind="assistant")
    else:
        state.error(response.error or "no response")
